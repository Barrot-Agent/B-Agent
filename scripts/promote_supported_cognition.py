#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from barrot_agent.directives import verify_ledger

DIRECTIVES_PATH = Path(".barrot/directives.jsonl")
LEDGER_PATH = Path(".barrot/mmi/execution_ledger.jsonl")
CORPUS_RECORD_PATH = Path("brain_corpus/sandbox_cognition_discoveries.json")
MEMORY_PATH = Path("MEMORY.md")


def main() -> None:
    if DIRECTIVES_PATH.exists():
        assert verify_ledger(DIRECTIVES_PATH), "Directive ledger hash-chain verification failed!"

    if not LEDGER_PATH.exists():
        print("No execution ledger found. Run barrot-sync first.")
        return

    supported: dict[str, dict] = {}
    evaluated_domains: set[str] = set()
    total_outcomes = 0

    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        payload = rec.get("payload", rec)
        verdict = payload.get("verdict")
        if verdict is not None:
            total_outcomes += 1
            mod = str(payload.get("module_path", ""))
            if "/" in mod:
                evaluated_domains.add(mod.split("/")[1] if mod.startswith("barrot_agent/") else mod.split("/")[0])
            ci95 = payload.get("ci95") or [0.0, 0.0]
            if verdict == "SUPPORTED" and ci95[0] > 0:
                sig = payload["hypothesis_signature"]
                supported[sig] = {
                    "signature": sig,
                    "module_path": mod,
                    "hypothesis": payload.get("hypothesis"),
                    "delta": payload.get("delta"),
                    "ci95": ci95,
                    "n_trials": payload.get("n_trials"),
                }

    ranked = sorted(supported.values(), key=lambda x: -x["delta"])
    now_iso = datetime.now(timezone.utc).isoformat()

    if ranked:
        desc = (
            f"Empirically verified parameter and architecture optimizations from {total_outcomes} "
            f"sandboxed paired-trial experiments ({len(ranked)} SUPPORTED with 95% CI > 0): "
            + "; ".join(f"{r['hypothesis']} (delta={r['delta']:+.4f})" for r in ranked[:6])
        )
    else:
        desc = (
            f"Sandboxed scientific discovery ledger tracking {total_outcomes} paired-trial experiments "
            f"across {', '.join(sorted(evaluated_domains)) or 'barrot_agent'}; awaiting SUPPORTED promotions (95% CI > 0)."
        )

    corpus_payload = {
        "domain": "Autonomous Cognition & Empirical Optimization",
        "subdomain": "Sandboxed Discovery Flywheel Outcomes",
        "description": desc,
        "key_concepts": [
            f"{r['signature']}: {r['hypothesis']} (delta={r['delta']:+.4f}, ci95={r['ci95']})"
            for r in ranked[:12]
        ] or [f"evaluated_experiments={total_outcomes}", "sandbox_isolation=verified"],
        "frameworks": sorted({r["module_path"] for r in ranked if r.get("module_path")}) or sorted(evaluated_domains),
        "ingested_at": now_iso,
        "supported_records": ranked,
    }

    CORPUS_RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    CORPUS_RECORD_PATH.write_text(json.dumps(corpus_payload, indent=2) + "\n", encoding="utf-8")

    existing_mem = MEMORY_PATH.read_text(encoding="utf-8") if MEMORY_PATH.exists() else "# MEMORY\n"
    new_mem_lines = [
        f"- [SUPPORTED `{item['signature']}`] {item['hypothesis']} (delta={item['delta']:+.4f}, ci95={item['ci95']})"
        for item in ranked
        if item["signature"] not in existing_mem
    ]
    if new_mem_lines:
        if "## Sandboxed Cognition Promotions" not in existing_mem:
            existing_mem = existing_mem.rstrip() + "\n\n## Sandboxed Cognition Promotions\n"
        existing_mem = existing_mem.rstrip() + "\n" + "\n".join(new_mem_lines) + "\n"
        MEMORY_PATH.write_text(existing_mem, encoding="utf-8")

    print(json.dumps({
        "total_evaluated": total_outcomes,
        "supported_promoted": len(ranked),
        "new_memory_entries": len(new_mem_lines),
        "corpus_record_path": str(CORPUS_RECORD_PATH),
    }, indent=2))


if __name__ == "__main__":
    main()
