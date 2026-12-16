"""E0 — calibration instrument for stored confidence records.

Answers one question before any consciousness-mechanism experiment can be
scored: can Barrot measure its own calibration at all? A record is resolvable
only when it carries both a confidence and a realised outcome. Unresolvable
records are counted, never imputed.

Scoring is Brier score and expected calibration error over equal-width bins.
This is a measurement instrument, not an artistic or epistemic verdict.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_STORE = Path("data") / "evolution" / "confidence_calibration.json"


class CalibrationError(ValueError):
    """The store is malformed and cannot be audited."""


@dataclass(frozen=True)
class CalibrationAudit:
    total: int
    resolvable: int
    brier: float | None
    ece: float | None
    bins: tuple[dict, ...] = field(default_factory=tuple)
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _confidence(value) -> float:
    if isinstance(value, bool):
        raise CalibrationError("confidence must be a number, not a bool")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CalibrationError(f"confidence is not numeric: {value!r}") from exc
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise CalibrationError(f"confidence outside [0, 1]: {value!r}")
    return number


def _outcome(value) -> float | None:
    """Map a realised outcome to 1.0 / 0.0, or None when unresolved."""
    if value is None:
        return None
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value in (0, 1):
            return float(value)
        raise CalibrationError(f"numeric outcome must be 0 or 1: {value!r}")
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "success", "succeeded", "correct", "hit", "yes"):
            return 1.0
        if text in ("false", "failure", "failed", "incorrect", "miss", "no"):
            return 0.0
    raise CalibrationError(f"unrecognised outcome: {value!r}")


def audit(records: list[dict], *, bins: int = 10) -> CalibrationAudit:
    """Score every resolvable record; refuse to report a score when none resolve."""
    if bins < 1:
        raise CalibrationError("bins must be at least 1")
    if not isinstance(records, list):
        raise CalibrationError("records must be a list")

    pairs: list[tuple[float, float]] = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise CalibrationError(f"record {index} is not an object")
        value = _outcome(record.get("outcome"))
        if value is None:
            continue
        pairs.append((_confidence(record.get("confidence")), value))

    if not pairs:
        return CalibrationAudit(
            total=len(records), resolvable=0, brier=None, ece=None, bins=(),
            reason="no resolved outcomes: nothing can be scored",
        )

    brier = sum((p - y) ** 2 for p, y in pairs) / len(pairs)
    width = 1.0 / bins
    table: list[dict] = []
    ece = 0.0
    for index in range(bins):
        low = index * width
        high = 1.0 if index == bins - 1 else (index + 1) * width
        members = [(p, y) for p, y in pairs if low <= p < high or (index == bins - 1 and p == 1.0)]
        if not members:
            continue
        mean_conf = sum(p for p, _ in members) / len(members)
        accuracy = sum(y for _, y in members) / len(members)
        weight = len(members) / len(pairs)
        ece += weight * abs(accuracy - mean_conf)
        table.append({
            "low": round(low, 4),
            "high": round(high, 4),
            "count": len(members),
            "mean_confidence": round(mean_conf, 4),
            "accuracy": round(accuracy, 4),
        })

    return CalibrationAudit(
        total=len(records),
        resolvable=len(pairs),
        brier=round(brier, 6),
        ece=round(ece, 6),
        bins=tuple(table),
    )


def audit_file(path: str | Path | None = None, *, bins: int = 10) -> CalibrationAudit:
    """Load a JSON confidence store and audit it."""
    source = Path(path) if path is not None else DEFAULT_STORE
    if not source.is_file():
        raise CalibrationError(f"confidence store does not exist: {source}")
    try:
        records = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CalibrationError(f"confidence store is not readable JSON: {exc}") from exc
    return audit(records, bins=bins)


if __name__ == "__main__":
    result = audit_file()
    print(json.dumps(result.to_dict(), indent=2))
