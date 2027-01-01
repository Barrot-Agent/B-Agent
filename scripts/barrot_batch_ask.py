#!/usr/bin/env python3
"""Token-budgeted map-reduce runner for barrot-ask (stays under 4,800 input token cap)."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

MAX_INPUT_TOKENS = 3800  # Leaves 600-token headroom below daemon's 4,800 limit
CHARS_PER_TOKEN = 2.0    # Conservative character-to-token estimate


def estimate_tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN) + 1


def pack_batches(items: list[dict], prompt_overhead_tokens: int = 350) -> list[list[dict]]:
    budget = max(500, MAX_INPUT_TOKENS - prompt_overhead_tokens)
    seen_hashes: set[str] = set()
    batches: list[list[dict]] = []
    current: list[dict] = []
    used = 0

    for item in items:
        serialized = json.dumps(item, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        if digest in seen_hashes:
            continue
        seen_hashes.add(digest)

        cost = estimate_tokens(serialized)
        if current and used + cost > budget:
            batches.append(current)
            current = [item]
            used = cost
        else:
            current.append(item)
            used += cost

    if current:
        batches.append(current)
    return batches


def ask_barrot(prompt: str, dry_run: bool = False) -> str:
    import os, shutil, sys
    if dry_run:
        return f"[DRY_RUN tokens={estimate_tokens(prompt)}] {prompt[:160]}..."
    exe = shutil.which("barrot-ask")
    if exe:
        cmd = [exe, prompt]
    elif Path("scripts/barrot_ask.py").exists():
        cmd = [sys.executable, "scripts/barrot_ask.py", prompt]
    else:
        cmd = ["bash", "-ic", 'barrot-ask "$1"', "_", prompt]
    res = subprocess.run(cmd, text=True, capture_output=True, env=os.environ)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip())
    return res.stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-json", required=True, help="Path to JSON list or object with 'preprints'/'items'")
    parser.add_argument("--instruction", required=True, help="Map instruction applied to each token-bounded batch")
    parser.add_argument("--reduce-instruction", default="Synthesize the batch findings into 3 deduplicated, grounded conclusions.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--out", default="brain_corpus/batch_ask_synthesis.json")
    args = parser.parse_args()

    raw = json.loads(Path(args.input_json).read_text())
    if isinstance(raw, list):
        items = raw
    elif "preprints" in raw or "items" in raw:
        items = raw.get("preprints") or raw.get("items") or []
    else:
        items = []
        for k, v in raw.items():
            if isinstance(v, list):
                items.extend({"section": k, "entry": entry} for entry in v)
            elif isinstance(v, dict):
                items.extend({"section": k, "key": sk, "value": sv} for sk, sv in v.items())
            else:
                items.append({"section": k, "value": v})
    batches = pack_batches(items)

    map_outputs = []
    for idx, batch in enumerate(batches):
        map_prompt = f"{args.instruction}\n\n=== BATCH {idx + 1}/{len(batches)} ===\n{json.dumps(batch, indent=2)}"
        map_outputs.append(ask_barrot(map_prompt, dry_run=args.dry_run))

    if len(map_outputs) == 1:
        final_output = map_outputs[0]
    else:
        per_slice = max(600, int((MAX_INPUT_TOKENS * CHARS_PER_TOKEN - 600) / max(1, len(map_outputs))))
        combined = "\n\n".join(f"--- Batch {i + 1} ---\n{out[:per_slice]}" for i, out in enumerate(map_outputs))
        reduce_prompt = f"{args.reduce_instruction}\n\n{combined}"
        final_output = ask_barrot(reduce_prompt, dry_run=args.dry_run)

    payload = {
        "batch_count": len(batches),
        "input_items": len(items),
        "map_outputs": map_outputs,
        "reduced_synthesis": final_output,
    }
    Path(args.out).write_text(json.dumps(payload, indent=2))
    print(f"[OK] Processed {len(items)} items across {len(batches)} token-safe batches -> {args.out}")


if __name__ == "__main__":
    main()
