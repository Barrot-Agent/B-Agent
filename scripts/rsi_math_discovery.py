"""Run one audited, budgeted math-discovery cycle for the RSI ledger.

Loads a JSON math corpus, mines the first cross-domain structural match,
formalizes it, executes its Python assertion, and appends exactly one
hash-linked record.
"""

import argparse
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
DEFAULT_CORPUS_PATH = "data/math_corpus_sample.json"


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
        return {"outcome": "CORPUS_ERROR", "error": str(exc), "ledger_record": record}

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
        assertion_passed = True
        outcome = "ANALOGY_CANDIDATE"
        error = None
    except Exception as exc:  # noqa: BLE001 - failed assertion is a REJECTED candidate
        assertion_passed = False
        outcome = "REJECTED"
        error = f"{type(exc).__name__}: {exc}"

    verification = {
        "assertion_passed": assertion_passed,
        "formal_proof": False,
        "independent_verification": False,
        "scope": "shared_structure_consistency",
        "error": error,
    }
    record = _append(ledger, {
        "candidate_link": link,
        "hypothesis": hypothesis,
        "verification": verification,
        "outcome": outcome,
    })
    return {
        "outcome": outcome,
        "candidate_link": link,
        "hypothesis": hypothesis,
        "verification": verification,
        "ledger_record": record,
    }


def main(argv: list[str] | None = None) -> int:
    """Run one discovery cycle against the corpus named on the command line.

    An unreadable corpus is a hard failure: the error is printed, the
    ``CORPUS_ERROR`` outcome is appended to the ledger, and the exit code is 1.
    The sample corpus is only ever used as the explicit default, never as a
    silent fallback for a requested corpus that failed to load.
    """
    parser = argparse.ArgumentParser(
        description="Run one audited, budgeted math-discovery cycle."
    )
    parser.add_argument(
        "corpus",
        nargs="?",
        default=DEFAULT_CORPUS_PATH,
        help=f"path to a math corpus JSON file (default: {DEFAULT_CORPUS_PATH})",
    )
    args = parser.parse_args(argv)

    ledger = MMILedger(".barrot/mmi/execution_ledger.jsonl")
    result = run_math_discovery(
        ledger,
        Budget(max_tokens=1000, max_seconds=10.0),
        args.corpus,
    )
    outcome = result["outcome"]
    record = result.get("ledger_record") or {}

    if outcome == "CORPUS_ERROR":
        print(
            f"error: cannot load corpus {args.corpus!r}: {result.get('error')}",
            file=sys.stderr,
        )
    print(f"Corpus: {args.corpus}")
    print(f"Outcome: {outcome}")
    print(f"Ledger hash: {record.get('record_hash', 'none')}")
    return 0 if outcome in {"ANALOGY_CANDIDATE", "NO_MATCH"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
