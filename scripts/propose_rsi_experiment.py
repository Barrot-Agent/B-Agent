import sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / "barrot/B-Agent-repair-20261125-113820"))
from barrot_agent.rsi.integration import propose_experiment
from barrot_agent.science.experimental_design import Variable

hypothesis = (
    "Trying all 3 ChangeProposals per cycle and selecting the "
    "highest-verdict one improves the promote rate over single "
    "first-proposal selection."
)
iv = Variable(
    name="selection_strategy",
    description="how many proposals are tried per cycle",
    levels=["single_first", "try_all_pick_best"],
)
dvs = [
    Variable(name="promote_rate", description="fraction of cycles where outcome is improved", unit="%"),
    Variable(name="mean_cycles_to_promotion", description="cycles until the first promoted outcome", unit="cycles"),
]

result = propose_experiment(hypothesis, domain="rsi", iv=iv, dvs=dvs)
p = result["proposal"]
print(f"proposal_id:      {p['proposal_id']}")
print(f"signature:        {p['hypothesis_signature']}")
print(f"ledger_record:    {result['ledger_record_hash']}")
print(f"statistical_test: {p['statistical_test']}")
print(f"sample_size:      {p['sample_size_per_condition']} per condition")
print(f"total_trials:     {p['cost_estimate']['total_trials']}")
print(f"IV levels:        {p['iv']['levels']}")
print(f"DV names:         {[d['name'] for d in p['dvs']]}")
print(f"needs_human_input:{p['needs_human_input']}")
