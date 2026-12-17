#!/usr/bin/env python3
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from barrot_agent.directives import verify_ledger

LEDGER_PATH = Path(".barrot/mmi/execution_ledger.jsonl")
MANIFEST_PATH = Path(".barrot/science/synthesis_manifest.json")
PROFILE_PATH = Path("self_hosted_brain/cognition_profiles.json")
MEMORY_PATH = Path("MEMORY.md")


def main() -> None:
    if not LEDGER_PATH.exists():
        print("No execution ledger found. Run barrot-sync first.")
        return

    assert verify_ledger(LEDGER_PATH), "Ledger hash-chain verification failed!"

    supported: dict[str, dict] = {}
    total_outcomes = 0

    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        payload = rec.get("payload", rec)
        if payload.get("verdict") is not None:
            total_outcomes += 1
            ci95 = payload.get("ci95") or [0.0, 0.0]
            if payload.get("verdict") == "SUPPORTED" and ci95[0] > 0:
                sig = payload["hypothesis_signature"]
                supported[sig] = {
                    "signature": sig,
                    "module_path": payload.get("module_path"),
                    "hypothesis": payload.get("hypothesis"),
                    "delta": payload.get("delta"),
                    "ci95": ci95,
                    "n_trials": payload.get("n_trials"),
                }

    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "ledger_verified": True,
        "total_experiments_evaluated": total_outcomes,
        "supported_count": len(supported),
        "promoted_optimizations": list(supported.values()),
    }
    PROFILE_PATH.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")

    # Sync concise verified entries into MEMORY.md for the offline free brain
    existing_mem = MEMORY_PATH.read_text(encoding="utf-8") if MEMORY_PATH.exists() else "# MEMORY\n"
    new_lines = []
    for sig, item in supported.items():
        if sig not in existing_mem:
            new_lines.append(
                f"- [SUPPORTED `{sig}`] {item['hypothesis']} "
                f"(delta={item['delta']:+.4f}, ci95={item['ci95']})"
            )

    if new_lines:
        section_header = "\n## Sandboxed Cognition Promotions\n"
        if "## Sandboxed Cognition Promotions" not in existing_mem:
            existing_mem = existing_mem.rstrip() + "\n" + section_header
        existing_mem = existing_mem.rstrip() + "\n" + "\n".join(new_lines) + "\n"
        MEMORY_PATH.write_text(existing_mem, encoding="utf-8")

    print(json.dumps({
        "ledger_verified": True,
        "total_evaluated": total_outcomes,
        "supported_promoted": len(supported),
        "new_memory_entries": len(new_lines),
        "profile_path": str(PROFILE_PATH),
    }, indent=2))


if __name__ == "__main__":
    main()
