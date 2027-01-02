"""Hash-chained MMI ledger with incremental checkpoint verification."""
from __future__ import annotations
import contextlib, fcntl, json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64


def _compute_record_hash(body):
    return sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class MMILedger:
    def __init__(self, path: str | Path = Path('.barrot/mmi/execution_ledger.jsonl')):
        self.path = Path(path)
        self._ckpt_path = self.path.parent / (self.path.name + ".ckpt")

    @contextlib.contextmanager
    def _locked(self):
        lp = self.path.parent / (self.path.name + ".lock")
        lp.parent.mkdir(parents=True, exist_ok=True)
        with lp.open("w") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def _records(self):
        out = []
        if self.path.exists():
            with self.path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        out.append(json.loads(line))
        return out

    def _load_valid_checkpoint_unlocked(self):
        if not self._ckpt_path.exists():
            return None
        try:
            ckpt = json.loads(self._ckpt_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(ckpt, dict):
            return None
        for k in ("record_count", "byte_offset", "terminal_record_hash", "terminal_line_start"):
            if k not in ckpt:
                return None
        return ckpt

    def _save_checkpoint_unlocked(self, rc, bo, trh, tls):
        p = {"record_count": rc, "byte_offset": bo, "terminal_record_hash": trh, "terminal_line_start": tls}
        self._ckpt_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._ckpt_path.with_suffix(self._ckpt_path.suffix + ".tmp")
        tmp.write_text(json.dumps(p, sort_keys=True, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self._ckpt_path)

    def _scan_from_fh(self, fh, prev, count, byte_offset, line_start):
        cur = prev
        last_start = line_start
        while True:
            start_pos = fh.tell()
            raw = fh.readline()
            if not raw:
                break
            if not raw.strip():
                continue
            last_start = start_pos
            try:
                rec = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return False, count, start_pos, cur, last_start
            if not isinstance(rec, dict):
                return False, count, start_pos, cur, last_start
            if rec.get("previous_hash") != cur:
                return False, count, start_pos, cur, last_start
            stored = rec.get("record_hash")
            body = {k: v for k, v in rec.items() if k != "record_hash"}
            if not stored or _compute_record_hash(body) != stored:
                return False, count, start_pos, cur, last_start
            count += 1
            cur = stored
        return True, count, fh.tell(), cur, last_start

    def _verify_full_unlocked(self):
        if not self.path.exists():
            return True, 0, 0, GENESIS_HASH, 0
        with self.path.open("rb") as fh:
            return self._scan_from_fh(fh, GENESIS_HASH, 0, 0, 0)

    def verify(self):
        with self._locked():
            ok, _, _, _, _ = self._verify_full_unlocked()
            return ok

    def has_record(self, source_id, event):
        """Return whether a verified ledger contains the requested event.

        A full-chain scan is intentional: callers use this for idempotency,
        and must not treat a checkpoint as proof that an earlier prefix is
        authentic.
        """
        with self._locked():
            ok, _, _, _, _ = self._verify_full_unlocked()
            if not ok:
                raise RuntimeError("MMI ledger chain verification failed; read denied")
            return any(
                record.get("source_id") == source_id and record.get("event") == event
                for record in self._records()
            )

    def _verify_incremental_unlocked(self):
        ckpt = self._load_valid_checkpoint_unlocked()
        if ckpt is None:
            return self._verify_full_unlocked()
        if not self.path.exists():
            if ckpt["record_count"] == 0 and ckpt["byte_offset"] == 0 and ckpt["terminal_record_hash"] == GENESIS_HASH:
                return True, 0, 0, GENESIS_HASH, 0
            return False, 0, 0, GENESIS_HASH, 0
        fs = self.path.stat().st_size
        co = ckpt["byte_offset"]
        cc = ckpt["record_count"]
        ch = ckpt["terminal_record_hash"]
        cls = ckpt["terminal_line_start"]
        if fs < co:
            return False, cc, fs, ch, cls
        with self.path.open("rb") as fh:
            if cc == 0:
                if co != 0 or ch != GENESIS_HASH:
                    return False, 0, 0, GENESIS_HASH, 0
                fh.seek(0)
            else:
                if cls >= co or co > fs:
                    return False, cc, co, ch, cls
                fh.seek(cls)
                ab = fh.read(co - cls)
                if fh.tell() != co or not ab.endswith(b"\n"):
                    return False, cc, co, ch, cls
                try:
                    anchor = json.loads(ab.strip().decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    return False, cc, co, ch, cls
                if not isinstance(anchor, dict) or anchor.get("record_hash") != ch:
                    return False, cc, co, ch, cls
                body = {k: v for k, v in anchor.items() if k != "record_hash"}
                if _compute_record_hash(body) != ch:
                    return False, cc, co, ch, cls
            return self._scan_from_fh(fh, ch, cc, co, cls)

    def verify_incremental(self):
        with self._locked():
            ok, _, _, _, _ = self._verify_incremental_unlocked()
            return ok

    def append(self, event, payload, *, source_id=None, result_hash=None):
        with self._locked():
            # Incremental checkpoints only authenticate the terminal anchor;
            # they cannot detect edits to an earlier prefix. Verify the complete
            # chain before every append so tampering always fails closed.
            ok, count, byte_offset, prev, _ = self._verify_full_unlocked()
            if not ok:
                raise RuntimeError("MMI ledger chain verification failed; append denied")
            body = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "event": event,
                "source_id": source_id,
                "result_hash": result_hash,
                "payload": payload,
                "previous_hash": prev,
            }
            rh = _compute_record_hash(body)
            rec = {**body, "record_hash": rh}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            rs = byte_offset
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
            no = self.path.stat().st_size
            self._save_checkpoint_unlocked(count + 1, no, rh, rs)
            return rec
