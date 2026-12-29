#!/usr/bin/env python3
"""RSI Loop Selection Strategy Experiment. Proposal 7b20bb94c08b."""
import json, random, sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / "barrot/B-Agent-repair-20261125-113820"))

from barrot_agent.rsi.loop import RSILoop, PROPOSALS
from barrot_agent.rsi.budget import Budget
from barrot_agent.ingestion.mmi_ledger import MMILedger

SEVERITY = {"promoted": 5, "needs_approval": 4, "rejected_neutral": 2,
            "no_proposal": 1, "reverted": 0}


def random_baseline(seed):
    r = random.Random(seed)
    return {
        "rms_dbfs": r.uniform(-24, -14),
        "peak_dbfs": r.uniform(-2.0, -1.0),
        "phase_correlation": r.uniform(0.55, 0.95),
        "clipping_count": r.randint(0, 5),
        "duration_seconds": r.uniform(60, 120),
    }


def trial(baseline, strategy, ledger_path):
    loop = RSILoop(baseline, Budget(), MMILedger(ledger_path), approval_granted=True)
    current = dict(baseline)
    if strategy == "single_first":
        return loop.run_cycle("increase_gain", current).get("outcome", "unknown")
    best_outcome, best_sev = "no_proposal", -1
    for key in PROPOSALS:
        outcome = loop.run_cycle(key, dict(current)).get("outcome", "unknown")
        sev = SEVERITY.get(outcome, 0)
        if sev > best_sev:
            best_sev, best_outcome = sev, outcome
    return best_outcome


def bootstrap_delta(a, b, n_boot=10000, seed=42):
    rng = random.Random(seed)
    n = len(a)
    deltas = []
    for _ in range(n_boot):
        idx = [rng.randint(0, n - 1) for _ in range(n)]
        d = sum(b[i] for i in idx) / n - sum(a[i] for i in idx) / n
        deltas.append(d)
    deltas.sort()
    return deltas[int(0.025 * n_boot)], deltas[int(0.975 * n_boot)]


def main(n=30):
    tmp = Path(".barrot/experiment_rsi_selection")
    tmp.mkdir(parents=True, exist_ok=True)
    ledger_path = tmp / "trials.jsonl"
    if ledger_path.exists():
        ledger_path.unlink()

    results = {"single_first": [], "try_all_pick_best": []}
    for i in range(n):
        baseline = random_baseline(1000 + i)
        results["single_first"].append(trial(baseline, "single_first", ledger_path))
        results["try_all_pick_best"].append(trial(baseline, "try_all_pick_best", ledger_path))

    print(f"n = {n} paired trials")
    for strategy in ("single_first", "try_all_pick_best"):
        outcomes = results[strategy]
        promote = sum(1 for o in outcomes if o == "promoted")
        print(f"{strategy}: promoted {promote}/{n} ({promote / n * 100:.1f}%)")

    a = [1 if o == "promoted" else 0 for o in results["single_first"]]
    b = [1 if o == "promoted" else 0 for o in results["try_all_pick_best"]]
    delta = sum(b) / n - sum(a) / n
    lo, hi = bootstrap_delta(a, b)
    print(f"delta: {delta * 100:+.1f}pp  CI95: [{lo * 100:+.1f}pp, {hi * 100:+.1f}pp]")

    (tmp / "results.json").write_text(json.dumps({
        "n": n,
        "single_first": results["single_first"],
        "try_all_pick_best": results["try_all_pick_best"],
        "delta_promote": delta,
        "ci95": [lo, hi],
    }, indent=2))
    print(f"saved: {tmp / 'results.json'}")
    return 0


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    sys.exit(main(n))
