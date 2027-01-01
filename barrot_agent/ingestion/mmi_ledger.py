from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any

try:  # POSIX: Linux, Android/Termux, macOS
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - platform dependent
    _fcntl = None

try:  # Windows
    import msvcrt as _msvcrt
except ImportError:  # pragma: no cover - platform dependent
    _msvcrt = None


GENESIS_HASH = "0" * 64
CHECKPOINT_SECRET_ENV = "BARROT_LEDGER_CHECKPOINT_SECRET"
CHECKPOINT_SCHEMA = "barrot.mmi.ledger-checkpoint.v1"
CHECKPOINT_SIGNATURE_FIELD = "hmac"
DEFAULT_LOCK_TIMEOUT_SECONDS = 30.0


class MMILedgerError(RuntimeError):
    """Base class for MMI ledger failures."""


class LedgerLockError(MMILedgerError):
    """Raised when a safe cross-platform process lock cannot be obtained."""


class LedgerFormatError(MMILedgerError):
    """Raised when the ledger file is malformed or truncated."""


class CheckpointError(MMILedgerError):
    """Base class for checkpoint authentication and integrity failures."""


class MissingCheckpointSecretError(CheckpointError):
    """Raised when checkpoint authentication is required without a secret."""


class CheckpointAuthenticationError(CheckpointError):
    """Raised when a checkpoint is malformed or its HMAC does not verify."""


# Per-process thread serialization for a given lock file. The OS-level lock
# provides cross-process exclusion; this provides deterministic exclusion
# between threads sharing a process (notably on Windows where byte-range locks
# are per-handle).
_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()

# In-process high-water marks for checkpoint rollback/replay detection. This is
# deliberately process-scoped: durable rollback protection against a fully
# coordinated rewrite of ledger + checkpoint requires an anchor outside the
# ledger's trust boundary. Within a process, a replayed older checkpoint is
# rejected outright.
_HIGH_WATER: dict[str, tuple[int, int, str]] = {}
_HIGH_WATER_GUARD = threading.Lock()


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _record_hash(record: dict[str, Any]) -> str:
    """Hash a record using the historical MMILedger canonicalization.

    The canonical form intentionally matches the pre-v4.1 implementation
    exactly: default ``ensure_ascii`` and compact separators over the record
    body without ``record_hash``.
    """
    body = dict(record)
    body.pop("record_hash", None)
    return sha256(
        json.dumps(
            body,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _fsync_directory(directory: Path) -> None:
    """Best-effort durability for directory entry changes (POSIX)."""
    if os.name == "nt":  # pragma: no cover - Windows has no directory fsync
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` via temp file, fsync, and atomic replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    _fsync_directory(path.parent)


def _thread_lock_for(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


class _LedgerLock:
    """Cross-platform exclusive process lock with thread serialization."""

    def __init__(
        self,
        path: Path,
        *,
        timeout: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    ) -> None:
        self.path = path
        self.timeout = timeout
        self._fd: int | None = None
        self._thread_lock: threading.Lock | None = None

    def __enter__(self) -> "_LedgerLock":
        if _fcntl is None and _msvcrt is None:
            raise LedgerLockError(
                "no supported cross-platform ledger locking mechanism is available"
            )

        self.path.parent.mkdir(parents=True, exist_ok=True)
        thread_lock = _thread_lock_for(self.path)
        thread_lock.acquire()
        try:
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
            try:
                if _fcntl is not None:
                    _fcntl.flock(fd, _fcntl.LOCK_EX)
                elif _msvcrt is not None:  # pragma: no cover - Windows path
                    if os.fstat(fd).st_size == 0:
                        os.write(fd, b"\0")
                    deadline = time.monotonic() + self.timeout
                    while True:
                        try:
                            os.lseek(fd, 0, os.SEEK_SET)
                            _msvcrt.locking(fd, _msvcrt.LK_NBLCK, 1)
                            break
                        except OSError:
                            if time.monotonic() >= deadline:
                                raise LedgerLockError(
                                    "timed out acquiring ledger lock"
                                )
                            time.sleep(0.01)
                else:  # pragma: no cover - guarded above
                    raise LedgerLockError(
                        "no supported cross-platform ledger locking mechanism is available"
                    )
            except BaseException:
                os.close(fd)
                raise
            self._fd = fd
            self._thread_lock = thread_lock
            return self
        except BaseException:
            thread_lock.release()
            raise

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if self._fd is not None:
                fd = self._fd
                self._fd = None
                try:
                    if _fcntl is not None:
                        _fcntl.flock(fd, _fcntl.LOCK_UN)
                    elif _msvcrt is not None:  # pragma: no cover - Windows path
                        os.lseek(fd, 0, os.SEEK_SET)
                        _msvcrt.locking(fd, _msvcrt.LK_UNLCK, 1)
                finally:
                    os.close(fd)
        finally:
            if self._thread_lock is not None:
                self._thread_lock.release()
                self._thread_lock = None


class MMILedger:
    """
    Append-only, hash-linked execution ledger with authenticated checkpoints.

    A broken chain is never silently repaired. Verification fails closed.

    The hash chain uses the historical record format and canonicalization so
    existing ledgers remain verifiable. Authenticated checkpoints anchor the
    verified head with HMAC-SHA256 (``BARROT_LEDGER_CHECKPOINT_SECRET``) and
    enable incremental verification, rollback/truncation detection, and
    full-chain audit. The legacy ``MMIExecutionLedger`` is a separate class and
    is intentionally not merged here.
    """

    def __init__(
        self,
        path: str | Path = ".barrot/mmi/execution_ledger.jsonl",
        *,
        checkpoint_path: str | Path | None = None,
        lock_path: str | Path | None = None,
    ):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_path = (
            Path(checkpoint_path)
            if checkpoint_path is not None
            else Path(f"{self.path}.checkpoint.json")
        )
        self.lock_path = (
            Path(lock_path)
            if lock_path is not None
            else Path(f"{self.path}.lock")
        )

    # -- locking / state helpers -----------------------------------------

    def _lock(self) -> _LedgerLock:
        return _LedgerLock(self.lock_path)

    def _high_water_key(self) -> str:
        return os.path.abspath(str(self.checkpoint_path))

    def _maybe_reset_high_water(self) -> None:
        if not self.path.exists() and not self.checkpoint_path.exists():
            with _HIGH_WATER_GUARD:
                _HIGH_WATER.pop(self._high_water_key(), None)

    def _rollback_detected(self, seq: int, count: int, head: str) -> bool:
        with _HIGH_WATER_GUARD:
            observed = _HIGH_WATER.get(self._high_water_key())
        if observed is None:
            return False
        observed_seq, observed_count, observed_head = observed
        if seq < observed_seq:
            return True
        if count < observed_count:
            return True
        if count == observed_count and head != observed_head:
            return True
        return False

    def _update_high_water(self, seq: int, count: int, head: str) -> None:
        key = self._high_water_key()
        with _HIGH_WATER_GUARD:
            observed = _HIGH_WATER.get(key)
            if observed is None or (seq, count) >= (observed[0], observed[1]):
                _HIGH_WATER[key] = (seq, count, head)

    def _reset_high_water(self) -> None:
        with _HIGH_WATER_GUARD:
            _HIGH_WATER.pop(self._high_water_key(), None)

    # -- input / persistence helpers -------------------------------------

    def _optional_secret(self) -> bytes | None:
        value = os.environ.get(CHECKPOINT_SECRET_ENV)
        if value is None or not value.strip():
            return None
        return value.encode("utf-8")

    def _read_bytes(self) -> bytes:
        if not self.path.exists():
            return b""
        try:
            return self.path.read_bytes()
        except OSError as exc:
            raise LedgerFormatError(f"ledger cannot be read: {exc}") from exc

    def _decode_line(self, raw: bytes, line_number: int) -> dict[str, Any]:
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise LedgerFormatError(
                f"ledger line {line_number} is not valid UTF-8"
            ) from exc
        try:
            record = json.loads(decoded)
        except json.JSONDecodeError as exc:
            raise LedgerFormatError(
                f"ledger line {line_number} is not valid JSON"
            ) from exc
        if not isinstance(record, dict):
            raise LedgerFormatError(
                f"ledger line {line_number} is not a JSON object"
            )
        return record

    def _parse_records(self, data: bytes) -> list[dict[str, Any]]:
        if not data:
            return []
        if not data.endswith(b"\n"):
            raise LedgerFormatError(
                "ledger file is truncated: missing trailing newline"
            )
        records: list[dict[str, Any]] = []
        for line_number, raw in enumerate(data[:-1].split(b"\n"), start=1):
            if not raw.strip():
                continue
            records.append(self._decode_line(raw, line_number))
        return records

    def _records(self) -> list[dict[str, Any]]:
        return self._parse_records(self._read_bytes())

    def _verify_full_chain(
        self, records: list[dict[str, Any]]
    ) -> tuple[bool, str, int, str | None]:
        previous = GENESIS_HASH
        for index, record in enumerate(records):
            stored_hash = record.get("record_hash")
            if not isinstance(stored_hash, str) or not stored_hash:
                return False, previous, index, f"record {index} missing record_hash"
            if record.get("previous_hash") != previous:
                return (
                    False,
                    previous,
                    index,
                    f"record {index} previous_hash mismatch",
                )
            expected = _record_hash(record)
            if stored_hash != expected:
                return False, previous, index, f"record {index} hash mismatch"
            previous = stored_hash
        return True, previous, len(records), None

    # -- checkpoint helpers ----------------------------------------------

    def _checkpoint_body_fields(self, checkpoint: dict[str, Any]) -> dict[str, Any]:
        return {
            key: value
            for key, value in checkpoint.items()
            if key != CHECKPOINT_SIGNATURE_FIELD
        }

    def _load_checkpoint(self, secret: bytes) -> dict[str, Any]:
        try:
            raw = self.checkpoint_path.read_bytes()
        except OSError as exc:
            raise CheckpointAuthenticationError(
                f"checkpoint cannot be read: {exc}"
            ) from exc
        try:
            checkpoint = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CheckpointAuthenticationError(
                "checkpoint is not valid JSON"
            ) from exc
        if not isinstance(checkpoint, dict):
            raise CheckpointAuthenticationError(
                "checkpoint is not a JSON object"
            )
        signature = checkpoint.get(CHECKPOINT_SIGNATURE_FIELD)
        if not isinstance(signature, str) or not signature:
            raise CheckpointAuthenticationError(
                "checkpoint signature is missing"
            )
        body = self._checkpoint_body_fields(checkpoint)
        expected = hmac.new(
            secret, _canonical_bytes(body), sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise CheckpointAuthenticationError(
                "checkpoint HMAC signature is invalid"
            )
        self._validate_checkpoint_fields(body)
        return checkpoint

    def _validate_checkpoint_fields(self, body: dict[str, Any]) -> None:
        if body.get("schema") != CHECKPOINT_SCHEMA:
            raise CheckpointAuthenticationError("checkpoint schema is invalid")
        if body.get("count") is None or isinstance(body.get("count"), bool):
            raise CheckpointAuthenticationError("checkpoint count is invalid")
        if not isinstance(body.get("count"), int) or body["count"] < 0:
            raise CheckpointAuthenticationError("checkpoint count is invalid")
        if not isinstance(body.get("byte_offset"), int) or isinstance(
            body.get("byte_offset"), bool
        ) or body["byte_offset"] < 0:
            raise CheckpointAuthenticationError("checkpoint byte_offset is invalid")
        if not isinstance(body.get("checkpoint_seq"), int) or isinstance(
            body.get("checkpoint_seq"), bool
        ) or body["checkpoint_seq"] < 1:
            raise CheckpointAuthenticationError("checkpoint sequence is invalid")
        head = body.get("head_hash")
        if not isinstance(head, str) or len(head) != 64:
            raise CheckpointAuthenticationError("checkpoint head_hash is invalid")
        prefix_digest = body.get("prefix_sha256")
        if not isinstance(prefix_digest, str) or len(prefix_digest) != 64:
            raise CheckpointAuthenticationError("checkpoint prefix_sha256 is invalid")
        try:
            bytes.fromhex(head)
            bytes.fromhex(prefix_digest)
        except ValueError as exc:
            raise CheckpointAuthenticationError(
                "checkpoint hex fields are invalid"
            ) from exc

    def _validate_anchored_prefix(
        self, prefix: bytes, checkpoint: dict[str, Any]
    ) -> str | None:
        if sha256(prefix).hexdigest() != checkpoint["prefix_sha256"]:
            return "checkpoint prefix digest does not match ledger prefix"
        offset = checkpoint["byte_offset"]
        count = checkpoint["count"]
        head = checkpoint["head_hash"]
        if offset == 0:
            if count != 0 or head != GENESIS_HASH:
                return "checkpoint anchors a non-genesis state for an empty prefix"
            return None
        if not prefix.endswith(b"\n"):
            return "checkpoint prefix does not end on a record boundary"
        last_raw = None
        for raw in reversed(prefix[:-1].split(b"\n")):
            if raw.strip():
                last_raw = raw
                break
        if last_raw is None:
            return "checkpoint prefix contains no anchored record"
        try:
            last_record = self._decode_line(last_raw, count)
        except LedgerFormatError:
            return "checkpoint prefix last record is malformed"
        if last_record.get("record_hash") != head:
            return "checkpoint head does not match anchored record"
        if _record_hash(last_record) != head:
            return "checkpoint anchored record hash is inconsistent"
        return None

    def _write_checkpoint_locked(
        self,
        *,
        count: int,
        head_hash: str,
        byte_offset: int,
        prefix_sha256: str,
        seq: int,
        secret: bytes,
    ) -> dict[str, Any]:
        body = {
            "schema": CHECKPOINT_SCHEMA,
            "count": count,
            "head_hash": head_hash,
            "byte_offset": byte_offset,
            "prefix_sha256": prefix_sha256,
            "checkpoint_seq": seq,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        signature = hmac.new(
            secret, _canonical_bytes(body), sha256
        ).hexdigest()
        checkpoint = {**body, CHECKPOINT_SIGNATURE_FIELD: signature}
        payload = (json.dumps(checkpoint, sort_keys=True) + "\n").encode(
            "utf-8"
        )
        _atomic_write_bytes(self.checkpoint_path, payload)
        self._update_high_water(seq, count, head_hash)
        return checkpoint

    # -- verification ----------------------------------------------------

    def _empty_result(self, mode: str) -> dict[str, Any]:
        return {
            "ok": False,
            "mode": mode,
            "count": 0,
            "head": GENESIS_HASH,
            "checkpoint_status": "absent",
            "checkpoint_seq": 0,
            "checkpoint_refreshed": False,
            "error": None,
        }

    def _refresh_logic_absent(
        self,
        result: dict[str, Any],
        *,
        refresh: bool,
        count: int,
        head: str,
        byte_offset: int,
        prefix_sha256: str,
    ) -> dict[str, Any]:
        secret = self._optional_secret()
        if refresh and secret is not None:
            checkpoint = self._write_checkpoint_locked(
                count=count,
                head_hash=head,
                byte_offset=byte_offset,
                prefix_sha256=prefix_sha256,
                seq=1,
                secret=secret,
            )
            result["checkpoint_status"] = "created"
            result["checkpoint_seq"] = checkpoint["checkpoint_seq"]
            result["checkpoint_refreshed"] = True
        return result

    def _verify_full_locked(
        self,
        data: bytes,
        *,
        refresh: bool,
    ) -> dict[str, Any]:
        result = self._empty_result("full")
        try:
            records = self._parse_records(data)
        except LedgerFormatError as exc:
            result["error"] = str(exc)
            result["checkpoint_status"] = "unverified"
            return result
        ok, head, count, error = self._verify_full_chain(records)
        if not ok:
            result["head"] = head
            result["count"] = count
            result["error"] = error
            result["checkpoint_status"] = "unverified"
            return result
        result["head"] = head
        result["count"] = count
        full_prefix_digest = sha256(data).hexdigest()

        if not self.checkpoint_path.exists():
            result["ok"] = True
            # No checkpoint exists: verification is a full genesis-to-EOF
            # audit, which re-establishes the trust anchor. Any prior
            # in-process high-water mark for this path is superseded.
            self._reset_high_water()
            result = self._refresh_logic_absent(
                result,
                refresh=refresh,
                count=count,
                head=head,
                byte_offset=len(data),
                prefix_sha256=full_prefix_digest,
            )
            return result

        secret = self._optional_secret()
        if secret is None:
            result["checkpoint_status"] = "missing_secret"
            result["error"] = (
                f"{CHECKPOINT_SECRET_ENV} is required to authenticate the existing checkpoint"
            )
            return result
        try:
            checkpoint = self._load_checkpoint(secret)
        except CheckpointAuthenticationError as exc:
            result["checkpoint_status"] = "invalid"
            result["error"] = str(exc)
            return result

        seq = checkpoint["checkpoint_seq"]
        cp_count = checkpoint["count"]
        cp_offset = checkpoint["byte_offset"]
        cp_head = checkpoint["head_hash"]

        if cp_count > count or cp_offset > len(data):
            result["checkpoint_status"] = "rollback"
            result["error"] = (
                "checkpoint count/offset exceeds ledger length (truncation or rollback)"
            )
            return result

        prefix = data[:cp_offset]
        prefix_error = self._validate_anchored_prefix(prefix, checkpoint)
        if prefix_error is not None:
            result["checkpoint_status"] = "rollback"
            result["error"] = prefix_error
            return result

        if self._rollback_detected(seq, cp_count, cp_head):
            result["checkpoint_status"] = "rollback"
            result["error"] = "checkpoint rollback or replacement detected"
            return result

        if cp_count == count and cp_offset == len(data) and cp_head == head:
            result["ok"] = True
            result["checkpoint_status"] = "matched"
            result["checkpoint_seq"] = seq
            if refresh:
                checkpoint = self._write_checkpoint_locked(
                    count=count,
                    head_hash=head,
                    byte_offset=len(data),
                    prefix_sha256=full_prefix_digest,
                    seq=seq + 1,
                    secret=secret,
                )
                result["checkpoint_seq"] = checkpoint["checkpoint_seq"]
                result["checkpoint_refreshed"] = True
            else:
                self._update_high_water(seq, cp_count, cp_head)
            return result

        if cp_count == count and cp_head != head:
            result["checkpoint_status"] = "rollback"
            result["error"] = "checkpoint head does not match ledger head"
            return result

        if cp_count == count:
            result["checkpoint_status"] = "rollback"
            result["error"] = "checkpoint offset does not match ledger length"
            return result

        # Ledger extends beyond the authenticated checkpoint: stale checkpoint
        # (for example after a crash between ledger fsync and checkpoint write)
        # or replayed older checkpoint. The prefix is authenticated, and the
        # full chain was independently verified above.
        result["ok"] = True
        result["checkpoint_status"] = "stale"
        result["checkpoint_seq"] = seq
        if refresh:
            checkpoint = self._write_checkpoint_locked(
                count=count,
                head_hash=head,
                byte_offset=len(data),
                prefix_sha256=full_prefix_digest,
                seq=seq + 1,
                secret=secret,
            )
            result["checkpoint_seq"] = checkpoint["checkpoint_seq"]
            result["checkpoint_refreshed"] = True
        else:
            self._update_high_water(seq, cp_count, cp_head)
        return result

    def _verify_incremental_locked(
        self,
        data: bytes,
        *,
        refresh: bool,
    ) -> dict[str, Any]:
        if not self.checkpoint_path.exists():
            result = self._verify_full_locked(data, refresh=refresh)
            if not result["mode"] == "full" or result["error"] is not None:
                return result
            # No checkpoint: full genesis-to-EOF verification is the fallback.
            result["fallback"] = True
            return result

        result = self._empty_result("incremental")
        secret = self._optional_secret()
        if secret is None:
            result["checkpoint_status"] = "missing_secret"
            result["error"] = (
                f"{CHECKPOINT_SECRET_ENV} is required to authenticate the existing checkpoint"
            )
            return result
        try:
            checkpoint = self._load_checkpoint(secret)
        except CheckpointAuthenticationError as exc:
            result["checkpoint_status"] = "invalid"
            result["error"] = str(exc)
            return result

        seq = checkpoint["checkpoint_seq"]
        cp_count = checkpoint["count"]
        cp_offset = checkpoint["byte_offset"]
        cp_head = checkpoint["head_hash"]
        size = len(data)

        if size < cp_offset:
            result["checkpoint_status"] = "rollback"
            result["error"] = (
                "ledger is shorter than authenticated checkpoint (truncation or rollback)"
            )
            return result

        prefix = data[:cp_offset]
        prefix_error = self._validate_anchored_prefix(prefix, checkpoint)
        if prefix_error is not None:
            result["checkpoint_status"] = "rollback"
            result["error"] = prefix_error
            return result

        if self._rollback_detected(seq, cp_count, cp_head):
            result["checkpoint_status"] = "rollback"
            result["error"] = "checkpoint rollback or replacement detected"
            return result

        suffix = data[cp_offset:]
        try:
            new_records = self._parse_records(suffix)
        except LedgerFormatError as exc:
            result["error"] = str(exc)
            result["checkpoint_status"] = "unverified"
            return result

        previous = cp_head
        count = cp_count
        for index, record in enumerate(new_records):
            stored_hash = record.get("record_hash")
            if not isinstance(stored_hash, str) or not stored_hash:
                result["error"] = (
                    f"appended record {cp_count + index} missing record_hash"
                )
                result["checkpoint_status"] = "unverified"
                return result
            if record.get("previous_hash") != previous:
                result["error"] = (
                    f"appended record {cp_count + index} previous_hash mismatch"
                )
                result["checkpoint_status"] = "unverified"
                return result
            if stored_hash != _record_hash(record):
                result["error"] = (
                    f"appended record {cp_count + index} hash mismatch"
                )
                result["checkpoint_status"] = "unverified"
                return result
            previous = stored_hash
            count += 1

        result["ok"] = True
        result["count"] = count
        result["head"] = previous
        result["checkpoint_seq"] = seq
        stale = len(new_records) > 0 or size > cp_offset
        result["checkpoint_status"] = "stale" if stale else "matched"
        result["checkpoint_seq"] = seq
        if refresh:
            checkpoint = self._write_checkpoint_locked(
                count=count,
                head_hash=previous,
                byte_offset=size,
                prefix_sha256=sha256(data).hexdigest(),
                seq=seq + 1,
                secret=secret,
            )
            result["checkpoint_seq"] = checkpoint["checkpoint_seq"]
            result["checkpoint_refreshed"] = True
        else:
            self._update_high_water(seq, cp_count, cp_head)
        return result

    def verify_detailed(
        self,
        *,
        full: bool = False,
        refresh: bool = True,
    ) -> dict[str, Any]:
        """Verify the ledger and return a structured verification report.

        ``verify`` anchors incrementally to an authenticated checkpoint when
        present and falls back to a full genesis-to-EOF audit when no
        checkpoint exists. ``verify_full`` always audits every record from
        genesis to EOF.
        """
        with self._lock():
            self._maybe_reset_high_water()
            data = self._read_bytes()
            if full:
                return self._verify_full_locked(data, refresh=refresh)
            return self._verify_incremental_locked(data, refresh=refresh)

    def verify(self) -> bool:
        try:
            return bool(self.verify_detailed()["ok"])
        except LedgerFormatError:
            return False

    def verify_full(self) -> bool:
        """Independent genesis-to-EOF audit path."""
        try:
            return bool(self.verify_detailed(full=True)["ok"])
        except LedgerFormatError:
            return False

    # -- public API ------------------------------------------------------

    def has_record(
        self,
        source_id: str | None = None,
        event: str | None = None,
    ) -> bool:
        """Return True when a matching ledger entry already exists.

        The lookup is read-only. A caller can use it to make an append
        idempotent without weakening the hash-chain verification performed by
        :meth:`append`.
        """
        with self._lock():
            for record in self._records():
                if source_id is not None and record.get("source_id") != source_id:
                    continue
                if event is not None and record.get("event") != event:
                    continue
                return True
            return False

    def append(
        self,
        event: str,
        payload: dict[str, Any],
        *,
        source_id: str | None = None,
        result_hash: str | None = None,
    ) -> dict[str, Any]:
        with self._lock():
            self._maybe_reset_high_water()
            data = self._read_bytes()
            verification = self._verify_incremental_locked(
                data, refresh=False
            )
            if not verification["ok"]:
                raise RuntimeError(
                    "MMI ledger chain verification failed; append denied"
                )

            count = int(verification["count"])
            previous_hash = str(verification["head"])
            checkpoint_seq = int(verification["checkpoint_seq"] or 0)

            body = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "event": event,
                "source_id": source_id,
                "result_hash": result_hash,
                "payload": payload,
                "previous_hash": previous_hash,
            }

            record_hash = _record_hash(body)
            record = {**body, "record_hash": record_hash}

            line = (json.dumps(record, sort_keys=True) + "\n").encode(
                "utf-8"
            )
            with self.path.open("ab") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
            _fsync_directory(self.path.parent)

            secret = self._optional_secret()
            if secret is not None:
                new_data = data + line
                self._write_checkpoint_locked(
                    count=count + 1,
                    head_hash=record_hash,
                    byte_offset=len(new_data),
                    prefix_sha256=sha256(new_data).hexdigest(),
                    seq=checkpoint_seq + 1,
                    secret=secret,
                )

            return record
