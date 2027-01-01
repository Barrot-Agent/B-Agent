"""Bounded RSI loop machinery with deterministic mock proposals.

Phase 3 proves observe -> propose -> evaluate -> gate -> record without editing
any production or pipeline file. A proposal only transforms a metrics mapping;
the input mapping is never mutated, so the pre-cycle state remains the rollback.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from barrot_agent.rsi.budget import Budget, BudgetExhausted
from barrot_agent.rsi.evaluator import evaluate

__all__ = ["ChangeProposal", "PROPOSALS", "RSILoop"]

LEDGER_EVENT = "RSI_CYCLE_LOOP"


def _number(metrics: dict, key: str) -> float | None:
    value = metrics.get(key)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _increase_gain(metrics, amount=3.0) -> dict:
    proposed = dict(metrics)
    rms = _number(metrics, "rms_dbfs")
    if rms is not None:
        proposed["rms_dbfs"] = rms + amount
    return proposed


def _widen_stereo(metrics, amount=0.15) -> dict:
    proposed = dict(metrics)
    phase = _number(metrics, "phase_correlation")
    if phase is not None:
        proposed["phase_correlation"] = phase - amount
    return proposed


def _reduce_clipping(metrics, amount=0) -> dict:
    proposed = dict(metrics)
    if _number(metrics, "clipping_count") is not None:
        proposed["clipping_count"] = amount
    return proposed



def _validate_dsp_param(param: str, value: float) -> None:
    from dataclasses import replace
    from barrot_agent.science.audio_adapter import DspTransform

    replace(DspTransform(), **{param: float(value)})


def _set_gain_db(metrics, gain_db: float = 0.0) -> dict:
    _validate_dsp_param("gain_db", gain_db)
    proposed = dict(metrics)
    rms = _number(metrics, "rms_dbfs")
    if rms is not None:
        proposed["rms_dbfs"] = rms + float(gain_db)
    return proposed


def _set_stereo_width(metrics, stereo_width: float = 1.0) -> dict:
    _validate_dsp_param("stereo_width", stereo_width)
    proposed = dict(metrics)
    phase = _number(metrics, "phase_correlation")
    if phase is not None:
        proposed["phase_correlation"] = max(-1.0, min(1.0, phase - (float(stereo_width) - 1.0)))
    return proposed


def _set_limiter_ceiling_db(metrics, limiter_ceiling_db: float = -1.0) -> dict:
    _validate_dsp_param("limiter_ceiling_db", limiter_ceiling_db)
    proposed = dict(metrics)
    peak = _number(metrics, "peak_dbfs")
    if peak is not None:
        proposed["peak_dbfs"] = min(peak, float(limiter_ceiling_db))
    if float(limiter_ceiling_db) <= -0.5 and _number(metrics, "clipping_count") is not None:
        proposed["clipping_count"] = 0
    return proposed


def _set_fade_seconds(metrics, fade_seconds: float = 0.0) -> dict:
    _validate_dsp_param("fade_seconds", fade_seconds)
    proposed = dict(metrics)
    dur = _number(metrics, "duration_seconds")
    if dur is not None:
        proposed["duration_seconds"] = max(0.0, dur)
    return proposed


@dataclass(frozen=True)
class ChangeProposal:
    key: str
    description: str
    transform: Callable[[dict], dict]
    real_callable: Callable[[dict, object, object], dict] | None = None


PROPOSALS: dict[str, ChangeProposal] = {
    "increase_gain": ChangeProposal(
        key="increase_gain",
        description="Add +3.0 dB to rms_dbfs (mock transform, no file edits).",
        transform=_increase_gain,
    ),
    "widen_stereo": ChangeProposal(
        key="widen_stereo",
        description="Subtract 0.15 from phase_correlation (mock transform).",
        transform=_widen_stereo,
    ),
    "reduce_clipping": ChangeProposal(
        key="reduce_clipping",
        description="Set clipping_count to 0 (mock transform, no file edits).",
        transform=_reduce_clipping,
    ),
    "gain_db": ChangeProposal(
        key="gain_db",
        description="Adjust master gain_db within [-6.0, 6.0] dB (bounded DSP transform).",
        transform=_set_gain_db,
    ),
    "stereo_width": ChangeProposal(
        key="stereo_width",
        description="Adjust stereo_width within [0.0, 2.0] (bounded DSP transform).",
        transform=_set_stereo_width,
    ),
    "limiter_ceiling_db": ChangeProposal(
        key="limiter_ceiling_db",
        description="Set limiter_ceiling_db within [-2.0, -0.5] dBFS (bounded DSP transform).",
        transform=_set_limiter_ceiling_db,
    ),
    "fade_seconds": ChangeProposal(
        key="fade_seconds",
        description="Apply fade_seconds within [0.0, 5.0] s (bounded DSP transform).",
        transform=_set_fade_seconds,
    ),
}


class RSILoop:
    """One bounded cycle: propose, evaluate independently, gate, and record.

    ``ledger`` is either a list, which receives a flat event dict per cycle, or
    an object with ``append(event, payload)`` such as ``MMILedger``.
    """

    def __init__(self, baseline: dict, budget: Budget, ledger,
                 approval_granted: bool = False,
                 proposals_override: dict | None = None,
                 brief_path: object | None = None,
                 workspace: object | None = None):
        if not isinstance(baseline, dict):
            raise TypeError("baseline must be a mapping")
        self.baseline = baseline
        self.budget = budget
        self.ledger = ledger
        self.approval_granted = approval_granted
        self.proposals = PROPOSALS if proposals_override is None else proposals_override
        self.brief_path = brief_path
        self.workspace = workspace

    def propose(self, deficiency_key: str) -> ChangeProposal | None:
        entry = self.proposals.get(deficiency_key)
        if entry is None or isinstance(entry, ChangeProposal):
            return entry
        if not isinstance(entry, dict):
            return None
        return ChangeProposal(
            key=deficiency_key,
            description=str(entry.get("description", deficiency_key)),
            transform=entry.get("transform") or (lambda metrics: dict(metrics)),
            real_callable=entry.get("real_callable"),
        )

    def charge_budget(self, tokens: int = 0, compute: int = 0) -> None:
        self.budget.charge_tokens(tokens)
        self.budget.charge_compute(compute)

    def _apply(self, proposal: ChangeProposal, current: dict) -> dict:
        if proposal.real_callable is None:
            return proposal.transform(current)
        if self.brief_path is None or self.workspace is None:
            raise ValueError(
                f"real proposal {proposal.key!r} needs brief_path and workspace")
        return proposal.real_callable(current, self.brief_path, self.workspace)

    def _record(self, outcome: str, proposal_key: str, deltas: dict) -> None:
        payload = {"outcome": outcome, "proposal_key": proposal_key, "deltas": deltas}
        if isinstance(self.ledger, list):
            self.ledger.append({"event": LEDGER_EVENT, **payload})
        else:
            self.ledger.append(LEDGER_EVENT, payload)

    def run_cycle(self, deficiency_key: str, current: dict) -> dict:
        proposal = self.propose(deficiency_key)
        if proposal is None:
            return {"outcome": "no_proposal"}

        try:
            self.charge_budget(compute=1)
        except BudgetExhausted:
            self._record("budget_exhausted", proposal.key, {})
            raise

        proposed_metrics = self._apply(proposal, current)
        verdict = evaluate(self.baseline, proposed_metrics)

        if verdict["outcome"] == "improved":
            outcome = "promoted" if self.approval_granted else "needs_approval"
        elif verdict["outcome"] == "regressed":
            outcome = "reverted"
        else:
            outcome = "rejected_neutral"

        deltas = verdict.get("deltas", {})
        self._record(outcome, proposal.key, deltas)
        return {
            "outcome": outcome,
            "proposal_key": proposal.key,
            "deltas": deltas,
            "verdict": verdict,
        }
    _SEVERITY_RANK = {
        "promoted": 5,
        "needs_approval": 4,
        "rejected_neutral": 2,
        "no_proposal": 1,
        "reverted": 0,
    }

    def run_cycle_best(self, current: dict) -> dict:
        """Try all PROPOSALS against `current`; return highest-severity outcome.

        Empirical basis: experiment 7b20bb94c08b (n=90 paired trials).
        try_all_pick_best promotes at 84.4% vs single_first 67.8%,
        delta +16.7pp, 95% bootstrap CI [+8.9pp, +24.4pp]. Verdict: SUPPORTED.
        """
        best = None
        best_rank = -1
        for key in PROPOSALS:
            result = self.run_cycle(key, dict(current))
            rank = self._SEVERITY_RANK.get(result.get("outcome", "unknown"), 0)
            if rank > best_rank:
                best_rank = rank
                best = result
        if best is None:
            return {
                "outcome": "no_proposal",
                "proposal_key": None,
                "reason": "no proposals defined",
            }
        return best


import functools as _functools

_TRANSFORM_PARAM = {
    "widen_stereo": (_widen_stereo, "amount"),
    "increase_gain": (_increase_gain, "amount"),
    "reduce_clipping": (_reduce_clipping, "amount"),
    "gain_db": (_set_gain_db, "gain_db"),
    "stereo_width": (_set_stereo_width, "stereo_width"),
    "limiter_ceiling_db": (_set_limiter_ceiling_db, "limiter_ceiling_db"),
    "fade_seconds": (_set_fade_seconds, "fade_seconds"),
}


def build_proposal(key: str, **overrides) -> ChangeProposal:
    """Return a new ChangeProposal with the transform's numeric param overridden.

    Does not mutate PROPOSALS. KeyError if key unknown; ValueError if an
    override key doesn't match the transform's param.
    """
    if key not in PROPOSALS:
        raise KeyError(key)
    fn, param = _TRANSFORM_PARAM[key]
    if any(k != param for k in overrides):
        raise ValueError(f"{key} only accepts `{param}`; got {list(overrides)}")
    return ChangeProposal(
        key=key,
        description=PROPOSALS[key].description,
        transform=_functools.partial(fn, **{param: overrides[param]}),
    )
