"""Append-only, hash-chained evidence ledger and gate evaluation.

The ledger is a JSONL file: one canonical-JSON record per line.  Every record
is chained to its predecessor with SHA-256, starting from a genesis hash of 64
zeros.  A hash chain detects edits to already-written records, but it is **not**
a signature: an attacker who can rewrite the whole file can also recompute the
whole chain.  Tamper evidence therefore depends on :func:`atomic_checkpoint`
(and :func:`verify_against_checkpoint`): checkpoints must be stored **outside**
the ledger's trust boundary, otherwise an attacker who rewrites the ledger can
rewrite its checkpoint too.

Reserved record fields are owned by the ledger and can never be supplied by a
caller payload.  Outcomes are only created through
:meth:`EvidenceLedger.record_outcome`, and their verdicts are always computed by
:func:`evaluate_gates`.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Any, Mapping

GENESIS_HASH = "0" * 64
SCHEMA_VERSION = 1

RESERVED_FIELDS = frozenset(
    {
        "schema_version",
        "seq",
        "timestamp_ns",
        "run_id",
        "kind",
        "prev_hash",
        "record_hash",
    }
)

KINDS = frozenset({"PROPOSAL", "OUTCOME"})
VALID_VERDICTS = frozenset({"PASS", "FAIL"})
DIRECTIONS = frozenset({"positive", "negative", "either"})


class LedgerError(Exception):
    """Base class for all evidence-ledger failures."""


class IntegrityError(LedgerError):
    """The on-disk ledger failed a structural or cryptographic check."""


class ValidationError(LedgerError):
    """A caller supplied invalid input or attempted a reserved operation."""


# ---------------------------------------------------------------------------
# Canonical encoding and hashing
# ---------------------------------------------------------------------------


def canonical_bytes(obj: Any) -> bytes:
    """Return the canonical JSON encoding of ``obj`` as UTF-8 bytes.

    Canonical form is sorted keys, no insignificant whitespace, UTF-8, and
    ``allow_nan=False`` so that NaN/Infinity can never be written.
    """
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_record_hash(record: Mapping[str, Any]) -> str:
    """Return the SHA-256 of the canonical record with ``record_hash`` removed."""
    body = {k: v for k, v in record.items() if k != "record_hash"}
    return hashlib.sha256(canonical_bytes(body)).hexdigest()


# ---------------------------------------------------------------------------
# Gate evaluation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GateInputs:
    """Inputs to :func:`evaluate_gates`.

    ``minimum_effect`` is the smallest effect size that counts as meaningful and
    must be non-negative.  ``direction`` selects which side of zero is claimed:
    ``"positive"``, ``"negative"``, or ``"either"``.
    """

    effect: float
    ci_low: float
    ci_high: float
    minimum_effect: float = 0.0
    direction: str = "positive"

    def as_dict(self) -> dict[str, Any]:
        return {
            "effect": self.effect,
            "ci_low": self.ci_low,
            "ci_high": self.ci_high,
            "minimum_effect": self.minimum_effect,
            "direction": self.direction,
        }


def _finite_number(name: str, value: Any) -> float:
    if isinstance(value, bool):
        raise ValidationError(f"{name} must be a number, not a bool")
    if not isinstance(value, (int, float)):
        raise ValidationError(f"{name} must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise ValidationError(f"{name} must be finite, got {value!r}")
    return number


def evaluate_gates(inputs: GateInputs) -> str:
    """Return ``"PASS"`` or ``"FAIL"`` for the supplied gate inputs.

    Rules (all boundaries inclusive):

    * ``positive``: pass when ``effect >= minimum_effect`` and
      ``ci_low >= minimum_effect``.
    * ``negative``: pass when ``effect <= -minimum_effect`` and
      ``ci_high <= -minimum_effect``.
    * ``either``: pass when the whole interval lies beyond the minimum effect on
      one side; an interval that straddles zero always fails.
    """
    if not isinstance(inputs, GateInputs):
        raise ValidationError("inputs must be a GateInputs instance")
    effect = _finite_number("effect", inputs.effect)
    ci_low = _finite_number("ci_low", inputs.ci_low)
    ci_high = _finite_number("ci_high", inputs.ci_high)
    minimum_effect = _finite_number("minimum_effect", inputs.minimum_effect)
    if minimum_effect < 0:
        raise ValidationError("minimum_effect must be >= 0")
    if ci_low > ci_high:
        raise ValidationError("ci_low must be <= ci_high")
    direction = inputs.direction
    if direction not in DIRECTIONS:
        raise ValidationError(f"direction must be one of {sorted(DIRECTIONS)}")

    if direction == "positive":
        ok = effect >= minimum_effect and ci_low >= minimum_effect
    elif direction == "negative":
        ok = effect <= -minimum_effect and ci_high <= -minimum_effect
    else:  # either
        ok = ci_low >= minimum_effect or ci_high <= -minimum_effect
    return "PASS" if ok else "FAIL"


# ---------------------------------------------------------------------------
# Low-level file helpers
# ---------------------------------------------------------------------------


def _read_all(fd: int) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            break
        chunks.append(chunk)
    return b"".join(chunks)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:  # pragma: no cover - defensive
            raise IntegrityError("short write to ledger")
        view = view[written:]


def _split_complete_lines(data: bytes) -> list[bytes]:
    """Split JSONL bytes into complete lines, rejecting a torn tail."""
    if not data:
        return []
    if not data.endswith(b"\n"):
        raise IntegrityError(
            "ledger is missing its trailing newline (torn tail); "
            "use repair_torn_tail(..., allow_truncate=True)"
        )
    return data.split(b"\n")[:-1]


def _parse_lines(data: bytes) -> list[dict[str, Any]]:
    """Parse complete JSONL records without verifying the chain."""
    records: list[dict[str, Any]] = []
    for index, line in enumerate(_split_complete_lines(data)):
        if not line:
            raise IntegrityError(f"empty line at record {index + 1}")
        try:
            obj = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IntegrityError(f"invalid JSON at record {index + 1}: {exc}") from exc
        if not isinstance(obj, dict):
            raise IntegrityError(f"record {index + 1} is not a JSON object")
        records.append(obj)
    return records


def _scan_bytes(
    data: bytes,
) -> tuple[dict[str, Any], dict[int, dict[str, Any]], dict[int, int], list[dict[str, Any]]]:
    """Strictly validate raw ledger bytes.

    Rejects bad JSON, non-canonical bytes, wrong seq, a broken chain, missing
    trailing newline, orphan/duplicate OUTCOME records, and invalid verdicts.
    """
    lines = _split_complete_lines(data)
    records: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        if not line:
            raise IntegrityError(f"empty line at record {index + 1}")
        try:
            obj = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IntegrityError(f"invalid JSON at record {index + 1}: {exc}") from exc
        if not isinstance(obj, dict):
            raise IntegrityError(f"record {index + 1} is not a JSON object")
        if canonical_bytes(obj) != line:
            raise IntegrityError(f"record {index + 1} is not canonically encoded")
        records.append(obj)
    summary, proposals, outcomes = _scan_records(records)
    return summary, proposals, outcomes, records


def _scan_records(
    records: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[int, dict[str, Any]], dict[int, int]]:
    """Strictly validate parsed ``records`` and return summary, proposals, outcomes.

    ``proposals`` maps seq -> proposal record.  ``outcomes`` maps proposal seq ->
    the seq of the OUTCOME that resolved it.
    """
    previous = GENESIS_HASH
    proposals: dict[int, dict[str, Any]] = {}
    outcomes: dict[int, int] = {}

    for index, obj in enumerate(records):
        line = index + 1
        for field in RESERVED_FIELDS:
            if field not in obj:
                raise IntegrityError(f"record {line} is missing reserved field {field!r}")
        if obj["seq"] != index:
            raise IntegrityError(f"record {line} has seq {obj['seq']!r}, expected {index}")
        if obj["prev_hash"] != previous:
            raise IntegrityError(f"record {line} breaks the hash chain")
        if obj["schema_version"] != SCHEMA_VERSION:
            raise IntegrityError(f"record {line} has unsupported schema_version")
        if obj["kind"] not in KINDS:
            raise IntegrityError(f"record {line} has invalid kind {obj['kind']!r}")
        if not isinstance(obj["run_id"], str):
            raise IntegrityError(f"record {line} has non-string run_id")
        if isinstance(obj["timestamp_ns"], bool) or not isinstance(obj["timestamp_ns"], int):
            raise IntegrityError(f"record {line} has invalid timestamp_ns")
        expected_hash = compute_record_hash(obj)
        if obj["record_hash"] != expected_hash:
            raise IntegrityError(f"record {line} has a mismatched record_hash")

        if obj["kind"] == "OUTCOME":
            proposal_seq = obj.get("proposal_seq")
            if (
                isinstance(proposal_seq, bool)
                or not isinstance(proposal_seq, int)
                or proposal_seq < 0
                or proposal_seq >= index
            ):
                raise IntegrityError(f"record {line} is an orphan OUTCOME")
            proposal = proposals.get(proposal_seq)
            if proposal is None:
                raise IntegrityError(f"record {line} references a missing proposal")
            if obj.get("proposal_hash") != proposal["record_hash"]:
                raise IntegrityError(f"record {line} references the wrong proposal hash")
            if proposal_seq in outcomes:
                raise IntegrityError(
                    f"record {line} duplicates OUTCOME for proposal {proposal_seq}"
                )
            if obj.get("verdict") not in VALID_VERDICTS:
                raise IntegrityError(f"record {line} has an invalid verdict")
            outcomes[proposal_seq] = index
        else:
            proposals[index] = obj

        previous = obj["record_hash"]

    summary = {"ok": True, "count": len(records), "head": previous}
    return summary, proposals, outcomes


def _verify_bytes(data: bytes) -> dict[str, Any]:
    summary, _, _, _ = _scan_bytes(data)
    return summary


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------


class EvidenceLedger:
    """An append-only, hash-chained evidence ledger stored as JSONL.

    The SHA-256 hash chain detects edits to already-written records but is not a
    signature; anyone able to rewrite the file can recompute the chain.  Use
    :func:`atomic_checkpoint` and store the checkpoint outside the ledger's
    trust boundary to anchor the head.  :meth:`verify` always re-checks the full
    chain, even though :meth:`propose` uses a stat-validated head cache.

    Parameters
    ----------
    path:
        Location of the JSONL ledger file.  It is created on first append.
    run_id:
        A non-empty string identifying the run that owns this ledger.  It is a
        reserved field and cannot be supplied per-record.
    schema_version:
        Integer schema version written into every record.
    """

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        run_id: str = "default",
        schema_version: int = SCHEMA_VERSION,
    ) -> None:
        if not isinstance(run_id, str) or not run_id:
            raise ValidationError("run_id must be a non-empty string")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int):
            raise ValidationError("schema_version must be an integer")
        self.path = os.fspath(path)
        self.run_id = run_id
        self.schema_version = schema_version
        self._lock = threading.Lock()
        self._cache: dict[str, Any] | None = None

    # -- internal ---------------------------------------------------------

    def _open_locked(self, flags: int) -> int:
        fd = os.open(self.path, flags | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _cache_matches(self, st: os.stat_result) -> bool:
        cache = self._cache
        return (
            cache is not None
            and cache["size"] == st.st_size
            and cache["mtime_ns"] == st.st_mtime_ns
            and cache["ctime_ns"] == st.st_ctime_ns
            and cache["ino"] == st.st_ino
        )

    def _build_cache(
        self,
        st: os.stat_result,
        summary: dict[str, Any],
        proposals: dict[int, dict[str, Any]],
        outcomes: dict[int, int],
        count: int,
    ) -> None:
        self._cache = {
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "ctime_ns": st.st_ctime_ns,
            "ino": st.st_ino,
            "count": count,
            "prev_hash": summary["head"],
            "proposals": proposals,
            "outcomes": outcomes,
        }

    def _append(self, kind: str, builder: Any) -> dict[str, Any]:
        with self._lock:
            fd = self._open_locked(os.O_RDWR)
            try:
                st = os.fstat(fd)
                # Fast path: reuse the cached head when the file is unchanged
                # since we last verified it.  Any external append changes size
                # (and typically mtime/ctime), forcing a rebuild.
                if not self._cache_matches(st):
                    data = _read_all(fd)
                    summary, proposals, outcomes, records = _scan_bytes(data)
                    self._build_cache(st, summary, proposals, outcomes, len(records))
                cache = self._cache
                assert cache is not None
                seq = cache["count"]
                prev_hash = cache["prev_hash"]
                payload = builder(
                    {
                        "proposals": cache["proposals"],
                        "outcomes": cache["outcomes"],
                        "seq": seq,
                        "prev_hash": prev_hash,
                    }
                )
                record = {
                    "schema_version": self.schema_version,
                    "seq": seq,
                    "timestamp_ns": time.time_ns(),
                    "run_id": self.run_id,
                    "kind": kind,
                    "prev_hash": prev_hash,
                }
                record.update(payload)
                record["record_hash"] = compute_record_hash(record)
                line = canonical_bytes(record) + b"\n"
                os.lseek(fd, 0, os.SEEK_END)
                _write_all(fd, line)
                os.fsync(fd)
                # Refresh stat identity and in-memory index after the write.
                new_st = os.fstat(fd)
                cache["size"] = new_st.st_size
                cache["mtime_ns"] = new_st.st_mtime_ns
                cache["ctime_ns"] = new_st.st_ctime_ns
                cache["ino"] = new_st.st_ino
                cache["count"] = seq + 1
                cache["prev_hash"] = record["record_hash"]
                if kind == "PROPOSAL":
                    cache["proposals"][seq] = record
                else:
                    cache["outcomes"][payload["proposal_seq"]] = seq
                return record
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)

    # -- public API -------------------------------------------------------

    def propose(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Append a PROPOSAL record built from ``payload``.

        Reserved fields are rejected.  The payload must be JSON-serialisable with
        finite numbers only.
        """
        payload = dict(payload or {})
        for key in payload:
            if not isinstance(key, str):
                raise ValidationError("payload keys must be strings")
        reserved = RESERVED_FIELDS.intersection(payload)
        if reserved:
            raise ValidationError(f"payload may not set reserved fields: {sorted(reserved)}")
        try:
            canonical_bytes(payload)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"payload is not canonically encodable: {exc}") from exc

        def builder(_state: dict[str, Any]) -> dict[str, Any]:
            return dict(payload)

        return self._append("PROPOSAL", builder)

    def record_outcome(self, proposal_seq: int, inputs: GateInputs) -> dict[str, Any]:
        """Append an OUTCOME for ``proposal_seq`` with a computed verdict.

        The verdict is always produced by :func:`evaluate_gates`; callers cannot
        supply it.  Each proposal may be resolved at most once.
        """
        if isinstance(proposal_seq, bool) or not isinstance(proposal_seq, int):
            raise ValidationError("proposal_seq must be an integer")
        if proposal_seq < 0:
            raise ValidationError("proposal_seq must be >= 0")
        if not isinstance(inputs, GateInputs):
            raise ValidationError("inputs must be a GateInputs instance")
        verdict = evaluate_gates(inputs)

        def builder(state: dict[str, Any]) -> dict[str, Any]:
            proposal = state["proposals"].get(proposal_seq)
            if proposal is None:
                raise ValidationError(f"no PROPOSAL with seq {proposal_seq}")
            if proposal_seq in state["outcomes"]:
                raise ValidationError(f"proposal {proposal_seq} already has an OUTCOME")
            return {
                "proposal_seq": proposal_seq,
                "proposal_hash": proposal["record_hash"],
                "verdict": verdict,
                "gate_inputs": inputs.as_dict(),
            }

        return self._append("OUTCOME", builder)

    def verify(self) -> dict[str, Any]:
        """Perform a full-chain verification and return a summary.

        This always re-reads the whole file; it never trusts the append cache.
        The chain detects edits but is not a signature, so pair it with an
        externally stored checkpoint.

        Returns ``{"ok": True, "count": n, "head": hash}``.  Raises
        :class:`IntegrityError` on any structural or cryptographic failure.
        """
        with self._lock:
            fd = self._open_locked(os.O_RDONLY)
            try:
                st = os.fstat(fd)
                data = _read_all(fd)
                summary, proposals, outcomes, records = _scan_bytes(data)
                self._build_cache(st, summary, proposals, outcomes, len(records))
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)
        return summary

    def records(self) -> list[dict[str, Any]]:
        """Return all parsed records (does not re-verify the chain)."""
        with self._lock:
            fd = self._open_locked(os.O_RDONLY)
            try:
                data = _read_all(fd)
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)
        return _parse_lines(data)

    def repair_tail(self, *, allow_truncate: bool = False) -> dict[str, Any]:
        """Repair a torn final record.  Requires ``allow_truncate=True``."""
        try:
            return repair_torn_tail(self.path, allow_truncate=allow_truncate)
        finally:
            self._cache = None


# ---------------------------------------------------------------------------
# Checkpoints
# ---------------------------------------------------------------------------


def atomic_checkpoint(ledger: EvidenceLedger, path: str | os.PathLike[str]) -> dict[str, Any]:
    """Atomically write a checkpoint of ``ledger``'s verified head to ``path``.

    Store the checkpoint **outside** the ledger's trust boundary.  The hash
    chain detects edits, but it is not a signature; a checkpoint kept beside the
    ledger can be rewritten by the same attacker.
    """
    summary = ledger.verify()
    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "count": summary["count"],
        "head_hash": summary["head"],
        "timestamp_ns": time.time_ns(),
    }
    data = canonical_bytes(checkpoint) + b"\n"
    directory = os.path.dirname(os.path.abspath(os.fspath(path))) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".evidencelocker-ckpt-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return checkpoint


def verify_against_checkpoint(
    ledger: EvidenceLedger, path: str | os.PathLike[str]
) -> dict[str, Any]:
    """Verify ``ledger`` fully and confirm it matches the stored checkpoint.

    The checkpoint must have been stored **outside** the ledger's trust
    boundary.  The hash chain detects edits but is not a signature, so a
    checkpoint kept beside the ledger can be forged together with it.
    """
    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        checkpoint = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IntegrityError(f"checkpoint is not valid JSON: {exc}") from exc
    if not isinstance(checkpoint, dict):
        raise IntegrityError("checkpoint is not a JSON object")
    summary = ledger.verify()
    if checkpoint.get("count") != summary["count"]:
        raise IntegrityError(
            f"checkpoint count {checkpoint.get('count')!r} != ledger count {summary['count']}"
        )
    if checkpoint.get("head_hash") != summary["head"]:
        raise IntegrityError("checkpoint head hash does not match ledger head")
    return {"ok": True, "count": summary["count"], "head": summary["head"]}


# ---------------------------------------------------------------------------
# Torn-tail repair
# ---------------------------------------------------------------------------


def repair_torn_tail(
    path: str | os.PathLike[str], *, allow_truncate: bool = False
) -> dict[str, Any]:
    """Repair a ledger whose final record was torn by an interrupted write.

    This is opt-in: ``allow_truncate=True`` must be passed explicitly.  If the
    partial tail is actually a complete record missing only its newline, the
    newline is restored; otherwise the incomplete tail is truncated, but only
    after the intact prefix passes full-chain verification.
    """
    if not allow_truncate:
        raise ValidationError(
            "repair_torn_tail is opt-in; pass allow_truncate=True to confirm"
        )
    fd = os.open(os.fspath(path), os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        data = _read_all(fd)
        if not data or data.endswith(b"\n"):
            return {"repaired": False, "action": "none", "bytes_removed": 0}

        split = data.rfind(b"\n")
        complete = data[: split + 1] if split >= 0 else b""
        partial = data[split + 1 :]

        # Never hide corruption: the intact prefix must verify on its own.
        if complete:
            _verify_bytes(complete)

        # If the tail is a fully-formed next record, just restore the newline.
        candidate = complete + partial + b"\n"
        try:
            _verify_bytes(candidate)
        except IntegrityError:
            os.ftruncate(fd, len(complete))
            os.fsync(fd)
            return {
                "repaired": True,
                "action": "truncated",
                "bytes_removed": len(partial),
            }
        os.lseek(fd, 0, os.SEEK_END)
        _write_all(fd, b"\n")
        os.fsync(fd)
        return {"repaired": True, "action": "completed", "bytes_removed": 0}
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


# ---------------------------------------------------------------------------
# Command-line interface
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m barrot_agent.evidencelocker",
        description="Verify an evidence ledger or manage its checkpoints.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    verify_parser = subparsers.add_parser("verify", help="verify the full hash chain")
    verify_parser.add_argument("ledger", help="path to the JSONL ledger")

    checkpoint_parser = subparsers.add_parser(
        "checkpoint", help="verify the ledger and write a checkpoint"
    )
    checkpoint_parser.add_argument("ledger", help="path to the JSONL ledger")
    checkpoint_parser.add_argument("checkpoint", help="path for the checkpoint file")

    check_parser = subparsers.add_parser(
        "check", help="verify the ledger against an existing checkpoint"
    )
    check_parser.add_argument("ledger", help="path to the JSONL ledger")
    check_parser.add_argument("checkpoint", help="path to the checkpoint file")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the ``verify`` / ``checkpoint`` / ``check`` command line interface.

    Returns ``0`` on success and a non-zero status on any :class:`IntegrityError`
    (or other ledger/validation failure).
    """
    args = _build_parser().parse_args(argv)
    try:
        if not os.path.exists(args.ledger):
            print(f"FAIL: ledger not found: {args.ledger}", file=sys.stderr)
            return 2
        ledger = EvidenceLedger(args.ledger)
        if args.command == "verify":
            summary = ledger.verify()
            print(f"OK count={summary['count']} head={summary['head']}")
        elif args.command == "checkpoint":
            checkpoint = atomic_checkpoint(ledger, args.checkpoint)
            print(
                "OK checkpoint "
                f"count={checkpoint['count']} head={checkpoint['head_hash']}"
            )
        else:  # check
            result = verify_against_checkpoint(ledger, args.checkpoint)
            print(f"OK checkpoint matches count={result['count']} head={result['head']}")
    except IntegrityError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    except (LedgerError, OSError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    sys.exit(main())


__all__ = [
    "EvidenceLedger",
    "GateInputs",
    "evaluate_gates",
    "atomic_checkpoint",
    "verify_against_checkpoint",
    "repair_torn_tail",
    "main",
    "canonical_bytes",
    "compute_record_hash",
    "LedgerError",
    "IntegrityError",
    "ValidationError",
    "GENESIS_HASH",
    "RESERVED_FIELDS",
]
