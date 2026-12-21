import json, sys
from pathlib import Path
sys.path.insert(0, str(Path.home() / "barrot/B-Agent-repair-20261125-113820"))
from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.science.experimental_design import ExperimentalDesigner

r = json.loads(Path(".barrot/experiment_rsi_selection/results.json").read_text())
ledger = MMILedger(Path(".barrot/mmi/execution_ledger.jsonl"))
designer = ExperimentalDesigner(ledger=ledger)

if r["ci95"][0] > 0:
    verdict = "SUPPORTED"
elif r["ci95"][1] < 0:
    verdict = "REJECTED"
else:
    verdict = "INCONCLUSIVE"

outcome = {
    "verdict": verdict,
    "delta_promote_rate": r["delta_promote"],
    "ci95": r["ci95"],
    "n_trials": r["n"],
    "single_first_promoted": sum(1 for o in r["single_first"] if o == "promoted"),
    "try_all_pick_best_promoted": sum(1 for o in r["try_all_pick_best"] if o == "promoted"),
    "single_first_total": len(r["single_first"]),
    "try_all_pick_best_total": len(r["try_all_pick_best"]),
}
record_hash = designer.record_outcome("7b20bb94c08b", outcome)
print(f"verdict: {verdict}")
print(f"outcome logged: {record_hash}")
