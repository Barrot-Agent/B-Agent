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
            pattern = re.escape(term).replace(r"\ ", r"\s+")
            if re.search(r"(?<!\w)" + pattern + r"(?!\w)", normalized):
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



_HISTORY_ENTRY_SCHEMA = "barrot.xrp.event-discovery-history-entry.v1"
_HISTORY_MANIFEST_SCHEMA = "barrot.xrp.event-discovery-history.v1"
_HISTORY_ZERO_SHA256 = "0" * 64


def _history_canonical_bytes(value: Mapping[str, Any]) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _history_timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 string") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return _iso(parsed)


def _load_candidate_history(
    path: Path,
    manifest_path: Path,
) -> tuple[bytes, list[dict[str, Any]], dict[str, int], dict[str, str], str, dict[str, Any]]:
    raw = path.read_bytes()
    if not raw or not raw.endswith(b"\x0a"):
        raise ValueError("candidate history must be non-empty newline-terminated JSONL")
    records: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    first_seen: dict[str, str] = {}
    previous_sha256 = _HISTORY_ZERO_SHA256
    for sequence, line in enumerate(raw.splitlines(), start=1):
        if not line:
            raise ValueError(f"candidate history line {sequence} is empty")
        try:
            entry = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"candidate history line {sequence} is invalid JSON") from exc
        if not isinstance(entry, dict):
            raise ValueError(f"candidate history line {sequence} is not an object")
        if entry.get("schema_version") != _HISTORY_ENTRY_SCHEMA:
            raise ValueError(f"candidate history line {sequence} has an unknown schema")
        if entry.get("sequence") != sequence:
            raise ValueError(f"candidate history line {sequence} has a non-contiguous sequence")
        if entry.get("previous_entry_sha256") != previous_sha256:
            raise ValueError(f"candidate history line {sequence} breaks the hash chain")
        entry_sha256 = entry.get("entry_sha256")
        payload = {key: value for key, value in entry.items() if key != "entry_sha256"}
        calculated = hashlib.sha256(_history_canonical_bytes(payload)).hexdigest()
        if not isinstance(entry_sha256, str) or entry_sha256 != calculated:
            raise ValueError(f"candidate history line {sequence} has an invalid entry hash")
        candidate_id = entry.get("candidate_id")
        if not isinstance(candidate_id, str) or not re.fullmatch(r"[0-9a-f]{64}", candidate_id):
            raise ValueError(f"candidate history line {sequence} has an invalid candidate ID")
        observed_at = _history_timestamp(entry.get("observed_at_utc"), "observed_at_utc")
        first_seen_at = _history_timestamp(entry.get("first_seen_at_utc"), "first_seen_at_utc")
        expected_count = counts.get(candidate_id, 0) + 1
        expected_first_seen = first_seen.get(candidate_id, observed_at)
        if entry.get("observation_count") != expected_count:
            raise ValueError(f"candidate history line {sequence} has an invalid observation count")
        if first_seen_at != expected_first_seen:
            raise ValueError(f"candidate history line {sequence} changes first-seen time")
        expected_status = "FIRST_SEEN" if expected_count == 1 else "REOBSERVED"
        if entry.get("observation_status") != expected_status:
            raise ValueError(f"candidate history line {sequence} has an invalid observation status")
        if entry.get("model_eligible") is not False or entry.get("event_registry_admission") is not False:
            raise ValueError(f"candidate history line {sequence} improperly promotes a research candidate")
        counts[candidate_id] = expected_count
        first_seen[candidate_id] = expected_first_seen
        records.append(entry)
        previous_sha256 = entry_sha256

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("candidate history predecessor manifest is missing or invalid") from exc
    if not isinstance(manifest, dict):
        raise ValueError("candidate history predecessor manifest is not an object")
    if manifest.get("schema_version") != _HISTORY_MANIFEST_SCHEMA:
        raise ValueError("candidate history predecessor manifest has an unknown schema")
    if manifest.get("chain_verified") is not True:
        raise ValueError("candidate history predecessor manifest does not attest a verified chain")
    if manifest.get("history_sha256") != hashlib.sha256(raw).hexdigest():
        raise ValueError("candidate history bytes do not match the predecessor manifest hash")
    if manifest.get("record_count") != len(records):
        raise ValueError("candidate history record count does not match the predecessor manifest")
    if manifest.get("unique_candidate_count") != len(counts):
        raise ValueError("candidate history unique-candidate count does not match the predecessor manifest")
    if manifest.get("chain_head_sha256") != previous_sha256:
        raise ValueError("candidate history chain head does not match the predecessor manifest")
    if manifest.get("model_eligible") is not False or manifest.get("event_registry_admission") is not False:
        raise ValueError("candidate history predecessor manifest improperly promotes research candidates")
    if manifest.get("status") not in {"BOOTSTRAP", "BOOTSTRAP_WITH_LEGACY_GAP", "CONTINUED"}:
        raise ValueError("candidate history predecessor manifest has a blocked or unknown status")
    expected_continuity = manifest.get("status") == "CONTINUED"
    if manifest.get("continuity_verified") is not expected_continuity:
        raise ValueError("candidate history predecessor continuity status is inconsistent")
    return raw, records, counts, first_seen, previous_sha256, manifest


def _append_candidate_history(
    output_dir: Path,
    candidates: list[dict[str, Any]],
    *,
    previous_history_path: str | Path | None,
    previous_history_manifest_path: str | Path | None,
    previous_history_run_id: str | None,
) -> dict[str, Any]:
    history_path = output_dir.parent / "candidate_history.jsonl"
    manifest_path = output_dir.parent / "candidate_history_manifest.json"
    previous_bytes = b""
    records: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    first_seen: dict[str, str] = {}
    previous_sha256 = _HISTORY_ZERO_SHA256
    predecessor_present = False
    previous_manifest: dict[str, Any] | None = None

    if previous_history_path:
        predecessor = Path(previous_history_path)
        if predecessor.is_file():
            predecessor_present = True
            previous_bytes = predecessor.read_bytes()
            try:
                if not previous_history_manifest_path:
                    raise ValueError("candidate history predecessor manifest path is missing")
                previous_bytes, records, counts, first_seen, previous_sha256, previous_manifest = _load_candidate_history(
                    predecessor, Path(previous_history_manifest_path)
                )
            except (OSError, ValueError) as exc:
                if not history_path.exists():
                    history_path.write_bytes(previous_bytes)
                manifest = {
                    "schema_version": _HISTORY_MANIFEST_SCHEMA,
                    "artifact_type": "barrot.xrp.event_discovery_history_manifest",
                    "status": "BLOCKED_INVALID_PREDECESSOR",
                    "previous_history_run_id": previous_history_run_id,
                    "previous_history_present": True,
                    "continuity_verified": False,
                    "chain_verified": False,
                    "record_count": 0,
                    "unique_candidate_count": 0,
                    "history_sha256": hashlib.sha256(previous_bytes).hexdigest(),
                    "history_coverage_status": "BLOCKED_INVALID_PREDECESSOR",
                    "predecessor_error": str(exc)[:400],
                    "model_eligible": False,
                    "event_registry_admission": False,
                }
                _write_json(manifest_path, manifest)
                return manifest

    continuity_verified = predecessor_present
    if previous_manifest is not None:
        history_coverage_status = previous_manifest.get("history_coverage_status")
        if not history_coverage_status:
            history_coverage_status = (
                "LEGACY_GAP_BEFORE_FIRST_CAPTURE"
                if previous_manifest.get("status") == "BOOTSTRAP_WITH_LEGACY_GAP"
                else "FROM_FIRST_CAPTURE"
                if previous_manifest.get("status") == "BOOTSTRAP"
                else "UNKNOWN_LEGACY_COVERAGE"
            )
    else:
        history_coverage_status = (
            "LEGACY_GAP_BEFORE_FIRST_CAPTURE" if previous_history_run_id else "FROM_FIRST_CAPTURE"
        )
    status = (
        "CONTINUED" if continuity_verified
        else "BOOTSTRAP_WITH_LEGACY_GAP" if previous_history_run_id
        else "BOOTSTRAP"
    )
    new_lines: list[bytes] = []
    first_seen_count = 0
    reobserved_count = 0
    for candidate in candidates:
        candidate_id = candidate["candidate_id"]
        observed_at = _history_timestamp(candidate["captured_at_utc"], "candidate.captured_at_utc")
        observation_count = counts.get(candidate_id, 0) + 1
        first_seen_at = first_seen.get(candidate_id, observed_at)
        observation_status = "FIRST_SEEN" if observation_count == 1 else "REOBSERVED"
        if observation_status == "FIRST_SEEN":
            first_seen_count += 1
        else:
            reobserved_count += 1
        payload = {
            "schema_version": _HISTORY_ENTRY_SCHEMA,
            "sequence": len(records) + len(new_lines) + 1,
            "previous_entry_sha256": previous_sha256,
            "candidate_id": candidate_id,
            "observation_status": observation_status,
            "first_seen_at_utc": first_seen_at,
            "observed_at_utc": observed_at,
            "observation_count": observation_count,
            "feed_source_id": candidate["feed_source_id"],
            "publisher": candidate["publisher"],
            "publisher_independence_group": candidate["publisher_independence_group"],
            "title": candidate["title"],
            "source_uri": candidate["source_uri"],
            "source_published_at_utc": candidate["source_published_at_utc"],
            "source_published_date": candidate["source_published_date"],
            "matched_topics": candidate["matched_topics"],
            "feed_raw_sha256": candidate["feed_raw_sha256"],
            "receipt_id": candidate["receipt_id"],
            "review_status": "UNREVIEWED",
            "research_only": True,
            "event_registry_admission": False,
            "model_eligible": False,
        }
        entry_sha256 = hashlib.sha256(_history_canonical_bytes(payload)).hexdigest()
        entry = {**payload, "entry_sha256": entry_sha256}
        new_lines.append(_history_canonical_bytes(entry) + b"\x0a")
        counts[candidate_id] = observation_count
        first_seen[candidate_id] = first_seen_at
        previous_sha256 = entry_sha256

    combined = previous_bytes + b"".join(new_lines)
    if combined:
        history_path.write_bytes(combined)
    manifest = {
        "schema_version": _HISTORY_MANIFEST_SCHEMA,
        "artifact_type": "barrot.xrp.event_discovery_history_manifest",
        "status": status,
        "previous_history_run_id": previous_history_run_id,
        "previous_history_present": predecessor_present,
        "continuity_verified": continuity_verified,
        "history_coverage_status": history_coverage_status,
        "chain_verified": True,
        "record_count": len(records) + len(new_lines),
        "unique_candidate_count": len(counts),
        "new_observation_count": len(new_lines),
        "first_seen_count": first_seen_count,
        "reobserved_count": reobserved_count,
        "chain_head_sha256": previous_sha256,
        "history_sha256": hashlib.sha256(combined).hexdigest(),
        "model_eligible": False,
        "event_registry_admission": False,
    }
    _write_json(manifest_path, manifest)
    return manifest


def capture_event_discovery(
    output_dir: str | Path,
    *,
    captured: datetime,
    fetcher: Callable[[str, str], Mapping[str, Any]] = fetch_public_xml,
    feed_specs: tuple[Mapping[str, str], ...] = FEED_SPECS,
    previous_history_path: str | Path | None = None,
    previous_history_manifest_path: str | Path | None = None,
    previous_history_run_id: str | None = None,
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

    candidate_history = _append_candidate_history(
        output,
        candidates,
        previous_history_path=previous_history_path,
        previous_history_manifest_path=previous_history_manifest_path,
        previous_history_run_id=previous_history_run_id,
    )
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
        "candidate_history": candidate_history,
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
            "Candidate observations are kept in a SHA-256 hash-chained cross-run JSONL ledger; GitHub artifact retention is 90 days and is not WORM or an external timestamp anchor.",
            "Candidate history remains research-only, unreviewed and ineligible for curated event-registry admission or model features.",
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
    parser.add_argument("--previous-history-path")
    parser.add_argument("--previous-history-manifest-path")
    parser.add_argument("--previous-history-run-id")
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
    capture_event_discovery(
        args.output_dir,
        captured=captured,
        previous_history_path=args.previous_history_path,
        previous_history_manifest_path=args.previous_history_manifest_path,
        previous_history_run_id=args.previous_history_run_id,
    )


if __name__ == "__main__":
    main()
