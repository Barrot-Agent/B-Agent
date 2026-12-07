"""Independent evaluator for one RSI cycle.

The scorer is deliberately separate from the pipeline and the proposer: it
imports no production, QC, or proposal code. Standard library only.
"""
from __future__ import annotations

import math

__all__ = ["evaluate"]

_AUDIO_METRICS = (
    "rms_dbfs", "peak_dbfs", "phase_correlation", "clipping_count", "duration_seconds",
)
_RMS_TARGET, _RMS_TOLERANCE = -16.0, 0.5
_PHASE_TARGET, _PHASE_TOLERANCE = 0.65, 0.05


def _numeric(value: object) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _deltas(baseline: dict, current: dict) -> dict:
    deltas = {}
    for key in _AUDIO_METRICS:
        before, after = baseline.get(key), current.get(key)
        if _numeric(before) and _numeric(after):
            deltas[key] = round(float(after) - float(before), 4)
    return deltas


def _moved_toward(before: float, after: float, target: float, margin: float) -> bool:
    return abs(after - target) < abs(before - target) - margin


def evaluate(baseline: dict, current: dict, *, mission: str = "audio") -> dict:
    """Return {outcome: 'improved'|'regressed'|'neutral', deltas, reason}.

    ``deltas`` holds numeric current-minus-baseline differences. A metric that
    is absent or non-numeric on either side is never scored as a change.
    """
    if mission != "audio":
        raise ValueError(f"no evaluator for mission {mission!r}")
    if not isinstance(baseline, dict) or not isinstance(current, dict):
        raise TypeError("baseline and current must be mappings")

    deltas = _deltas(baseline, current)

    if "vocalist_ready" in baseline and "vocalist_ready" in current:
        before, after = bool(baseline["vocalist_ready"]), bool(current["vocalist_ready"])
        if not before and after:
            return {"outcome": "improved", "deltas": deltas,
                    "reason": "vocalist_ready False→True"}
        if before and not after:
            return {"outcome": "regressed", "deltas": deltas,
                    "reason": "vocalist_ready True→False"}

    if _numeric(baseline.get("clipping_count")) and _numeric(current.get("clipping_count")):
        if current["clipping_count"] > baseline["clipping_count"]:
            return {"outcome": "regressed", "deltas": deltas,
                    "reason": "clipping_count increased"}

    if _numeric(baseline.get("rms_dbfs")) and _numeric(current.get("rms_dbfs")):
        if _moved_toward(baseline["rms_dbfs"], current["rms_dbfs"],
                         _RMS_TARGET, _RMS_TOLERANCE):
            return {"outcome": "improved", "deltas": deltas,
                    "reason": "rms_dbfs moved toward -16.0 dBFS"}

    base_phase, cur_phase = baseline.get("phase_correlation"), current.get("phase_correlation")
    if _numeric(base_phase) and _numeric(cur_phase):
        if _moved_toward(base_phase, cur_phase, _PHASE_TARGET, _PHASE_TOLERANCE):
            return {"outcome": "improved", "deltas": deltas,
                    "reason": "phase_correlation moved toward 0.65"}

    return {"outcome": "neutral", "deltas": deltas, "reason": "no meaningful change"}
