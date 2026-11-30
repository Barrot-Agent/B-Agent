"""Bounded discovery of XRP-relevant candidates from official macro/regulatory feeds.

This module discovers titles and source links only. It does not decide that an
item is an XRP event, infer event time, amend the curated event registry, create
market features, or authorize forecasts. All candidates remain unreviewed and
model-ineligible. Feed bytes are processed in memory and retained as
digest-only receipts until publisher redistribution terms are reviewed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable, Mapping
from urllib.parse import urljoin, urlsplit
from urllib.request import Request

from .xrp_public_ingestion import (
    MAX_RESPONSE_BYTES,
    RawReceiptArchive,
    _capture_http_headers,
    _iso,
    _open_public_request,
)

MAX_ITEMS_PER_FEED = 250
MAX_CANDIDATES = 500
_XML_CONTENT_TYPES = (
    "application/rss+xml",
    "application/atom+xml",
    "application/xml",
    "text/xml",
)
_FEED_RAW_ONLY_REASON = (
    "Official feed XML is processed in memory for candidate discovery; "
    "publisher redistribution terms have not been reviewed, so only a SHA-256 receipt is retained."
)

FEED_SPECS = (
    {
        "source_id": "federal_reserve_press_releases_rss",
        "source_uri": "https://www.federalreserve.gov/feeds/press_all.xml",
        "host": "www.federalreserve.gov",
        "publisher": "Board of Governors of the Federal Reserve System",
        "independence_group": "federal_reserve_board",
        "language": "en",
    },
    {
        "source_id": "bank_of_japan_news_rss_en",
        "source_uri": "https://www.boj.or.jp/en/rss/whatsnew.xml",
        "host": "www.boj.or.jp",
        "publisher": "Bank of Japan",
        "independence_group": "bank_of_japan",
        "language": "en",
    },
    {
        "source_id": "ecb_press_releases_rss",
        "source_uri": "https://www.ecb.europa.eu/rss/press.html",
        "host": "www.ecb.europa.eu",
        "publisher": "European Central Bank",
        "independence_group": "european_central_bank",
        "language": "en",
    },
)

DISABLED_FEED_POLICIES = (
    {
        "source_id": "cftc_press_releases_rss",
        "source_uri": "https://www.cftc.gov/RSS/index.htm",
        "status": "DISABLED_BY_PUBLISHER",
        "reason": (
            "The CFTC's official RSS index states that all listed topic feeds "
            "are temporarily disabled as of October 2026. Do not poll guessed feed URLs."
        ),
    },
)

_TOPIC_TERMS = {
    "digital_assets": (
        "xrp", "ripple", "crypto", "cryptocurrency", "digital asset",
        "digital assets", "blockchain", "tokenization", "tokenised", "tokenized",
        "stablecoin", "stablecoins", "digital currency",
    ),
    "payments_and_settlement": (
        "payment", "payments", "settlement", "remittance", "cross-border",
        "cross border", "payment system", "payment systems", "cbdc",
        "central bank digital currency",
    ),
    "market_structure_and_liquidity": (
        "market structure", "market liquidity", "liquidity", "derivatives",
        "futures", "options", "clearing", "collateral", "custody", "exchange",
    ),
    "banking_and_capital": (
        "bank", "banks", "banking", "deposit", "deposits", "capital",
        "reserve balances", "reserve requirements", "reserve account", "reserve accounts",
        "treasury", "financial institution", "financial stability", "credit", "funding",
    ),
    "monetary_and_macro": (
        "monetary policy", "interest rate", "policy rate", "inflation",
        "foreign exchange", "exchange rate", "fomc", "bond purchase",
        "central bank", "yield curve",
    ),
    "regulation_and_supervision": (
        "regulation", "regulatory", "supervision", "enforcement", "licensing",
        "charter", "rulemaking", "rule making", "securities", "sanctions",
    ),
    "geopolitics_and_trade": (
        "geopolitical", "geopolitics", "sanction", "sanctions", "tariff",
        "tariffs", "trade policy", "capital controls", "export controls",
    ),
}


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _utc_capture(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("captured must be timezone-aware")
    return _iso(value)


def _received_at(response: Mapping[str, Any], fallback: datetime) -> str:
    value = response.get("received_at_utc")
    if value is None:
        return _iso(fallback)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("received_at_utc must be a timezone-aware ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("received_at_utc must be a timezone-aware ISO-8601 string") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("received_at_utc must include a timezone")
    return _iso(parsed)


def fetch_public_xml(source_id: str, url: str) -> dict[str, Any]:
    """Fetch one exact registered HTTPS feed without credentials or redirects."""
    spec = next((item for item in FEED_SPECS if item["source_id"] == source_id), None)
    if spec is None or url != spec["source_uri"]:
        raise ValueError("event-discovery feed is not registered")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != spec["host"]:
        raise ValueError("event-discovery feed host is not allowlisted")
    request = Request(
        url,
        headers={
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9",
            "User-Agent": "Barrot-XRP-Event-Discovery/1.0",
            "Cache-Control": "no-cache",
        },
    )
    with _open_public_request(request, timeout=15) as response:
        final_url = urlsplit(response.geturl())
        if final_url.scheme != "https" or final_url.hostname != spec["host"]:
            raise ValueError("event-discovery feed redirected outside its registered host")
        content_type = response.headers.get("Content-Type", "").lower()
        if not content_type.startswith(_XML_CONTENT_TYPES):
            raise ValueError(f"event-discovery response is not XML for {source_id}")
        raw_bytes = response.read(MAX_RESPONSE_BYTES + 1)
        http_date = response.headers.get("Date")
        http_headers = _capture_http_headers(response.headers)
    if not raw_bytes or len(raw_bytes) > MAX_RESPONSE_BYTES:
        raise ValueError(f"event-discovery response size is invalid for {source_id}")
    return {
        "raw_bytes": raw_bytes,
        "http_date": http_date,
        "http_headers": http_headers,
        "received_at_utc": _iso(datetime.now(timezone.utc)),
    }


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _element_text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    value = " ".join(part.strip() for part in element.itertext() if part and part.strip())
    return re.sub(r"\s+", " ", value).strip()


def _child_text(element: ET.Element, names: tuple[str, ...]) -> str:
    for child in list(element):
        if _local_name(child.tag) in names:
            return _element_text(child)
    return ""


def _item_link(element: ET.Element, feed_uri: str) -> str:
    for child in list(element):
        if _local_name(child.tag) != "link":
            continue
        href = child.attrib.get("href")
        rel = child.attrib.get("rel", "alternate").lower()
        if href and rel in {"", "alternate"}:
            return urljoin(feed_uri, href.strip())
        text = _element_text(child)
        if text:
            return urljoin(feed_uri, text)
    return ""


def _feed_items(raw_bytes: bytes) -> list[ET.Element]:
    root = ET.fromstring(raw_bytes)
    root_name = _local_name(root.tag)
    if root_name == "rss":
        channel = next((child for child in list(root) if _local_name(child.tag) == "channel"), root)
        return [child for child in list(channel) if _local_name(child.tag) == "item"][:MAX_ITEMS_PER_FEED]
    if root_name == "feed":
        return [child for child in list(root) if _local_name(child.tag) == "entry"][:MAX_ITEMS_PER_FEED]
    if root_name == "rdf":
        return [child for child in list(root) if _local_name(child.tag) == "item"][:MAX_ITEMS_PER_FEED]
    return [
        child for child in root.iter()
        if _local_name(child.tag) in {"item", "entry"}
    ][:MAX_ITEMS_PER_FEED]


def _published_fields(value: str) -> tuple[str | None, str | None]:
    text = value.strip()
    if not text:
        return None, None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None, text
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return None, None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None, None
    return _iso(parsed), None


def _matched_topics(text: str) -> tuple[list[str], list[str]]:
    normalized = re.sub(r"\s+", " ", text.casefold())
    topics: list[str] = []
    terms: list[str] = []
    for topic, topic_terms in _TOPIC_TERMS.items():
        matched = []
        for term in topic_terms:
            pattern = re.escape(term).replace(r"\\ ", r"\\s+")
            if re.search(r"(?<!\\w)" + pattern + r"(?!\\w)", normalized):
                matched.append(term)
        if matched:
            topics.append(topic)
            terms.extend(matched)
    return topics, sorted(set(terms))


def _canonical_item_uri(item_uri: str, expected_host: str) -> str | None:
    """Upgrade same-publisher HTTP links to HTTPS without following redirects."""
    parsed = urlsplit(item_uri)
    try:
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname != expected_host
        or parsed.username is not None
        or parsed.password is not None
        or port not in {None, 80, 443}
    ):
        return None
    return parsed._replace(
        scheme="https",
        netloc=expected_host,
        fragment="",
    ).geturl()


def _candidate_identity(
    source_id: str,
    source_uri: str,
    title: str,
    published_at: str | None,
    published_date: str | None,
) -> str:
    identity = {
        "feed_source_id": source_id,
        "source_uri": source_uri,
        "title": title,
        "source_published_at_utc": published_at,
        "source_published_date": published_date,
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def capture_event_discovery(
    output_dir: str | Path,
    *,
    captured: datetime,
    fetcher: Callable[[str, str], Mapping[str, Any]] = fetch_public_xml,
    feed_specs: tuple[Mapping[str, str], ...] = FEED_SPECS,
) -> dict[str, Any]:
    """Capture official feeds and emit stable-ID, unreviewed candidate records."""
    captured_s = _utc_capture(captured)
    canonical_specs = {item["source_id"]: item for item in FEED_SPECS}
    for spec in feed_specs:
        if canonical_specs.get(spec.get("source_id")) != dict(spec):
            raise ValueError("event-discovery feed specification is not an exact registered feed")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    archive = RawReceiptArchive(output / "raw_archive")
    candidates: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    feed_summaries: list[dict[str, Any]] = []
    seen_candidate_ids: set[str] = set()
    duplicate_count = 0
    successful_feed_count = 0

    for spec in feed_specs:
        source_id = spec["source_id"]
        source_uri = spec["source_uri"]
        response: Mapping[str, Any] | None = None
        try:
            response = fetcher(source_id, source_uri)
            if not isinstance(response, Mapping):
                raise ValueError("feed fetcher response must be a mapping")
            raw_bytes = response.get("raw_bytes")
            if not isinstance(raw_bytes, bytes) or not raw_bytes:
                raise ValueError("feed response must contain non-empty raw bytes")
            if len(raw_bytes) > MAX_RESPONSE_BYTES:
                raise ValueError("feed response exceeds the public capture size limit")
            received_at_s = _received_at(response, captured)
            receipt = archive.store(
                source_id=source_id,
                source_uri=source_uri,
                captured_at_utc=received_at_s,
                raw_bytes=raw_bytes,
                source_data_as_of_utc=None,
                model_eligible=False,
                raw_only_reason=_FEED_RAW_ONLY_REASON,
                source_http_date=response.get("http_date"),
                source_http_headers=response.get("http_headers"),
                retain_raw_bytes=False,
                raw_retention_reason=_FEED_RAW_ONLY_REASON,
            )
        except Exception as exc:
            failures.append({
                "source_id": source_id,
                "source_uri": source_uri,
                "captured_at_utc": captured_s,
                "error_type": type(exc).__name__,
                "error": str(exc)[:400],
            })
            feed_summaries.append({
                "source_id": source_id,
                "publisher": spec["publisher"],
                "status": "FAILED",
                "candidate_count": 0,
                "receipt_id": None,
            })
            continue

        try:
            items = _feed_items(raw_bytes)
        except ET.ParseError as exc:
            failures.append({
                "source_id": source_id,
                "source_uri": source_uri,
                "captured_at_utc": received_at_s,
                "error_type": "XMLParseError",
                "error": str(exc)[:400],
                "receipt_id": receipt["receipt_id"],
            })
            feed_summaries.append({
                "source_id": source_id,
                "publisher": spec["publisher"],
                "status": "INVALID_XML",
                "candidate_count": 0,
                "receipt_id": receipt["receipt_id"],
                "raw_content_sha256": receipt["raw_content_sha256"],
            })
            continue

        successful_feed_count += 1
        feed_candidate_count = 0
        feed_excluded_count = 0
        feed_duplicate_count = 0
        for item in items:
            title = _child_text(item, ("title",))[:500]
            item_uri = _item_link(item, source_uri)
            if not title or not item_uri:
                excluded.append({
                    "source_id": source_id,
                    "title": title or None,
                    "source_uri": item_uri or None,
                    "reason": "missing_title_or_link",
                })
                feed_excluded_count += 1
                continue
            canonical_uri = _canonical_item_uri(item_uri, spec["host"])
            if canonical_uri is None:
                excluded.append({
                    "source_id": source_id,
                    "title": title,
                    "source_uri": item_uri,
                    "reason": "off_domain_or_unsafe_item_link",
                })
                feed_excluded_count += 1
                continue
            published_value = _child_text(item, ("pubdate", "published", "updated", "date"))
            published_at, published_date = _published_fields(published_value)
            received_at = datetime.fromisoformat(received_at_s.replace("Z", "+00:00"))
            if published_at and datetime.fromisoformat(published_at.replace("Z", "+00:00")) > received_at:
                excluded.append({
                    "source_id": source_id,
                    "title": title,
                    "source_uri": item_uri,
                    "source_published_at_utc": published_at,
                    "reason": "publication_after_capture",
                })
                feed_excluded_count += 1
                continue
            searchable_text = " ".join((
                title,
                _child_text(item, ("description", "summary", "content", "encoded"))[:5000],
            ))
            topics, terms = _matched_topics(searchable_text)
            if not topics:
                excluded.append({
                    "source_id": source_id,
                    "title": title,
                    "source_uri": item_uri,
                    "source_published_at_utc": published_at,
                    "source_published_date": published_date,
                    "reason": "no_relevant_topic_match",
                })
                feed_excluded_count += 1
                continue
            candidate_id = _candidate_identity(
                source_id, canonical_uri, title, published_at, published_date
            )
            if candidate_id in seen_candidate_ids:
                duplicate_count += 1
                feed_duplicate_count += 1
                continue
            seen_candidate_ids.add(candidate_id)
            candidates.append({
                "schema_version": "1.0.0",
                "artifact_type": "barrot.xrp.event_discovery_candidate",
                "candidate_id": candidate_id,
                "feed_source_id": source_id,
                "feed_uri": source_uri,
                "publisher": spec["publisher"],
                "publisher_independence_group": spec["independence_group"],
                "language": spec["language"],
                "title": title,
                "feed_item_uri": item_uri,
                "source_uri": canonical_uri,
                "source_uri_normalization": (
                    "HTTP_TO_HTTPS_SAME_HOST" if item_uri.startswith("http://") else "UNCHANGED_HTTPS"
                ),
                "source_published_at_utc": published_at,
                "source_published_date": published_date,
                "publication_time_status": (
                    "VERIFIED_TIMESTAMP" if published_at else "DATE_ONLY" if published_date else "UNKNOWN"
                ),
                "captured_at_utc": received_at_s,
                "matched_topics": topics,
                "matched_terms": terms,
                "feed_raw_sha256": receipt["raw_content_sha256"],
                "receipt_id": receipt["receipt_id"],
                "review_status": "UNREVIEWED",
                "review_required": True,
                "event_time_utc": None,
                "event_registry_admission": False,
                "model_eligible": False,
                "research_only": True,
                "forecast_status": "NOT_ISSUED",
            })
            feed_candidate_count += 1
            if len(candidates) >= MAX_CANDIDATES:
                break
        feed_summaries.append({
            "source_id": source_id,
            "publisher": spec["publisher"],
            "independence_group": spec["independence_group"],
            "status": "CAPTURED",
            "item_count": len(items),
            "candidate_count": feed_candidate_count,
            "excluded_count": feed_excluded_count,
            "duplicate_count": feed_duplicate_count,
            "receipt_id": receipt["receipt_id"],
            "raw_content_sha256": receipt["raw_content_sha256"],
        })
        if len(candidates) >= MAX_CANDIDATES:
            break

    receipt_manifest = archive.write_manifest(
        output / "receipt_chain_manifest.json",
        cross_run_path=output / "cross_run_receipt_chain.json",
    )
    summary = {
        "schema_version": "1.0.0",
        "artifact_type": "barrot.xrp.event_discovery_summary",
        "captured_at_utc": captured_s,
        "status": (
            "BLOCKED_OR_FAILED" if successful_feed_count == 0 and failures
            else "PARTIAL" if failures
            else "CAPTURED"
        ),
        "event_discovery_implemented": True,
        "feed_count": len(feed_specs),
        "successful_feed_count": successful_feed_count,
        "failed_feed_count": len(failures),
        "candidate_count": len(candidates),
        "excluded_item_count": len(excluded),
        "duplicate_count": duplicate_count,
        "receipt_count": len(archive.receipts),
        "source_independence_groups": sorted({
            item["independence_group"] for item in feed_specs
        }),
        "feed_summaries": feed_summaries,
        "disabled_feed_policies": list(DISABLED_FEED_POLICIES),
        "event_registry_admission": False,
        "model_eligible": False,
        "forecast_status": "NOT_ISSUED",
        "receipt_chain_verification": {
            "verification_status": receipt_manifest["verification_status"],
            "receipt_count": receipt_manifest["receipt_count"],
            "chain_head_sha256": receipt_manifest["chain_head_sha256"],
            "receipt_log_sha256": receipt_manifest["receipt_log_sha256"],
            "chain_log_sha256": receipt_manifest["chain_log_sha256"],
        },
        "limitations": [
            "Candidates are feed headlines and source links, not verified XRP events.",
            "Publisher publication time is not assumed to be event time.",
            "Descriptions are used in memory for keyword matching and are not persisted.",
            "Feed bytes are digest-only because publisher redistribution terms have not been reviewed.",
            "Candidates are not inserted into the curated event registry or point-in-time market features.",
            "Stable candidate IDs support downstream deduplication; this first version does not merge a durable cross-run candidate database.",
            "CFTC RSS feeds are omitted because the publisher currently reports them temporarily disabled.",
        ],
    }
    _write_json(output / "candidates.json", {
        "schema_version": "1.0.0",
        "artifact_type": "barrot.xrp.event_discovery_candidates",
        "captured_at_utc": captured_s,
        "candidate_count": len(candidates),
        "model_eligible": False,
        "candidates": candidates,
    })
    _write_json(output / "excluded_items.json", {
        "schema_version": "1.0.0",
        "artifact_type": "barrot.xrp.event_discovery_exclusions",
        "captured_at_utc": captured_s,
        "excluded_item_count": len(excluded),
        "items": excluded,
    })
    _write_json(output / "source_failures.json", {
        "schema_version": "1.0.0",
        "artifact_type": "barrot.xrp.event_discovery_source_failures",
        "captured_at_utc": captured_s,
        "failure_count": len(failures),
        "failures": failures,
    })
    _write_json(output / "receipt_manifest.json", archive.receipts)
    _write_json(output / "summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Discover research-only XRP event candidates from official public feeds.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--captured-at-utc")
    args = parser.parse_args()
    if args.captured_at_utc:
        try:
            captured = datetime.fromisoformat(args.captured_at_utc.replace("Z", "+00:00"))
        except ValueError as exc:
            raise SystemExit("--captured-at-utc must be ISO-8601") from exc
        if captured.tzinfo is None or captured.utcoffset() is None:
            raise SystemExit("--captured-at-utc must include a timezone")
    else:
        captured = datetime.now(timezone.utc)
    capture_event_discovery(args.output_dir, captured=captured)


if __name__ == "__main__":
    main()
