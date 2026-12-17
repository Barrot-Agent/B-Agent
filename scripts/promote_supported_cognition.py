#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from collections import defaultdict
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
    subsystem_stats: dict[str, dict] = defaultdict(
        lambda: {"total": 0, "supported": 0, "inconclusive": 0, "rejected": 0, "delta_sum": 0.0}
    )
    total_outcomes = 0

    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        payload = rec.get("payload", rec)
        verdict = payload.get("verdict")
        if verdict is None:
            continue

        total_outcomes += 1
        mod = str(payload.get("module_path", ""))
        parts = mod.split("/")
        subsystem = parts[1] if mod.startswith("barrot_agent/") and len(parts) > 2 else parts[0] or "core"
        delta = float(payload.get("delta") or 0.0)

        st = subsystem_stats[subsystem]
        st["total"] += 1
        st["delta_sum"] += delta
        v_key = verdict.lower()
        if v_key in st:
            st[v_key] += 1

        ci95 = payload.get("ci95") or [0.0, 0.0]
        if verdict == "SUPPORTED" and ci95[0] > 0:
            sig = payload["hypothesis_signature"]
            supported[sig] = {
                "signature": sig,
                "module_path": mod,
                "subsystem": subsystem,
                "hypothesis": payload.get("hypothesis"),
                "delta": delta,
                "ci95": ci95,
                "n_trials": payload.get("n_trials"),
            }

    ranked = sorted(supported.values(), key=lambda x: -x["delta"])
    corroborated_subsystems = {
        sub: {
            "total": st["total"],
            "supported": st["supported"],
            "inconclusive": st["inconclusive"],
            "rejected": st["rejected"],
            "mean_delta": round(st["delta_sum"] / max(st["total"], 1), 6),
        }
        for sub, st in sorted(subsystem_stats.items())
    }
    now_iso = datetime.now(timezone.utc).isoformat()

    top_summary = "; ".join(f"{r['hypothesis']} (delta={r['delta']:+.4f})" for r in ranked[:6])
    sub_summary = ", ".join(
        f"{sub}({d['supported']}/{d['total']} supported, mean_delta={d['mean_delta']:+.4f})"
        for sub, d in corroborated_subsystems.items()
    )
    desc = (
        f"Cross-corroborated empirical synthesis across {total_outcomes} sandboxed experiments "
        f"({len(ranked)} SUPPORTED with 95% CI > 0). Winners: {top_summary or 'none yet'}. "
        f"Subsystem matrix: {sub_summary}."
    )

    corpus_payload = {
        "domain": "Autonomous Cognition & Empirical Optimization",
        "subdomain": "Cross-Corroborated Sandboxed Discovery Matrix",
        "description": desc,
        "key_concepts": [
            f"{r['signature']}: {r['hypothesis']} (delta={r['delta']:+.4f}, ci95={r['ci95']})"
            for r in ranked[:12]
        ] + [
            f"subsystem:{sub} total={d['total']} supported={d['supported']} rejected={d['rejected']} mean_delta={d['mean_delta']:+.4f}"
            for sub, d in list(corroborated_subsystems.items())[:12]
        ],
        "frameworks": sorted(corroborated_subsystems.keys()),
        "ingested_at": now_iso,
        "supported_records": ranked,
        "subsystem_corroboration": corroborated_subsystems,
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
        "subsystems_corroborated": len(corroborated_subsystems),
        "new_memory_entries": len(new_mem_lines),
        "corpus_record_path": str(CORPUS_RECORD_PATH),
    }, indent=2))

if __name__ == "__main__":
    main()
