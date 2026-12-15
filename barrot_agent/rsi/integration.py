"""RSI integration hook for the autonomous loop.

The hook is transport-only: it accepts an already-produced QC mapping, records
a baseline or one bounded cycle, and never raises into the caller. It imports no
audio pipeline or QC implementation.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget, BudgetExhausted
from barrot_agent.rsi.evaluator import evaluate
from barrot_agent.rsi.loop import PROPOSALS, RSILoop

__all__ = ["maybe_run_rsi_cycle"]

_REASONS = {
    "promoted": "improved and approved",
    "needs_approval": "improved; approval required",
    "reverted": "regressed; reverted",
    "rejected_neutral": "neutral; rejected",
    "no_proposal": "no proposal for deficiency key",
}


def _result(ran: bool, outcome: str, proposal_key: str | None, reason: str) -> dict:
    return {
        "ran": ran,
        "outcome": outcome,
        "proposal_key": proposal_key,
        "reason": reason,
    }


def _unchanged(baseline: dict, current: dict) -> bool:
    verdict = evaluate(baseline, current)
    return verdict["outcome"] == "neutral" and all(
        value == 0.0 for value in verdict["deltas"].values()
    )


def maybe_run_rsi_cycle(
    *,
    workspace: Path,
    baseline: dict | None,
    current: dict,
    deficiency_key: str,
    approval_granted: bool = False,
) -> dict:
    """Record a baseline or run one bounded RSI cycle; never raise.

    Returns {ran, outcome, proposal_key, reason}. A budget stop or any other
    failure is reported as an outcome, never propagated to the task loop.
    """
    _disabled = os.environ.get("BARROT_RSI_DISABLED", "").strip().lower()
    if _disabled in ("1", "true", "yes"):
        return _result(False, "disabled", None, "BARROT_RSI_DISABLED set")
    key = (deficiency_key
           if isinstance(deficiency_key, str) and deficiency_key in PROPOSALS
           else None)
    try:
        root = Path(workspace)
        if not isinstance(current, dict):
            return _result(True, "error", key, "current metrics must be a mapping")

        baseline_path = root / ".barrot" / "rsi" / "baseline.json"
        if baseline is None:
            baseline_path.parent.mkdir(parents=True, exist_ok=True)
            baseline_path.write_text(
                json.dumps(current, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            _bl = MMILedger(root / ".barrot" / "mmi" / "execution_ledger.jsonl")
            _bl.append(
                "RSI_CYCLE",
                {"outcome": "baseline_established",
                 "baseline_path": str(baseline_path),
                 "current": current},
                source_id="rsi",
            )
            return _result(True, "baseline_established", None,
                           "baseline established at .barrot/rsi/baseline.json")

        if not isinstance(baseline, dict):
            return _result(True, "error", key, "baseline must be a mapping")
        if _unchanged(baseline, current):
            return _result(False, "no_change", None,
                           "deterministic output, no variance")

        ledger = MMILedger(root / ".barrot" / "mmi" / "execution_ledger.jsonl")
        loop = RSILoop(baseline, Budget(), ledger,
                       approval_granted=approval_granted)
        result = loop.run_cycle(deficiency_key, current)
        outcome = str(result.get("outcome", "error"))
        reason = _REASONS.get(
            outcome,
            str(result.get("verdict", {}).get("reason", outcome)),
        )
        return _result(True, outcome, result.get("proposal_key"), reason)
    except BudgetExhausted as exc:
        return _result(True, "budget_exhausted", key, str(exc))
    except Exception as exc:
        return _result(True, "error", key, f"{type(exc).__name__}: {exc}")


def propose_experiment(
    hypothesis: str,
    *,
    domain: str | None = None,
    iv=None,
    dvs=None,
    workspace=".",
) -> dict:
    """Design a controlled experiment for a hypothesis; log it to MMI; return it.

    Parallel to ``maybe_run_rsi_cycle``: that one tunes audio metrics by applying
    a mock transform. This one answers "what experiment would test H?" and does
    not run anything. The proposal is logged as an EXPERIMENT_PROPOSED event so
    every proposal has a durable, hash-chained record.
    """
    from pathlib import Path as _Path
    from barrot_agent.ingestion.mmi_ledger import MMILedger
    from barrot_agent.science.experimental_design import ExperimentalDesigner

    ws = _Path(workspace)
    ledger_path = ws / ".barrot" / "mmi" / "execution_ledger.jsonl"
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger = MMILedger(ledger_path)
    designer = ExperimentalDesigner(ledger=ledger, workspace=ws)
    proposal = designer.propose(hypothesis, domain=domain, iv=iv, dvs=dvs)
    record_hash = designer.log_proposal(proposal)
    return {
        "ran": True,
        "outcome": "PROPOSAL_LOGGED",
        "proposal": proposal.to_dict(),
        "ledger_record_hash": record_hash,
    }
