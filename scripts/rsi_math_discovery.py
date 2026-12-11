"""Run one audited, budgeted math-discovery cycle for the RSI ledger.

Loads a JSON math corpus, mines the first cross-domain structural match,
formalizes it, executes its Python assertion, and appends exactly one
hash-linked record.
"""

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from barrot_agent.analysis.math_corpus_parser import MathCorpusError, load_math_nodes
from barrot_agent.analysis.math_hypothesis_formalizer import HypothesisFormalizer
from barrot_agent.analysis.math_pattern_miner import mine_patterns
from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget, BudgetExhausted

EVENT = "RSI_MATH_DISCOVERY"
SOURCE_ID = "rsi_math"
COMPUTE_CHARGE = 5


def _append(ledger: MMILedger, payload: dict) -> dict:
    return ledger.append(EVENT, payload, source_id=SOURCE_ID)


def run_math_discovery(ledger: MMILedger, budget: Budget, corpus_path: str) -> dict:
    """Charge budget, load corpus, mine, formalize, verify, and audit."""
    # Charge before any expensive work so exhaustion cannot load or mine.
    try:
        budget.charge_compute(COMPUTE_CHARGE)
        budget.check_time()
    except BudgetExhausted as exc:
        record = _append(ledger, {"outcome": "BUDGET_EXHAUSTED", "reason": str(exc)})
        return {"outcome": "BUDGET_EXHAUSTED", "ledger_record": record}

    try:
        nodes = load_math_nodes(corpus_path)
    except MathCorpusError as exc:
        record = _append(ledger, {"outcome": "CORPUS_ERROR", "error": str(exc)})
        return {"outcome": "CORPUS_ERROR", "ledger_record": record}

    links = mine_patterns(nodes)
    if not links:
        record = _append(ledger, {"outcome": "NO_MATCH"})
        return {"outcome": "NO_MATCH", "ledger_record": record}

    link = links[0]
    by_id = {node.node_id: node for node in nodes}
    hypothesis = HypothesisFormalizer().formalize(
        link, by_id[link["source_a"]], by_id[link["source_b"]]
    )

    try:
        exec(hypothesis["python_assertion"], {}, dict(by_id))  # noqa: S102 - generated assertion
        outcome = "PROMOTED"
    except Exception:  # noqa: BLE001 - failed assertion is a REJECTED candidate
        outcome = "REJECTED"

    record = _append(ledger, {
        "candidate_link": link,
        "hypothesis": hypothesis,
        "outcome": outcome,
    })
    return {
        "outcome": outcome,
        "candidate_link": link,
        "hypothesis": hypothesis,
        "ledger_record": record,
    }


def main() -> int:
    ledger = MMILedger(".barrot/mmi/execution_ledger.jsonl")
    result = run_math_discovery(
        ledger,
        Budget(max_tokens=1000, max_seconds=10.0),
        "data/math_corpus_sample.json",
    )
    record = result.get("ledger_record") or {}
    print(f"Outcome: {result['outcome']}")
    print(f"Ledger hash: {record.get('record_hash', 'none')}")
    return 0 if result["outcome"] in {"PROMOTED", "NO_MATCH"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
