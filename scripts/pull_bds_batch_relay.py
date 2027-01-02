#!/usr/bin/env python3
"""Download latest validated routine artifacts from Barrot-Agent/bds and pack compact summaries for barrot_batch_ask.py."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

OUT_PATH = Path("brain_corpus/bds_batch_relay.json")

def main() -> None:
    list_cmd = [
        "gh", "run", "list",
        "--repo", "Barrot-Agent/bds",
        "--workflow", "batch-video-to-routine.yml",
        "--status", "success",
        "--limit", "1",
        "--json", "databaseId,createdAt",
    ]
    res = subprocess.run(list_cmd, text=True, capture_output=True)
    if res.returncode != 0 or not res.stdout.strip():
        print("[SKIP] No successful bds batch runs available yet.")
        return

    runs = json.loads(res.stdout)
    if not runs:
        print("[SKIP] Empty run list from Barrot-Agent/bds.")
        return

    run_id = str(runs[0]["databaseId"])
    items = []
    with tempfile.TemporaryDirectory() as tmp:
        dl = subprocess.run(
            ["gh", "run", "download", run_id, "--repo", "Barrot-Agent/bds", "--dir", tmp],
            text=True,
            capture_output=True,
        )
        if dl.returncode != 0:
            raise RuntimeError(dl.stderr.strip())
        for fp in sorted(Path(tmp).rglob("routine_*.json")):
            data = json.loads(fp.read_text())
            items.append({
                "source_run_id": run_id,
                "artifact": fp.name,
                "bpm": data.get("bpm"),
                "frame_count": len(data.get("frames", [])),
                "unique_motifs": len(set(data.get("motif_hashes", []))),
                "total_phrases": len(data.get("motif_hashes", [])),
            })

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps({"run_id": run_id, "items": items}, indent=2))
    print(f"[OK] Relayed {len(items)} routine summaries from bds run {run_id} -> {OUT_PATH}")

if __name__ == "__main__":
    main()
