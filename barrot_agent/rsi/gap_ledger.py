"""Capability gap ledger — persists BLOCKED CCS synthesis attempts.

When Chameleon Capability Synthesis (CCS) cannot resolve a dependency,
the gap is written here as a durable JSONL record. A future task can
read the ledger and decide: retry with different acquirers, escalate
for human input, or synthesize the capability through other means.

Never raises. Never blocks task execution.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_PATH = ".barrot/rsi/capability_gaps.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_gap(
    *,
    module: str,
    reason: str,
    task_id: str | None = None,
    ledger_path: str | Path | None = None,
    extra: dict[str, Any] | None = None,
) -> dict:
    """Append a BLOCKED synthesis attempt to the gap ledger.

    Returns the record written. Never raises — failure to write is
    reported inside the returned dict (written=False).
    """
    record = {
        "module": module,
        "reason": reason,
        "task_id": task_id,
        "recorded_at": _now(),
    }
    if extra:
        record.update(extra)

    path = Path(ledger_path or os.environ.get("BARROT_GAP_LEDGER", DEFAULT_PATH))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")
        record["written"] = True
        record["path"] = str(path)
    except Exception as exc:
        record["written"] = False
        record["write_error"] = f"{type(exc).__name__}: {exc}"
    return record


def read_gaps(*, ledger_path: str | Path | None = None, limit: int = 100) -> list[dict]:
    """Read the most recent gaps. Returns [] if file missing or unreadable."""
    path = Path(ledger_path or os.environ.get("BARROT_GAP_LEDGER", DEFAULT_PATH))
    if not path.exists():
        return []
    out = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
        if len(out) >= limit:
            break
    return out


if __name__ == "__main__":
    import sys
    gaps = read_gaps(limit=50)
    if not gaps:
        print("No capability gaps recorded.")
        sys.exit(0)
    print(f"Last {len(gaps)} capability gaps:")
    for g in gaps:
        when = g.get("recorded_at", "?")[:19].replace("T", " ")
        print(f"  [{when}] {g.get('module')} — {g.get('reason', '')[:60]}")
