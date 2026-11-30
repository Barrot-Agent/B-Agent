from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from barrot_agent.evolution.event_discovery import (
    FEED_SPECS,
    capture_event_discovery,
)


CAPTURED = datetime(2026, 11, 30, 16, 0, tzinfo=timezone.utc)


def _response(raw: bytes, *, received_at: str = "2026-11-30T16:00:00Z"):
    return {
        "raw_bytes": raw,
        "received_at_utc": received_at,
        "http_date": "Mon, 30 Nov 2026 16:00:00 GMT",
        "http_headers": {"content-type": "application/rss+xml; charset=utf-8"},
    }


def _rss(items: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<rss version='2.0'><channel><title>Official feed</title>"
        f"{items}</channel></rss>"
    ).encode("utf-8")


def _item(title: str, link: str, pub_date: str, description: str = "") -> str:
    return (
        "<item>"
        f"<title>{title}</title><link>{link}</link>"
        f"<pubDate>{pub_date}</pubDate><description>{description}</description>"
        "</item>"
    )


def _fetcher_for(spec, payload: bytes):
    def fetch(source_id, source_uri):
        assert source_id == spec["source_id"]
        assert source_uri == spec["source_uri"]
        return _response(payload)
    return fetch


def test_rss_feed_emits_digest_receipted_unreviewed_candidates(tmp_path):
    spec = FEED_SPECS[0]
    payload = _rss(_item(
        "Federal Reserve reviews stablecoin payment and banking supervision",
        "https://www.federalreserve.gov/newsevents/pressreleases/bcreg20261130a.htm",
        "Mon, 30 Nov 2026 15:00:00 GMT",
        "The Board discusses payment systems, liquidity and digital assets.",
    ))
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=_fetcher_for(spec, payload),
        feed_specs=(spec,),
    )

    candidates = json.loads((tmp_path / "discovery" / "candidates.json").read_text())["candidates"]
    receipts = json.loads((tmp_path / "discovery" / "receipt_manifest.json").read_text())
    assert summary["status"] == "CAPTURED"
    assert summary["candidate_count"] == 1
    assert summary["event_registry_admission"] is False
    assert summary["model_eligible"] is False
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["review_status"] == "UNREVIEWED"
    assert candidate["review_required"] is True
    assert candidate["event_time_utc"] is None
    assert candidate["model_eligible"] is False
    assert candidate["publisher_independence_group"] == "federal_reserve_board"
    assert "payments_and_settlement" in candidate["matched_topics"]
    assert candidate["receipt_id"] == receipts[0]["receipt_id"]
    assert receipts[0]["raw_bytes_retained"] is False
    assert receipts[0]["raw_content_sha256"]
    assert summary["receipt_chain_verification"]["verification_status"] == "PASS"
    assert not list((tmp_path / "discovery" / "raw_archive" / "sha256").glob("*"))


def test_atom_feed_with_namespaces_is_parsed_and_date_is_normalized(tmp_path):
    spec = FEED_SPECS[1]
    payload = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<entry><title>Bank of Japan reviews payment and settlement systems</title>"
        '<link rel="alternate" href="https://www.boj.or.jp/en/release/2026/11/20261130.htm"/>'
        "<published>2026-11-30T23:00:00+09:00</published>"
        "<summary>Digital currency and financial stability.</summary>"
        "</entry></feed>"
    ).encode("utf-8")
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=_fetcher_for(spec, payload),
        feed_specs=(spec,),
    )
    candidate = json.loads((tmp_path / "discovery" / "candidates.json").read_text())["candidates"][0]
    assert summary["candidate_count"] == 1
    assert candidate["source_published_at_utc"] == "2026-11-30T14:00:00.000000Z"
    assert candidate["source_published_date"] is None
    assert candidate["language"] == "en"


def test_off_domain_and_future_published_items_are_quarantined(tmp_path):
    spec = FEED_SPECS[0]
    payload = _rss(
        _item(
            "Stablecoin payments and banking policy",
            "https://example.com/not-a-primary-source",
            "Mon, 30 Nov 2026 15:00:00 GMT",
        )
        + _item(
            "Digital asset regulation and liquidity",
            "https://www.federalreserve.gov/newsevents/pressreleases/example.htm",
            "Mon, 30 Nov 2026 17:00:00 GMT",
        )
    )
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=_fetcher_for(spec, payload),
        feed_specs=(spec,),
    )
    candidates = json.loads((tmp_path / "discovery" / "candidates.json").read_text())["candidates"]
    excluded = json.loads((tmp_path / "discovery" / "excluded_items.json").read_text())["items"]
    assert summary["candidate_count"] == 0
    assert candidates == []
    assert {item["reason"] for item in excluded} == {
        "off_domain_or_unsafe_item_link",
        "publication_after_capture",
    }


def test_irrelevant_feed_items_are_not_added_to_candidate_queue(tmp_path):
    spec = FEED_SPECS[0]
    payload = _rss(_item(
        "Federal Reserve announces staff holiday schedule",
        "https://www.federalreserve.gov/aboutthefed/holiday.htm",
        "Mon, 30 Nov 2026 15:00:00 GMT",
        "Office hours and building access.",
    ))
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=_fetcher_for(spec, payload),
        feed_specs=(spec,),
    )
    excluded = json.loads((tmp_path / "discovery" / "excluded_items.json").read_text())["items"]
    assert summary["candidate_count"] == 0
    assert excluded[0]["reason"] == "no_relevant_topic_match"


def test_malformed_xml_keeps_digest_receipt_and_reports_parse_failure(tmp_path):
    spec = FEED_SPECS[0]
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=_fetcher_for(spec, b"<rss><channel><item>"),
        feed_specs=(spec,),
    )
    failures = json.loads((tmp_path / "discovery" / "source_failures.json").read_text())["failures"]
    receipts = json.loads((tmp_path / "discovery" / "receipt_manifest.json").read_text())
    assert summary["status"] == "BLOCKED_OR_FAILED"
    assert summary["candidate_count"] == 0
    assert failures[0]["error_type"] == "XMLParseError"
    assert failures[0]["receipt_id"] == receipts[0]["receipt_id"]
    assert receipts[0]["raw_bytes_retained"] is False


def test_fetch_failure_is_recorded_without_inventing_a_receipt(tmp_path):
    spec = FEED_SPECS[0]

    def fail(_source_id, _source_uri):
        raise OSError("temporary public feed failure")

    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=fail,
        feed_specs=(spec,),
    )
    failures = json.loads((tmp_path / "discovery" / "source_failures.json").read_text())["failures"]
    receipts = json.loads((tmp_path / "discovery" / "receipt_manifest.json").read_text())
    assert summary["status"] == "BLOCKED_OR_FAILED"
    assert summary["receipt_count"] == 0
    assert failures[0]["error_type"] == "OSError"
    assert receipts == []


def test_duplicate_feed_entries_share_a_stable_candidate_id(tmp_path):
    spec = FEED_SPECS[0]
    item = _item(
        "Banking liquidity and stablecoin payment policy",
        "https://www.federalreserve.gov/newsevents/pressreleases/example.htm",
        "Mon, 30 Nov 2026 15:00:00 GMT",
    )
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=_fetcher_for(spec, _rss(item + item)),
        feed_specs=(spec,),
    )
    candidates = json.loads((tmp_path / "discovery" / "candidates.json").read_text())["candidates"]
    assert summary["candidate_count"] == 1
    assert summary["duplicate_count"] == 1
    assert candidates[0]["candidate_id"]


def test_naive_capture_time_is_rejected(tmp_path):
    spec = FEED_SPECS[0]
    with pytest.raises(ValueError, match="timezone-aware"):
        capture_event_discovery(
            tmp_path / "discovery",
            captured=datetime(2026, 11, 30, 16, 0),
            fetcher=_fetcher_for(spec, _rss("")),
            feed_specs=(spec,),
        )


def test_unregistered_feed_spec_cannot_expand_the_network_allowlist(tmp_path):
    spec = dict(FEED_SPECS[0])
    spec["source_uri"] = "https://attacker.example/feed.xml"
    with pytest.raises(ValueError, match="exact registered feed"):
        capture_event_discovery(
            tmp_path / "discovery",
            captured=CAPTURED,
            fetcher=lambda *_args: _response(_rss("")),
            feed_specs=(spec,),
        )


def test_registered_publisher_http_item_links_are_upgraded_to_https(tmp_path):
    spec = FEED_SPECS[1]
    payload = _rss(_item(
        "Payment and Settlement Statistics (October)",
        "http://www.boj.or.jp/en/statistics/set/kess/release/2026/kess2610.pdf",
        "Mon, 30 Nov 2026 11:00:00 GMT",
        "Bank of Japan payment and settlement systems.",
    ))
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=_fetcher_for(spec, payload),
        feed_specs=(spec,),
    )
    candidate = json.loads((tmp_path / "discovery" / "candidates.json").read_text())["candidates"][0]
    assert summary["candidate_count"] == 1
    assert candidate["feed_item_uri"].startswith("http://")
    assert candidate["source_uri"] == "https://www.boj.or.jp/en/statistics/set/kess/release/2026/kess2610.pdf"
    assert candidate["source_uri_normalization"] == "HTTP_TO_HTTPS_SAME_HOST"


def test_federal_reserve_brand_name_does_not_create_a_false_positive(tmp_path):
    spec = FEED_SPECS[0]
    payload = _rss(_item(
        "Federal Reserve announces College Fed Challenge winners",
        "https://www.federalreserve.gov/newsevents/pressreleases/other20261120b.htm",
        "Fri, 20 Nov 2026 21:15:00 GMT",
    ))
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=CAPTURED,
        fetcher=_fetcher_for(spec, payload),
        feed_specs=(spec,),
    )
    excluded = json.loads((tmp_path / "discovery" / "excluded_items.json").read_text())["items"]
    assert summary["candidate_count"] == 0
    assert excluded[0]["reason"] == "no_relevant_topic_match"


def test_publication_cutoff_uses_feed_receive_time_not_run_start(tmp_path):
    spec = FEED_SPECS[0]
    payload = _rss(_item(
        "Federal Reserve announces a payment-system review",
        "https://www.federalreserve.gov/newsevents/pressreleases/other20261130a.htm",
        "Mon, 30 Nov 2026 15:59:30 GMT",
    ))
    received = {
        "raw_bytes": payload,
        "received_at_utc": "2026-11-30T16:00:00Z",
        "http_date": None,
        "http_headers": {},
    }
    summary = capture_event_discovery(
        tmp_path / "discovery",
        captured=datetime(2026, 11, 30, 15, 59, tzinfo=timezone.utc),
        fetcher=lambda *_args: received,
        feed_specs=(spec,),
    )
    candidates = json.loads((tmp_path / "discovery" / "candidates.json").read_text())["candidates"]
    assert summary["candidate_count"] == 1
    assert candidates[0]["captured_at_utc"] == "2026-11-30T16:00:00.000000Z"
