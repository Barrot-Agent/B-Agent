"""Content-addressed raw receipt archive and shared ingestion primitives.

Extracted incrementally from ``xrp_public_ingestion.py`` to isolate write-once
SHA-256 receipt storage, hash-chain verification, canonical JSON encoding, and
HTTP failure/provenance constants. All public and legacy symbols remain
re-exported from ``barrot_agent.evolution.xrp_public_ingestion``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Mapping

MAX_RESPONSE_BYTES = 10 * 1024 * 1024

HTTP_PROVENANCE_HEADER_NAMES = frozenset({
    "age", "cache-control", "content-type", "content-encoding",
    "etag", "expires", "last-modified", "cf-cache-status", "x-cache",
})


class XRPIngestionError(ValueError):
    """A public market-data response cannot be safely ingested."""


class XRPSourceHTTPError(XRPIngestionError):
    """An HTTP response failure with a preserved provider status code."""

    def __init__(self, source_id: str, status_code: int, reason: str = "") -> None:
        self.source_id = source_id
        self.status_code = int(status_code)
        self.reason = str(reason)[:160]
        super().__init__(f"public fetch failed for {source_id} (HTTP {self.status_code})")



def _canonical(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )



def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write(_canonical(value))
        handle.write("\n")



class RawReceiptArchive:
    """Write-once raw payloads with canonical receipts and a verifiable per-run hash chain."""

    _CHAIN_ZERO = "0" * 64

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.raw_root = self.root / "sha256"
        self.raw_root.mkdir(parents=True, exist_ok=True)
        self.receipts_path = self.root / "receipts.jsonl"
        self.chain_path = self.root / "receipt_chain.jsonl"
        self.receipts: list[dict[str, Any]] = []
        self._chain_head = self._CHAIN_ZERO
        self._chain_count = 0
        self._legacy_chain_bootstrap = False
        self.cross_run_manifest: dict[str, Any] | None = None

        if self.chain_path.exists() and not self.receipts_path.exists():
            raise XRPIngestionError("receipt chain exists without its canonical receipt log")
        if self.receipts_path.exists():
            existing = self._read_receipts()
            if self.chain_path.exists():
                verification = self.verify()
            elif existing:
                # Preserve valid pre-chain archives. Their current bytes are
                # verified before a chain is added; the bootstrap itself is
                # explicitly recorded and is not represented as a prior anchor.
                self._legacy_chain_bootstrap = True
                for receipt in existing:
                    self._verify_receipt(receipt)
                    self._append_chain_record(receipt)
                verification = self.verify()
            else:
                verification = self.verify()
            self.receipts = existing
            self._chain_head = verification["chain_head_sha256"]
            self._chain_count = verification["receipt_count"]

    def _read_receipts(self) -> list[dict[str, Any]]:
        if not self.receipts_path.exists():
            return []
        content = self.receipts_path.read_text(encoding="utf-8")
        if not content:
            return []
        receipts = []
        for line_number, line in enumerate(content.splitlines(), start=1):
            if not line.strip():
                raise XRPIngestionError(f"receipt log contains an empty line at {line_number}")
            try:
                receipt = json.loads(line)
            except json.JSONDecodeError as exc:
                raise XRPIngestionError(f"receipt log contains invalid JSON at line {line_number}") from exc
            if not isinstance(receipt, dict):
                raise XRPIngestionError(f"receipt log line {line_number} must be an object")
            receipts.append(receipt)
        return receipts

    def _verify_receipt(self, receipt: Mapping[str, Any]) -> bool:
        required = {
            "source_id",
            "source_uri",
            "captured_at_utc",
            "source_data_as_of_utc",
            "source_http_date",
            "raw_content_sha256",
            "payload_size_bytes",
            "raw_payload_path",
            "raw_bytes_retained",
            "raw_retention_reason",
            "model_eligible_source",
            "raw_only_reason",
            "receipt_id",
        }
        required_v2 = required | {"source_http_headers"}
        if set(receipt) not in (required, required_v2):
            raise XRPIngestionError("raw receipt does not match the canonical receipt schema")
        for field in ("source_id", "source_uri", "captured_at_utc"):
            if not isinstance(receipt.get(field), str) or not receipt[field].strip():
                raise XRPIngestionError(f"raw receipt {field} must be a non-empty string")
        if receipt.get("source_data_as_of_utc") is not None and not isinstance(receipt.get("source_data_as_of_utc"), str):
            raise XRPIngestionError("raw receipt source_data_as_of_utc must be a string or None")
        if receipt.get("source_http_date") is not None and not isinstance(receipt.get("source_http_date"), str):
            raise XRPIngestionError("raw receipt source_http_date must be a string or None")
        source_http_headers = receipt.get("source_http_headers", {})
        if not isinstance(source_http_headers, Mapping):
            raise XRPIngestionError("raw receipt source_http_headers must be an object")
        for name, value in source_http_headers.items():
            if (
                name not in HTTP_PROVENANCE_HEADER_NAMES
                or not isinstance(value, str)
                or not value
                or len(value) > 512
                or any(ord(character) < 32 or ord(character) == 127 for character in value)
            ):
                raise XRPIngestionError("raw receipt contains invalid or unapproved HTTP provenance headers")
        if not isinstance(receipt.get("raw_retention_reason"), str) or not isinstance(receipt.get("raw_only_reason"), str):
            raise XRPIngestionError("raw receipt retention and raw-only reasons must be strings")
        if not isinstance(receipt.get("raw_bytes_retained"), bool) or not isinstance(receipt.get("model_eligible_source"), bool):
            raise XRPIngestionError("raw receipt retention and eligibility flags must be boolean")
        digest = receipt.get("raw_content_sha256")
        receipt_id = receipt.get("receipt_id")
        if not isinstance(digest, str) or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise XRPIngestionError("raw receipt content digest must be lowercase SHA-256 hex")
        if not isinstance(receipt_id, str) or len(receipt_id) != 64 or any(ch not in "0123456789abcdef" for ch in receipt_id):
            raise XRPIngestionError("raw receipt ID must be lowercase SHA-256 hex")
        size = receipt.get("payload_size_bytes")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise XRPIngestionError("raw receipt payload size must be a positive integer")
        canonical_payload = {key: value for key, value in receipt.items() if key != "receipt_id"}
        expected_id = hashlib.sha256(_canonical(canonical_payload).encode("utf-8")).hexdigest()
        if receipt_id != expected_id:
            raise XRPIngestionError("raw receipt ID does not match canonical receipt metadata")

        if receipt["raw_bytes_retained"]:
            raw_path_value = receipt.get("raw_payload_path")
            if not isinstance(raw_path_value, str) or not raw_path_value.strip() or "\\" in raw_path_value:
                raise XRPIngestionError("retained raw receipt path is invalid")
            relative = Path(raw_path_value)
            if relative.is_absolute() or ".." in relative.parts or relative.parts[-2:] != ("sha256", f"{digest}.json"):
                raise XRPIngestionError("retained raw receipt path is not bound to its SHA-256 digest")
            payload_path = self.root.parent / relative
            if payload_path.is_symlink():
                raise XRPIngestionError("retained raw receipt path cannot be a symbolic link")
            resolved_path = payload_path.resolve()
            if not resolved_path.is_relative_to(self.raw_root.resolve()):
                raise XRPIngestionError("retained raw receipt resolves outside the raw archive")
            try:
                raw_bytes = payload_path.read_bytes()
            except OSError as exc:
                raise XRPIngestionError("retained raw receipt payload is missing or unreadable") from exc
            if len(raw_bytes) != size or hashlib.sha256(raw_bytes).hexdigest() != digest:
                raise XRPIngestionError("retained raw receipt bytes do not match canonical size and SHA-256")
            if receipt["raw_retention_reason"]:
                raise XRPIngestionError("retained raw receipts cannot declare a retention exception")
            if receipt.get("source_data_as_of_utc") is None and receipt["model_eligible_source"]:
                raise XRPIngestionError("model-eligible raw receipts require a source data as-of timestamp")
            return True

        if receipt.get("raw_payload_path") is not None or not receipt["raw_retention_reason"].strip():
            raise XRPIngestionError("digest-only receipts need no payload path and a retention reason")
        return False

    def _append_chain_record(self, receipt: Mapping[str, Any]) -> dict[str, Any]:
        payload = {
            "sequence": self._chain_count + 1,
            "receipt_id": receipt["receipt_id"],
            "previous_chain_sha256": self._chain_head,
        }
        chain_hash = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
        record = {**payload, "chain_sha256": chain_hash}
        with self.chain_path.open("a", encoding="utf-8") as handle:
            handle.write(_canonical(record) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._chain_head = chain_hash
        self._chain_count += 1
        return record

    def verify(self) -> dict[str, Any]:
        """Verify receipt IDs, retained payload bytes and every per-run chain link."""
        receipts = self._read_receipts()
        chain_text = self.chain_path.read_text(encoding="utf-8") if self.chain_path.exists() else ""
        chain_lines = chain_text.splitlines() if chain_text else []
        if len(receipts) != len(chain_lines):
            raise XRPIngestionError("receipt log and receipt-chain entry counts do not match")

        previous = self._CHAIN_ZERO
        retained_count = 0
        digest_only_count = 0
        for index, (receipt, line) in enumerate(zip(receipts, chain_lines), start=1):
            retained = self._verify_receipt(receipt)
            retained_count += int(retained)
            digest_only_count += int(not retained)
            try:
                chain_record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise XRPIngestionError(f"receipt chain contains invalid JSON at entry {index}") from exc
            required_chain_fields = {"sequence", "receipt_id", "previous_chain_sha256", "chain_sha256"}
            if not isinstance(chain_record, dict) or set(chain_record) != required_chain_fields:
                raise XRPIngestionError(f"receipt chain entry {index} has an invalid schema")
            if isinstance(chain_record.get("sequence"), bool) or chain_record.get("sequence") != index:
                raise XRPIngestionError(f"receipt chain sequence is invalid at entry {index}")
            if chain_record.get("receipt_id") != receipt.get("receipt_id"):
                raise XRPIngestionError(f"receipt chain identity mismatch at entry {index}")
            if chain_record.get("previous_chain_sha256") != previous:
                raise XRPIngestionError(f"receipt chain predecessor mismatch at entry {index}")
            chain_payload = {key: value for key, value in chain_record.items() if key != "chain_sha256"}
            expected_chain_hash = hashlib.sha256(_canonical(chain_payload).encode("utf-8")).hexdigest()
            if chain_record.get("chain_sha256") != expected_chain_hash:
                raise XRPIngestionError(f"receipt chain hash mismatch at entry {index}")
            previous = expected_chain_hash

        receipt_bytes = self.receipts_path.read_bytes() if self.receipts_path.exists() else b""
        chain_bytes = self.chain_path.read_bytes() if self.chain_path.exists() else b""
        return {
            "verified": True,
            "receipt_count": len(receipts),
            "retained_raw_payload_count": retained_count,
            "digest_only_receipt_count": digest_only_count,
            "chain_head_sha256": previous,
            "receipt_log_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
            "chain_log_sha256": hashlib.sha256(chain_bytes).hexdigest(),
        }

    def write_manifest(
        self,
        path: str | Path,
        *,
        previous_manifest_path: str | Path | None = None,
        continuity_status: str | None = None,
        cross_run_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Write the per-run receipt manifest and an append-only cross-run chain index."""
        verification = self.verify()
        github_context = {
            "repository": os.getenv("GITHUB_REPOSITORY") or None,
            "run_id": os.getenv("GITHUB_RUN_ID") or None,
            "run_attempt": os.getenv("GITHUB_RUN_ATTEMPT") or None,
            "sha": os.getenv("GITHUB_SHA") or None,
            "workflow_ref": os.getenv("GITHUB_WORKFLOW_REF") or None,
            "event_name": os.getenv("GITHUB_EVENT_NAME") or None,
        }
        manifest = {
            "schema_version": "barrot.xrp.raw-receipt-chain.v1",
            "verification_status": "PASS",
            **verification,
            "legacy_chain_bootstrap": self._legacy_chain_bootstrap,
            "github_actions_context": github_context,
            "github_run_context_available": bool(github_context["run_id"] and github_context["sha"]),
            "per_source_independent_timestamp_anchor": False,
            "limitations": [
                "The hash chain is tamper-evident only relative to its final head; an immutable external anchor is still required to prove the artifact was not wholly rewritten.",
                "GitHub run identity binds the artifact to a repository commit and workflow run, but does not independently timestamp each provider observation.",
                "Per-run raw artifacts remain subject to the configured GitHub Actions retention period.",
            ],
        }
        manifest_path = Path(path)
        _write_json(manifest_path, manifest)
        cross_path = Path(cross_run_path) if cross_run_path is not None else manifest_path.with_name("cross_run_receipt_chain.json")
        self.cross_run_manifest = self._write_cross_run_manifest(
            receipt_manifest_path=manifest_path,
            output_path=cross_path,
            verification=verification,
            github_context=github_context,
            previous_manifest_path=previous_manifest_path,
            continuity_status=continuity_status,
        )
        return manifest

    def _write_cross_run_manifest(
        self,
        *,
        receipt_manifest_path: Path,
        output_path: Path,
        verification: Mapping[str, Any],
        github_context: Mapping[str, Any],
        previous_manifest_path: str | Path | None,
        continuity_status: str | None,
    ) -> dict[str, Any]:
        """Link run-level receipt manifests without re-downloading prior raw payload artifacts."""
        previous_path = Path(previous_manifest_path) if previous_manifest_path is not None else None
        status = continuity_status or ("CONTINUED" if previous_path is not None else "BOOTSTRAP")
        if status not in {"BOOTSTRAP", "CONTINUED", "MISSING_PREDECESSOR_ARTIFACT"}:
            raise XRPIngestionError("cross-run receipt continuity status is invalid")
        if previous_path is not None and status != "CONTINUED":
            raise XRPIngestionError("a restored predecessor manifest requires CONTINUED status")
        if previous_path is None and status == "CONTINUED":
            raise XRPIngestionError("CONTINUED receipt status requires a predecessor manifest")

        previous = None
        previous_manifest_sha256 = None
        previous_chain_sha256 = None
        previous_run_id = None
        sequence: int | None = 1 if status == "BOOTSTRAP" else None
        continuity_verified = status == "BOOTSTRAP"
        if previous_path is not None:
            try:
                previous_bytes = previous_path.read_bytes()
                previous_payload = json.loads(previous_bytes.decode("utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise XRPIngestionError("previous cross-run receipt manifest is missing or invalid JSON") from exc
            if not isinstance(previous_payload, dict) or previous_payload.get("schema_version") != "barrot.xrp.cross-run-receipt-chain.v1":
                raise XRPIngestionError("previous cross-run receipt manifest schema is invalid")
            stored_chain_hash = previous_payload.get("cross_run_chain_sha256")
            if not isinstance(stored_chain_hash, str) or len(stored_chain_hash) != 64:
                raise XRPIngestionError("previous cross-run receipt manifest has no valid chain hash")
            previous_chain_payload = {
                key: value for key, value in previous_payload.items() if key != "cross_run_chain_sha256"
            }
            expected_chain_hash = hashlib.sha256(_canonical(previous_chain_payload).encode("utf-8")).hexdigest()
            if stored_chain_hash != expected_chain_hash:
                raise XRPIngestionError("previous cross-run receipt manifest hash verification failed")
            previous_sequence = previous_payload.get("sequence")
            if previous_sequence is not None and (
                isinstance(previous_sequence, bool) or not isinstance(previous_sequence, int) or previous_sequence < 1
            ):
                raise XRPIngestionError("previous cross-run receipt sequence is invalid")
            previous_verified = previous_payload.get("continuity_verified")
            previous_run = previous_payload.get("current_run")
            if not isinstance(previous_verified, bool) or not isinstance(previous_run, Mapping):
                raise XRPIngestionError("previous cross-run receipt manifest is missing continuity or run identity")
            previous_run_id = previous_run.get("run_id")
            if not isinstance(previous_run_id, str) or not previous_run_id:
                raise XRPIngestionError("previous cross-run receipt manifest has no run ID")
            sequence = previous_sequence + 1 if previous_sequence is not None else None
            continuity_verified = previous_verified and sequence is not None
            status = "CONTINUED" if continuity_verified else "CONTINUED_AFTER_GAP"
            previous_manifest_sha256 = hashlib.sha256(previous_bytes).hexdigest()
            previous_chain_sha256 = stored_chain_hash
            previous = {
                "manifest_sha256": previous_manifest_sha256,
                "run_id": previous_run_id,
                "sequence": previous_sequence,
                "cross_run_chain_sha256": previous_chain_sha256,
            }

        run_id = github_context.get("run_id")
        receipt_manifest_bytes = receipt_manifest_path.read_bytes()
        payload = {
            "schema_version": "barrot.xrp.cross-run-receipt-chain.v1",
            "sequence": sequence,
            "continuity_status": status,
            "continuity_verified": continuity_verified,
            "previous": previous,
            "previous_manifest_sha256": previous_manifest_sha256,
            "previous_cross_run_chain_sha256": previous_chain_sha256,
            "current_run": {
                "repository": github_context.get("repository"),
                "run_id": run_id,
                "run_attempt": github_context.get("run_attempt"),
                "sha": github_context.get("sha"),
                "workflow_ref": github_context.get("workflow_ref"),
                "event_name": github_context.get("event_name"),
            },
            "current_receipt_chain": {
                "manifest_sha256": hashlib.sha256(receipt_manifest_bytes).hexdigest(),
                "chain_head_sha256": verification.get("chain_head_sha256"),
                "receipt_log_sha256": verification.get("receipt_log_sha256"),
                "chain_log_sha256": verification.get("chain_log_sha256"),
                "receipt_count": verification.get("receipt_count"),
            },
            "raw_artifact": {
                "run_id": run_id,
                "artifact_name": f"xrp-public-raw-{run_id}" if run_id else None,
                "retention_days": 90,
            },
            "external_anchor_status": "NOT_ANCHORED",
            "limitations": [
                "This index links per-run receipt manifests without rehydrating historical raw payloads; each raw payload remains in its run-specific artifact.",
                "GitHub Actions artifacts are retention-limited and are not independent WORM storage or a trusted timestamp authority.",
                "A structurally continuous hash chain is not a market-data quality or forecast-readiness certificate.",
            ],
        }
        payload["cross_run_chain_sha256"] = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
        _write_json(output_path, payload)
        return payload

    def store(
        self,
        *,
        source_id: str,
        source_uri: str,
        captured_at_utc: str,
        raw_bytes: bytes,
        source_data_as_of_utc: str | None,
        model_eligible: bool,
        raw_only_reason: str = "",
        source_http_date: str | None = None,
        source_http_headers: Mapping[str, Any] | None = None,
        retain_raw_bytes: bool = True,
        raw_retention_reason: str = "",
    ) -> dict[str, Any]:
        if not isinstance(raw_bytes, bytes) or not raw_bytes or len(raw_bytes) > MAX_RESPONSE_BYTES:
            raise XRPIngestionError("raw source payload must be non-empty bytes within the size limit")
        if not isinstance(retain_raw_bytes, bool):
            raise XRPIngestionError("retain_raw_bytes must be a boolean")
        if not retain_raw_bytes and (
            not isinstance(raw_retention_reason, str) or not raw_retention_reason.strip()
        ):
            raise XRPIngestionError("digest-only receipts require a raw retention reason")
        if source_http_date is not None and (
            not isinstance(source_http_date, str)
            or len(source_http_date) > 128
            or any(ord(character) < 32 for character in source_http_date)
        ):
            raise XRPIngestionError("source HTTP Date header must be a bounded printable string or None")
        normalized_http_headers: dict[str, str] = {}
        if source_http_headers is not None:
            if not isinstance(source_http_headers, Mapping):
                raise XRPIngestionError("source_http_headers must be a mapping or None")
            for raw_name, raw_value in source_http_headers.items():
                if not isinstance(raw_name, str):
                    raise XRPIngestionError("source HTTP provenance header names must be strings")
                name = raw_name.strip().lower()
                if name not in HTTP_PROVENANCE_HEADER_NAMES:
                    raise XRPIngestionError("source HTTP provenance header is not allowlisted")
                if not isinstance(raw_value, str):
                    raise XRPIngestionError("source HTTP provenance header values must be strings")
                value = raw_value.strip()
                if not value:
                    continue
                if len(value) > 512 or any(ord(character) < 32 or ord(character) == 127 for character in value):
                    raise XRPIngestionError("source HTTP provenance header value is not bounded printable text")
                normalized_http_headers[name] = value
        normalized_http_headers = dict(sorted(normalized_http_headers.items()))
        digest = hashlib.sha256(raw_bytes).hexdigest()
        raw_payload_path = None
        if retain_raw_bytes:
            path = self.raw_root / f"{digest}.json"
            if path.exists():
                existing = path.read_bytes()
                if hashlib.sha256(existing).hexdigest() != digest or existing != raw_bytes:
                    raise XRPIngestionError("content-addressed raw receipt collision or tampering detected")
            else:
                try:
                    with path.open("xb") as handle:
                        handle.write(raw_bytes)
                        handle.flush()
                        os.fsync(handle.fileno())
                except FileExistsError:
                    existing = path.read_bytes()
                    if hashlib.sha256(existing).hexdigest() != digest or existing != raw_bytes:
                        raise XRPIngestionError("content-addressed raw receipt collision or tampering detected")
            raw_payload_path = str(path.relative_to(self.root.parent))

        receipt = {
            "source_id": source_id,
            "source_uri": source_uri,
            "captured_at_utc": captured_at_utc,
            "source_data_as_of_utc": source_data_as_of_utc,
            "source_http_date": source_http_date,
            "source_http_headers": normalized_http_headers,
            "raw_content_sha256": digest,
            "payload_size_bytes": len(raw_bytes),
            "raw_payload_path": raw_payload_path,
            "raw_bytes_retained": retain_raw_bytes,
            "raw_retention_reason": raw_retention_reason,
            "model_eligible_source": bool(model_eligible),
            "raw_only_reason": raw_only_reason,
        }
        receipt["receipt_id"] = hashlib.sha256(_canonical(receipt).encode("utf-8")).hexdigest()
        self._verify_receipt(receipt)
        with self.receipts_path.open("a", encoding="utf-8") as handle:
            handle.write(_canonical(receipt) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._append_chain_record(receipt)
        self.receipts.append(receipt)
        return receipt
