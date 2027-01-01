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
    def __init__(self, path=".barrot/mmi/execution_ledger.jsonl"):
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

    def _verify_incremental_unlocked(self):
        """Fail closed until checkpoints are authenticated and prefix-anchored.

        The legacy checkpoint format contains no authenticated digest of the
        complete prefix. Trusting its terminal record can therefore skip
        tampering in earlier records. Full-chain verification preserves the
        append-only integrity contract; an authenticated incremental format
        can be restored separately with compatibility tests.
        """
        return self._verify_full_unlocked()

    def verify_incremental(self):
        with self._locked():
            ok, _, _, _, _ = self._verify_incremental_unlocked()
            return ok

    def append(self, event, payload, *, source_id=None, result_hash=None):
        with self._locked():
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
