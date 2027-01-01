#!/usr/bin/env python3
"""Hash-chained file watcher for BridgeSync corpus assets."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

WATCH_FILES = (
    "data/math_corpus_converged.json",
    "data/math_corpus_real_sample.json",
    "results/mcp_sync/snapshot.json",
    "results/mcp_sync/last_good.json",
    "data/money/bounties.json",
)
LEDGER = Path(".barrot/mmi/execution_ledger.jsonl")

def _last_hash() -> str:
    if not LEDGER.exists():
        return ""
    lines = [l for l in LEDGER.read_text(encoding="utf-8").splitlines() if l.strip()]
    return json.loads(lines[-1]).get("record_hash", "") if lines else ""

def _append_event(rel_path: str, payload_sha: str) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    prev = _last_hash()
    record = {
        "event": "BRIDGESYNC_FILE_CONVERGED",
        "payload": {"file": rel_path, "payload_sha256": payload_sha},
        "previous_hash": prev,
        "source_id": "bridge_sync_watcher",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    record["record_hash"] = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")

def scan_once(seen: dict[str, str]) -> dict[str, str]:
    for rel in WATCH_FILES:
        p = Path(rel)
        if not p.exists():
            continue
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        if seen.get(rel) != digest:
            seen[rel] = digest
            _append_event(rel, digest)
            print(f"[BRIDGESYNC] Logged {rel} ({digest[:12]})")
    return seen

if __name__ == "__main__":
    import sys
    state = scan_once({})
    if "--once" not in sys.argv:
        while True:
            time.sleep(5)
            state = scan_once(state)
