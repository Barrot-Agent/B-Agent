from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json

import pytest

from barrot_agent.evolution.xrp_public_ingestion import (
    ALLOWED_HOSTS,
    EVENT_SOURCE_CAPTURE_SPECS,
    RawReceiptArchive,
    XRPIngestionError,
    _capture_event_timeline_registry,
    _capture_public_event_sources,
    _build_event_source_receipt_archive,
    _load_previous_event_source_receipt_archive,
    _load_legacy_event_source_receipt_seed,
    _event_source_capture_due,
    _normalized_event_source_html_text,
)


def _event(spec):
    return {
        "event_id": spec["event_id"],
        "event_type": "corporate",
        "event_name": f"Primary-source event {spec['event_id']}",
        "hypothesis_id": "stablecoin-access-on-xrpl",
        "domain": "institutional-payments",
        "hypothesis": "Native stablecoin access may broaden XRPL payment and settlement options.",
        "counter_hypothesis": "Listing or network availability does not establish material XRP spot demand.",
        "claim": f"Primary publisher announcement: {spec['event_id']}.",
        "source_id": spec["source_id"],
        "source_name": spec["source_id"],
        "source_url": spec["source_uri"],
        "independence_group": spec["source_id"],
        "source_status": "verified",
        "stance": "supports",
        "event_status": "occurred",
        "event_time_utc": "2026-11-11T20:00:00Z",
        "source_published_at_utc": "2026-11-11T20:01:00Z",
        "available_at_utc": "2026-11-12T04:00:00.000000Z",
        "captured_at_utc": "2026-11-12T04:00:00.000000Z",
        "raw_source_sha256": None,
        "assumptions": ["The publisher's dated announcement is authentic."],
        "falsification_conditions": ["A publisher correction materially reverses the announcement."],
        "related_entities": ["Coinbase", "Circle", "Ripple", "XRPL"],
        "tags": ["XRP", "stablecoin", "payments"],
    }


def _write_registry(path, events):
    path.write_text(
        json.dumps(
            {
                "artifact_type": "barrot.xrp.event_registry",
                "schema_version": "1.0.0",
                "registry_version": "test-primary-event-capture",
                "captured_at_utc": "2026-11-12T04:00:00.000000Z",
                "events": events,
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )


def _fetcher(*, received_at="2026-11-12T04:30:00.000000Z", marker_mismatch=()):
    specs = {spec["source_id"]: spec for spec in EVENT_SOURCE_CAPTURE_SPECS}

    def fetch(source_id, url):
        spec = specs[source_id]
        assert url == spec["source_uri"]
        markers = list(spec["required_markers"])
        if source_id in marker_mismatch:
            markers.pop()
        body = ("<html><body>" + " | ".join(markers) + "</body></html>").encode("utf-8")
        return {
            "raw_bytes": body,
            "payload": {"html_text": body.decode("utf-8")},
            "received_at_utc": received_at,
            "http_date": None,
            "http_headers": {"content-type": "text/html; charset=utf-8"},
        }

    return fetch


def _capture(tmp_path, *, received_at="2026-11-12T04:30:00.000000Z", marker_mismatch=()):
    registry = tmp_path / "events.json"
    _write_registry(registry, [_event(spec) for spec in EVENT_SOURCE_CAPTURE_SPECS])
    archive = RawReceiptArchive(tmp_path / "raw")
    receipts = []
    failures = []
    raw_only = []
    summary = _capture_public_event_sources(
        registry,
        fetcher=_fetcher(received_at=received_at, marker_mismatch=marker_mismatch),
        archive=archive,
        captured=datetime(2026, 11, 12, 4, 10, tzinfo=timezone.utc),
        receipts=receipts,
        failures=failures,
        raw_only=raw_only,
    )
    return registry, receipts, failures, raw_only, summary


def test_sbi_remit_primary_event_capture_spec_is_exact_and_allowlisted():
    spec = next(
        item for item in EVENT_SOURCE_CAPTURE_SPECS
        if item["source_id"] == "sbi_remit_xrp_odl_corridor_expansion_20230906"
    )
    assert spec["event_id"] == "sbi-remit-xrp-odl-corridors-2023-09-06"
    assert spec["source_uri"] == (
        "https://www.remit.co.jp/en/kaigaisoukin/information/release20230906/"
    )
    assert {
        "XRP-based International Money Transfer Service",
        "2023/09/06",
        "SBI Remit Co., Ltd.",
    }.issubset(set(spec["required_markers"]))
    assert "www.remit.co.jp" in ALLOWED_HOSTS


def test_primary_event_sources_create_digest_only_receipts_and_relink_at_capture_time(tmp_path):
    expected_count = len(EVENT_SOURCE_CAPTURE_SPECS)
    registry, receipts, failures, raw_only, capture = _capture(tmp_path)

    assert capture["status"] == "CAPTURED"
    assert capture["captured_event_count"] == expected_count
    assert capture["digest_only_receipt_count"] == expected_count
    assert capture["event_discovery_implemented"] is False
    assert failures == []
    assert len(receipts) == expected_count
    assert all(receipt["raw_bytes_retained"] is False for receipt in receipts)
    assert all(receipt["raw_payload_path"] is None for receipt in receipts)
    assert len(raw_only) == expected_count

    result = _capture_event_timeline_registry(
        registry,
        "2026-11-12T05:00:00.000000Z",
        raw_receipts=receipts,
    )
    assert result["event_count"] == expected_count
    assert result["receipt_complete"] is True
    assert result["public_receipt_relinkage"]["status"] == "LINKED"
    assert result["public_receipt_relinkage"]["linked_event_count"] == expected_count
    assert result["receipt_linkage"]["source_id_match_count"] == expected_count
    assert result["receipt_linkage"]["digest_only_verified_count"] == expected_count
    assert result["model_eligible"] is False
    assert result["forecast_status"] == "NOT_ISSUED"
    for event in result["timeline"]["event_timeline"]:
        assert event["known_at_utc"] == "2026-11-12T04:30:00.000000Z"
        assert event["receipt_status"] == "VERIFIED_CANONICAL_RECEIPT"
        assert event["receipt_source_id_match"] is True
        assert event["source_capture_history"][0]["captured_at_utc"] == "2026-11-12T04:00:00Z"
        assert event["source_capture_history"][-1]["captured_at_utc"] == "2026-11-12T04:30:00Z"
        assert event["source_capture_history"][-1]["raw_bytes_retained"] is False


def test_marker_mismatch_is_retained_as_unlinked_digest_only_evidence(tmp_path):
    expected_count = len(EVENT_SOURCE_CAPTURE_SPECS)
    mismatched_spec = EVENT_SOURCE_CAPTURE_SPECS[0]
    mismatched_source_id = mismatched_spec["source_id"]
    mismatched_event_id = mismatched_spec["event_id"]
    registry, receipts, failures, raw_only, capture = _capture(
        tmp_path,
        marker_mismatch=(mismatched_source_id,),
    )

    assert capture["status"] == "PARTIAL"
    assert capture["captured_event_count"] == expected_count - 1
    assert capture["marker_mismatch_count"] == 1
    # Marker-mismatched pages still retain an unlinked digest-only receipt.
    assert len(receipts) == expected_count
    assert len(failures) == 1
    assert failures[0]["raw_receipt_id"] in {receipt["receipt_id"] for receipt in receipts}

    result = _capture_event_timeline_registry(
        registry,
        "2026-11-12T05:00:00.000000Z",
        raw_receipts=receipts,
    )
    assert result["event_count"] == expected_count
    assert result["receipt_complete"] is False
    assert result["public_receipt_relinkage"]["linked_event_count"] == expected_count - 1
    statuses = {event["event_id"]: event["receipt_status"] for event in result["timeline"]["event_timeline"]}
    assert statuses[mismatched_event_id] == "MISSING_RAW_RECEIPT_HASH"


def test_future_primary_event_receipts_are_not_backdated_or_linked(tmp_path):
    expected_count = len(EVENT_SOURCE_CAPTURE_SPECS)
    registry, receipts, failures, raw_only, capture = _capture(
        tmp_path,
        received_at="2026-11-12T05:00:01.000000Z",
    )
    result = _capture_event_timeline_registry(
        registry,
        "2026-11-12T05:00:00.000000Z",
        raw_receipts=receipts,
    )
    assert result["event_count"] == expected_count
    assert result["receipt_complete"] is False
    assert result["public_receipt_relinkage"]["future_receipt_count"] == expected_count
    assert result["public_receipt_relinkage"]["linked_event_count"] == 0
    assert all(
        event["captured_at_utc"] == "2026-11-12T04:00:00Z"
        for event in result["timeline"]["event_timeline"]
    )


def test_tampered_primary_event_receipt_id_fails_closed(tmp_path):
    registry, receipts, failures, raw_only, capture = _capture(tmp_path)
    receipts[0]["receipt_id"] = "f" * 64
    with pytest.raises(XRPIngestionError, match="primary event receipt ID does not match canonical"):
        _capture_event_timeline_registry(
            registry,
            "2026-11-12T05:00:00.000000Z",
            raw_receipts=receipts,
        )


def test_primary_event_capture_schedule_is_daily_and_explicitly_overridable():
    before = datetime(2026, 11, 25, 0, 14, tzinfo=timezone.utc)
    daily = datetime(2026, 11, 25, 0, 15, tzinfo=timezone.utc)
    assert _event_source_capture_due(before, None) is False
    assert _event_source_capture_due(daily, None) is True
    assert _event_source_capture_due(daily, False) is False
    assert _event_source_capture_due(before, True) is True
    with pytest.raises(XRPIngestionError, match="capture_event_sources must be a boolean or None"):
        _event_source_capture_due(daily, "yes")


def test_ripple_coinbase_rlusd_primary_event_capture_spec_is_exact_and_allowlisted():
    spec = next(
        item for item in EVENT_SOURCE_CAPTURE_SPECS
        if item["source_id"] == "ripple_coinbase_rlusd_partnership_20261028"
    )
    assert spec["event_id"] == "ripple-coinbase-rlusd-partnership-2026-10-28"
    assert spec["source_uri"] == (
        "https://ripple.com/ripple-press/ripple-and-coinbase-partner-to-expand-access-to-rlusd/"
    )
    assert {
        "Ripple and Coinbase Partner to Expand Access to Ripple USD",
        "Oct 28, 2026",
        "Availability for Coinbase Global Exchange customers, including leveraging RLUSD as collateral, will follow.",
        "On Base, Ripple will provide liquidity to support the growth of RLUSD.",
    }.issubset(set(spec["required_markers"]))
    assert "ripple.com" in ALLOWED_HOSTS


def test_ripple_coinbase_primary_event_is_present_in_curated_registry():
    root = Path(__file__).resolve().parents[1]
    registry = json.loads(
        (root / "research" / "xrp_intelligence" / "event_registry_current.json").read_text(encoding="utf-8")
    )
    matches = [
        event for event in registry["events"]
        if event["event_id"] == "ripple-coinbase-rlusd-partnership-2026-10-28"
    ]
    assert len(matches) == 1
    event = matches[0]
    assert event["source_id"] == "ripple_coinbase_rlusd_partnership_20261028"
    assert event["source_url"] == (
        "https://ripple.com/ripple-press/ripple-and-coinbase-partner-to-expand-access-to-rlusd/"
    )
    assert event["source_status"] == "verified"
    assert event["raw_source_sha256"] is None
    assert event["captured_at_utc"] == "2026-11-26T13:13:03Z"


def test_ripple_xrp_holdings_primary_event_capture_spec_is_exact_and_allowlisted():
    spec = next(
        item for item in EVENT_SOURCE_CAPTURE_SPECS
        if item["source_id"] == "ripple_xrp_holdings_20260930"
    )
    assert spec["event_id"] == "ripple-xrp-holdings-2026-09-30"
    assert spec["source_uri"] == "https://ripple.com/xrp/"
    assert {
        "TOTAL XRP HELD BY RIPPLE: 36,809,481,946",
        "TOTAL XRP DISTRIBUTED: 63,176,123,712",
        "TOTAL XRP PLACED IN ESCROW: 31,700,000,000",
        "As of 09/30/26",
    }.issubset(set(spec["required_markers"]))
    assert "ripple.com" in ALLOWED_HOSTS


def test_ripple_xrp_holdings_event_is_present_in_curated_registry():
    root = Path(__file__).resolve().parents[1]
    registry = json.loads(
        (root / "research" / "xrp_intelligence" / "event_registry_current.json").read_text(encoding="utf-8")
    )
    matches = [
        event for event in registry["events"]
        if event["event_id"] == "ripple-xrp-holdings-2026-09-30"
    ]
    assert len(matches) == 1
    event = matches[0]
    assert event["source_id"] == "ripple_xrp_holdings_20260930"
    assert event["source_url"] == "https://ripple.com/xrp/"
    assert event["source_status"] == "verified"
    assert event["raw_source_sha256"] is None
    assert event["captured_at_utc"] == "2026-11-26T20:17:00Z"


@pytest.mark.parametrize(
    ("source_id", "event_id", "source_uri", "host", "markers"),
    [
        (
            "occ_ripple_national_trust_bank_cas_20261026",
            "ripple-national-trust-bank-occ-effective-2026-10-26",
            "https://apps.occ.gov/CAS/home/details?FilingID=RjzoD2gxmYOv&FilingSubtypeID=1093&FilingTypeID=2",
            "apps.occ.gov",
            ("2025-Charter-342347", "Ripple National Trust Bank", "Consummated/Effective", "10/26/2026"),
        ),
        (
            "occ_coinbase_national_trust_bank_20261106",
            "coinbase-national-trust-bank-occ-effective-2026-11-06",
            "https://apps.occ.gov/CAS/home/details?FilingID=3RAoRRek6o4j&FilingSubtypeID=1093&FilingTypeID=2",
            "apps.occ.gov",
            ("2025-Charter-343449", "Coinbase National Trust Company", "Consummated/Effective", "11/06/2026"),
        ),
        (
            "pnc_coinbase_usdc_pilot_20261109",
            "pnc-coinbase-usdc-incoming-pilot-2026-11-09",
            "https://pnc.mediaroom.com/2026-11-09-PNC-Bank-Launches-Incoming-Stablecoin-Payments-for-Corporate-and-Institutional-Banking-Clients",
            "pnc.mediaroom.com",
            ("Nov. 9, 2026", "USDC", "Ethereum blockchain", "Coinbase Payment products"),
        ),
        (
            "dbs_circle_usdc_access_20261118",
            "dbs-circle-usdc-institutional-access-2026-11-18",
            "https://www.dbs.com/newsroom/DBS_and_Circle_expand_institutional_access_to_USDC_in_Asia",
            "www.dbs.com",
            ("Singapore, 18 Nov 2026", "USDC", "24/7 USD-USDC settlement", "Project BLOOM"),
        ),
        (
            "sbi_holdings_circle_investment_release_20250609",
            "sbi-circle-investment-and-ripple-equity-stake-20250605",
            "https://www.sbigroup.co.jp/news/2025/0609_15491.html",
            "www.sbigroup.co.jp",
            ("2025年6月9日", "5,000万ドル", "SBIホールディングス", "Circle社", "約9%の株式を保有"),
        ),
        (
            "sbi_circle_holdings_jv_establishment_20250822",
            "sbi-circle-holdings-jv-established-20250822",
            "https://www.sbigroup.co.jp/news/2025/0822_15679.html",
            "www.sbigroup.co.jp",
            ("2025年8月22日", "Circle Internet Holdings, Inc.", "合弁会社を設立", "USDC"),
        ),
        (
            "sbi_startale_open_standard_jpysc_ousd_20261016",
            "sbi-startale-open-standard-jpysc-ousd-20261016",
            "https://www.sbigroup.co.jp/news/2026/1016_16665.html",
            "www.sbigroup.co.jp",
            ("2026年10月16日", "Open Standard", "JPYSC", "Open USD（OUSD）", "実証実験を検討"),
        ),
        (
            "sbi_vc_trade_ripple_rlusd_japan_launch_2026_06_24",
            "sbi-vc-trade-rlusd-japan-availability-2026-06-24",
            "https://www.sbigroup.co.jp/news/pr/2026/0624_16424.html",
            "www.sbigroup.co.jp",
            ("2026年6月24日", "RLUSD", "Ripple Labs Inc.", "イーサリアムチェーンのみの対応となります"),
        ),
    ],
)
def test_additional_first_party_event_specs_are_exact_and_present_in_registry(
    source_id, event_id, source_uri, host, markers
):
    spec = next(item for item in EVENT_SOURCE_CAPTURE_SPECS if item["source_id"] == source_id)
    assert spec["event_id"] == event_id
    assert spec["source_uri"] == source_uri
    # Marker expectations are evidence fragments; captured markers may contain the
    # exact phrase plus surrounding publisher text. Require each fragment to occur.
    assert all(any(marker in captured for captured in spec["required_markers"]) for marker in markers)
    assert host in ALLOWED_HOSTS

    root = Path(__file__).resolve().parents[1]
    registry = json.loads(
        (root / "research" / "xrp_intelligence" / "event_registry_current.json").read_text(encoding="utf-8")
    )
    matches = [event for event in registry["events"] if event["event_id"] == event_id]
    assert len(matches) == 1
    assert matches[0]["source_id"] == source_id
    assert matches[0]["source_url"] == source_uri
    assert matches[0]["source_status"] == "verified"

def test_primary_event_capture_matches_visible_html_text_across_inline_tags_and_entities(tmp_path):
    registry = tmp_path / "events.json"
    _write_registry(registry, [_event(spec) for spec in EVENT_SOURCE_CAPTURE_SPECS])
    archive = RawReceiptArchive(tmp_path / "raw")
    receipts = []
    failures = []
    raw_only = []
    markup_sources = {
        "sbi_holdings_circle_investment_release_20250609",
        "sbi_circle_holdings_jv_establishment_20250822",
        "sbi_startale_open_standard_jpysc_ousd_20261016",
        "sbi_vc_trade_ripple_rlusd_japan_launch_2026_06_24",
    }
    specs = {spec["source_id"]: spec for spec in EVENT_SOURCE_CAPTURE_SPECS}

    def fetch(source_id, url):
        spec = specs[source_id]
        assert url == spec["source_uri"]
        fragments = []
        for marker in spec["required_markers"]:
            rendered = marker
            if source_id == "sbi_holdings_circle_investment_release_20250609":
                if marker == "2025年6月9日":
                    rendered = "&#50;" + marker[1:]
                if "約9%" in marker:
                    rendered = marker.replace("%", "％", 1)
            if source_id in markup_sources:
                split = max(1, len(rendered) // 2)
                rendered = rendered[:split] + "<span>" + rendered[split:] + "</span>"
            fragments.append(f"<p>{rendered}</p>")
        body = (
            "<html><head><script>hidden-marker-must-not-count</script>"
            "<style>style-marker-must-not-count</style></head><body>"
            + "".join(fragments)
            + "</body></html>"
        ).encode("utf-8")
        return {
            "raw_bytes": body,
            "payload": {"html_text": body.decode("utf-8")},
            "received_at_utc": "2026-11-12T04:30:00.000000Z",
            "http_date": None,
            "http_headers": {"content-type": "text/html; charset=utf-8"},
        }

    summary = _capture_public_event_sources(
        registry,
        fetcher=fetch,
        archive=archive,
        captured=datetime(2026, 11, 12, 4, 10, tzinfo=timezone.utc),
        receipts=receipts,
        failures=failures,
        raw_only=raw_only,
    )

    assert summary["status"] == "CAPTURED"
    assert summary["captured_event_count"] == len(EVENT_SOURCE_CAPTURE_SPECS)
    assert summary["marker_mismatch_count"] == 0
    assert summary["failed_event_count"] == 0
    assert failures == []
    assert len(receipts) == len(EVENT_SOURCE_CAPTURE_SPECS)
    assert all(receipt["raw_bytes_retained"] is False for receipt in receipts)


def test_event_source_visible_text_normalizer_ignores_script_and_style_content():
    normalized = _normalized_event_source_html_text(
        b"<script>hidden-marker</script><style>hidden-style</style><p>Visible marker</p>"
    )
    assert "visible marker" in normalized
    assert "hidden-marker" not in normalized
    assert "hidden-style" not in normalized


def test_event_source_text_normalizer_extracts_meta_and_jsonld_without_executing_scripts():
    normalized = _normalized_event_source_html_text(
        """
        <html><head>
          <meta property="og:title" content="SBI Circle primary release">
          <meta name="description" content="2025年6月9日 5,000万ドル USDC">
          <script type="application/ld+json">
            {"@type":"NewsArticle","headline":"SBI Circle primary release",
             "datePublished":"2025-06-09","articleBody":"SBIホールディングス：2,500万ドル SBI新生銀行：2,500万ドル"}
          </script>
          <script>window.secret = "must-not-be-executed";</script>
        </head><body><p>Visible content</p></body></html>
        """.encode("utf-8")
    )
    assert "sbi circle primary release" in normalized
    assert "2025年6月9日" in normalized
    assert "5,000万ドル" in normalized
    assert "sbiホールディングス:2,500万ドル" in normalized
    assert "sbi新生銀行:2,500万ドル" in normalized
    assert "must-not-be-executed" not in normalized



def test_event_source_receipt_archive_round_trip_is_chain_bound_and_relinks_at_original_capture_time(tmp_path):
    registry, receipts, failures, raw_only, capture = _capture(tmp_path)
    assert capture["status"] == "CAPTURED"
    assert failures == []
    assert raw_only

    chain = {
        "schema_version": "barrot.xrp.cross-run-receipt-chain.v1",
        "current_run": {
            "run_id": "12345",
            "repository": "Barrot-Agent/B-Agent",
            "sha": "a" * 40,
        },
        "cross_run_chain_sha256": "b" * 64,
    }
    archive, current_count = _build_event_source_receipt_archive(
        [],
        receipts,
        chain,
        branch="main",
        repository="Barrot-Agent/B-Agent",
    )
    assert current_count == len(EVENT_SOURCE_CAPTURE_SPECS)
    assert archive["entry_count"] == len(EVENT_SOURCE_CAPTURE_SPECS)
    archive_path = tmp_path / "event_source_receipts.json"
    archive_path.write_text(json.dumps(archive, sort_keys=True), encoding="utf-8")
    chain_path = tmp_path / "cross_run_receipt_chain.json"
    chain_path.write_text(json.dumps(chain, sort_keys=True), encoding="utf-8")

    entries, status = _load_previous_event_source_receipt_archive(
        archive_path,
        expected_run_id="12345",
        previous_manifest_path=chain_path,
        expected_branch="main",
        expected_repository="Barrot-Agent/B-Agent",
    )
    assert status["status"] == "VERIFIED"
    assert status["entry_count"] == len(EVENT_SOURCE_CAPTURE_SPECS)

    timeline = _capture_event_timeline_registry(
        registry,
        "2026-11-12T05:00:00.000000Z",
        raw_receipts=[entry["receipt"] for entry in entries],
    )
    assert timeline["public_receipt_relinkage"]["linked_event_count"] == len(EVENT_SOURCE_CAPTURE_SPECS)
    assert timeline["receipt_complete"] is True
    assert timeline["model_eligible"] is False
    for event in timeline["timeline"]["event_timeline"]:
        assert event["known_at_utc"] == "2026-11-12T04:30:00.000000Z"
        assert event["receipt_status"] == "VERIFIED_CANONICAL_RECEIPT"
        assert event["source_capture_history"][-1]["receipt_id"]


def test_event_source_receipt_archive_carries_history_without_duplicate_receipts(tmp_path):
    first_root = tmp_path / "first"
    first_root.mkdir()
    _, first_receipts, _, _, _ = _capture(first_root)
    first_chain = {
        "current_run": {"run_id": "12345", "repository": "Barrot-Agent/B-Agent", "sha": "a" * 40},
        "cross_run_chain_sha256": "b" * 64,
    }
    first_archive, _ = _build_event_source_receipt_archive(
        [], first_receipts, first_chain, branch="main", repository="Barrot-Agent/B-Agent"
    )

    second_root = tmp_path / "second"
    second_root.mkdir()
    _, second_receipts, _, _, _ = _capture(
        second_root,
        received_at="2026-11-13T04:30:00.000000Z",
    )
    second_chain = {
        "current_run": {"run_id": "12346", "repository": "Barrot-Agent/B-Agent", "sha": "c" * 40},
        "cross_run_chain_sha256": "d" * 64,
    }
    second_archive, current_count = _build_event_source_receipt_archive(
        first_archive["entries"],
        second_receipts,
        second_chain,
        branch="main",
        repository="Barrot-Agent/B-Agent",
    )
    assert current_count == len(EVENT_SOURCE_CAPTURE_SPECS)
    assert second_archive["entry_count"] == len(EVENT_SOURCE_CAPTURE_SPECS) * 2
    assert {entry["source_run_id"] for entry in second_archive["entries"]} == {"12345", "12346"}
    assert len({entry["receipt"]["receipt_id"] for entry in second_archive["entries"]}) == second_archive["entry_count"]


def test_previous_event_source_receipt_archive_rejects_tampering_wrong_run_and_wrong_branch(tmp_path):
    _, receipts, _, _, _ = _capture(tmp_path)
    chain = {
        "schema_version": "barrot.xrp.cross-run-receipt-chain.v1",
        "current_run": {
            "run_id": "12345",
            "repository": "Barrot-Agent/B-Agent",
            "sha": "a" * 40,
        },
        "cross_run_chain_sha256": "b" * 64,
    }
    archive, _ = _build_event_source_receipt_archive(
        [], receipts, chain, branch="main", repository="Barrot-Agent/B-Agent"
    )
    archive_path = tmp_path / "event_source_receipts.json"
    chain_path = tmp_path / "cross_run_receipt_chain.json"
    chain_path.write_text(json.dumps(chain, sort_keys=True), encoding="utf-8")

    tampered = dict(archive)
    tampered["entries"] = [dict(entry) for entry in archive["entries"]]
    tampered["entries"][0] = dict(tampered["entries"][0])
    tampered["entries"][0]["receipt"] = dict(tampered["entries"][0]["receipt"])
    tampered["entries"][0]["receipt"]["raw_content_sha256"] = "f" * 64
    archive_path.write_text(json.dumps(tampered, sort_keys=True), encoding="utf-8")
    with pytest.raises(XRPIngestionError, match="archive SHA-256"):
        _load_previous_event_source_receipt_archive(
            archive_path,
            expected_run_id="12345",
            previous_manifest_path=chain_path,
            expected_branch="main",
            expected_repository="Barrot-Agent/B-Agent",
        )

    archive_path.write_text(json.dumps(archive, sort_keys=True), encoding="utf-8")
    with pytest.raises(XRPIngestionError, match="run ID"):
        _load_previous_event_source_receipt_archive(
            archive_path,
            expected_run_id="99999",
            previous_manifest_path=chain_path,
            expected_branch="main",
            expected_repository="Barrot-Agent/B-Agent",
        )
    with pytest.raises(XRPIngestionError, match="different branch"):
        _load_previous_event_source_receipt_archive(
            archive_path,
            expected_run_id="12345",
            previous_manifest_path=chain_path,
            expected_branch="integration/other",
            expected_repository="Barrot-Agent/B-Agent",
        )


def test_event_source_receipt_archive_excludes_marker_failed_publisher_pages(tmp_path):
    failed_spec = EVENT_SOURCE_CAPTURE_SPECS[0]
    _, receipts, failures, raw_only, capture = _capture(
        tmp_path,
        marker_mismatch=(failed_spec["source_id"],),
    )
    assert capture["marker_mismatch_count"] == 1
    assert capture["failed_event_count"] == 0
    assert capture["status"] == "PARTIAL"
    assert failures
    assert raw_only

    chain = {
        "current_run": {
            "run_id": "12347",
            "repository": "Barrot-Agent/B-Agent",
            "sha": "e" * 40,
        },
        "cross_run_chain_sha256": "f" * 64,
    }
    archive, current_count = _build_event_source_receipt_archive(
        [],
        receipts,
        chain,
        branch="main",
        repository="Barrot-Agent/B-Agent",
    )
    assert current_count == len(EVENT_SOURCE_CAPTURE_SPECS) - 1
    assert archive["entry_count"] == len(EVENT_SOURCE_CAPTURE_SPECS) - 1
    assert all(
        entry["receipt"]["source_id"] != failed_spec["source_id"]
        for entry in archive["entries"]
    )


def test_legacy_event_source_receipt_seed_restores_seven_verified_digest_only_events():
    seed_path = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "operations"
        / "xrp_legacy_event_source_receipt_seed_20261201.json"
    )
    entries, status = _load_legacy_event_source_receipt_seed(seed_path)
    assert status["status"] == "VERIFIED"
    assert status["source_run_id"] == "46548912497"
    assert status["entry_count"] == 7
    assert len({entry["receipt"]["receipt_id"] for entry in entries}) == 7
    assert all(entry["source_run_id"] == "46548912497" for entry in entries)
    assert all(entry["receipt"]["raw_bytes_retained"] is False for entry in entries)

    timeline = _capture_event_timeline_registry(
        None,
        "2026-12-01T21:17:07.512670Z",
        raw_receipts=[entry["receipt"] for entry in entries],
    )
    assert timeline["receipt_linkage"]["verified_receipt_count"] == 7
    assert timeline["receipt_linkage"]["digest_only_verified_count"] == 7
    assert timeline["receipt_linkage"]["raw_bytes_retained_verified_count"] == 0
    assert timeline["public_receipt_relinkage"]["linked_event_count"] == 7
    assert timeline["receipt_complete"] is False
    assert timeline["model_eligible"] is False

    current_chain = {
        "current_run": {
            "run_id": "90001",
            "repository": "Barrot-Agent/B-Agent",
            "sha": "a" * 40,
        },
        "cross_run_chain_sha256": "b" * 64,
    }
    archive, current_count = _build_event_source_receipt_archive(
        entries,
        [],
        current_chain,
        branch="main",
        repository="Barrot-Agent/B-Agent",
    )
    assert current_count == 0
    assert archive["source_run_id"] == "90001"
    assert archive["entry_count"] == 7
    assert {entry["source_run_id"] for entry in archive["entries"]} == {"46548912497"}


def test_legacy_event_source_receipt_seed_rejects_modified_contents(tmp_path):
    seed_path = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "operations"
        / "xrp_legacy_event_source_receipt_seed_20261201.json"
    )
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    seed["source_run_id"] = "99999"
    tampered_path = tmp_path / "tampered_seed.json"
    tampered_path.write_text(json.dumps(seed), encoding="utf-8")
    with pytest.raises(XRPIngestionError, match="unexpected source_run_id|artifact SHA-256"):
        _load_legacy_event_source_receipt_seed(tampered_path)
