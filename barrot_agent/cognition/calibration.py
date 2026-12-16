"""Calibration that learns from verified outcomes.

Fits a reliability map from stated confidence to observed frequency, then maps
new confidences through it. With no resolved outcomes the model is the identity
and reports itself as unfitted, so a caller cannot mistake it for calibrated.

Scoring reuses `barrot_agent.evolution.calibration_audit.audit` (Brier + ECE).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ..evolution.calibration_audit import audit


@dataclass(frozen=True)
class CalibrationModel:
    bins: int = 5
    alpha: float = 1.0
    table: tuple[float, ...] = ()
    base_rate: float | None = None
    fitted_on: int = 0

    @property
    def fitted(self) -> bool:
        return self.fitted_on > 0 and bool(self.table)

    def _index(self, confidence: float) -> int:
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        return min(int(confidence * self.bins), self.bins - 1)

    def predict(self, confidence: float) -> float:
        if not self.fitted:
            return confidence
        return self.table[self._index(confidence)]

    def fit(self, pairs: list[tuple[float, float]]) -> "CalibrationModel":
        """Fit on (confidence, outcome 0/1) pairs with Laplace smoothing."""
        valid = [(float(p), float(y)) for p, y in pairs]
        for confidence, outcome in valid:
            if not 0.0 <= confidence <= 1.0:
                raise ValueError("confidence must be in [0, 1]")
            if outcome not in (0.0, 1.0):
                raise ValueError("outcome must be 0 or 1")
        if not valid:
            return self

        hits = [0.0] * self.bins
        counts = [0] * self.bins
        for confidence, outcome in valid:
            index = self._index(confidence)
            counts[index] += 1
            hits[index] += outcome

        base = sum(hits) / len(valid)
        table = tuple(
            (hits[index] + self.alpha * base) / (counts[index] + self.alpha)
            for index in range(self.bins)
        )
        return CalibrationModel(
            bins=self.bins,
            alpha=self.alpha,
            table=table,
            base_rate=round(base, 6),
            fitted_on=len(valid),
        )

    def score(self, pairs: list[tuple[float, float]]) -> dict:
        records = [
            {"confidence": confidence, "outcome": outcome}
            for confidence, outcome in pairs
        ]
        result = audit(records, bins=self.bins)
        return {
            "resolvable": result.resolvable,
            "brier": result.brier,
            "ece": result.ece,
            "reason": result.reason,
        }

    def to_dict(self) -> dict:
        return {
            "bins": self.bins,
            "alpha": self.alpha,
            "table": list(self.table),
            "base_rate": self.base_rate,
            "fitted_on": self.fitted_on,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "CalibrationModel":
        return cls(
            bins=int(payload["bins"]),
            alpha=float(payload["alpha"]),
            table=tuple(float(value) for value in payload.get("table", [])),
            base_rate=payload.get("base_rate"),
            fitted_on=int(payload.get("fitted_on", 0)),
        )

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: str | Path) -> "CalibrationModel":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
