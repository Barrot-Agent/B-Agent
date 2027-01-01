#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

REPO_DIR="${BARROT_REPO_DIR:-$HOME/barrot/B-Agent-repair-20261125-113820}"
cd "$REPO_DIR"

git fetch origin science/discovery-state --quiet

mkdir -p .barrot/science .barrot/mmi

if git show origin/science/discovery-state:.barrot/science/synthesis_manifest.json > .barrot/science/synthesis_manifest.json.tmp 2>/dev/null; then
  mv .barrot/science/synthesis_manifest.json.tmp .barrot/science/synthesis_manifest.json
else
  rm -f .barrot/science/synthesis_manifest.json.tmp
fi

# NOTE: local ledger is source of truth (post-2026-12-30). Do NOT overwrite from remote.
# Remote science/discovery-state carries stale pre-reset ledger. Local append-only.
if [ ! -f .barrot/mmi/execution_ledger.jsonl ]; then
  git show origin/science/discovery-state:.barrot/mmi/execution_ledger.jsonl > .barrot/mmi/execution_ledger.jsonl 2>/dev/null || true
fi
else
  rm -f .barrot/mmi/execution_ledger.jsonl.tmp
fi

python3 - <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

manifest_p = Path(".barrot/science/synthesis_manifest.json")
ledger_p = Path(".barrot/mmi/execution_ledger.jsonl")

summary = {
    "synced_at": datetime.now(timezone.utc).isoformat(),
    "manifest_present": manifest_p.exists(),
    "ledger_lines": sum(1 for _ in ledger_p.open(encoding="utf-8")) if ledger_p.exists() else 0,
}

if manifest_p.exists():
    data = json.loads(manifest_p.read_text(encoding="utf-8")).get("synthesis", {})
    summary.update({
        "executed_signature": data.get("executed_signature"),
        "verdict": data.get("verdict"),
        "delta": data.get("delta"),
        "experiments_resolved": data.get("experiments_resolved"),
        "next_queued_signature": data.get("next_queued_signature"),
    })

Path(".barrot/science/termux_sync_status.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)
print(json.dumps(summary))
PY
python3 scripts/run_max_cognition_chain.py
python3 scripts/cross_corroborate_frontier.py
python3 scripts/promote_supported_cognition.py
python3 scripts/emit_bundle.py
