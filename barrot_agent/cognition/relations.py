"""Cross-domain relationship discovery with superficial-correlation guards.

A relation is only reported as holding when it survives four checks: enough
independent support, non-constant series on both sides, the same sign in both
halves of the sample, and no single observation that carries the result.

Any relation failing a check is returned with `holds=False` and a reason. The
negative result is kept, not discarded.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Observation:
    subject: str
    domain: str
    key: str
    value: float
    source: str

    def __post_init__(self) -> None:
        if not self.subject.strip() or not self.domain.strip() or not self.key.strip():
            raise ValueError("subject, domain, and key are required")
        if not self.source.strip():
            raise ValueError("source is required")
        if not math.isfinite(float(self.value)):
            raise ValueError("value must be finite")

    @property
    def evidence_id(self) -> str:
        payload = f"{self.subject}|{self.domain}|{self.key}|{self.value}|{self.source}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class Relation:
    key: str
    left: str
    right: str
    support: int
    coefficient: float
    consistency: float
    split_half_sign: tuple[float, float] | None
    holds: bool
    reason: str
    evidence_ids: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)


def _pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return 0.0
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    dx = [x - mean_x for x in xs]
    dy = [y - mean_y for y in ys]
    denom = math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))
    if denom <= 0.0:
        return 0.0
    return sum(a * b for a, b in zip(dx, dy)) / denom


def _spread(values: list[float]) -> bool:
    return len(set(values)) > 1


def _consistency(xs: list[float], ys: list[float], sign: float) -> float:
    if sign == 0.0:
        return 0.0
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    agree = sum(
        1 for x, y in zip(xs, ys)
        if math.copysign(1.0, (x - mean_x) * (y - mean_y)) == math.copysign(1.0, sign)
    )
    return agree / len(xs)


def _aligned(observations: list[Observation], key: str, left: str, right: str):
    by_subject: dict[str, dict[str, Observation]] = {}
    for item in observations:
        if item.key != key:
            continue
        by_subject.setdefault(item.subject, {})[item.domain] = item
    pairs = [
        (subject, found[left], found[right])
        for subject, found in by_subject.items()
        if left in found and right in found
    ]
    pairs.sort(key=lambda item: item[0])
    return pairs


def discover(
    observations: list[Observation],
    *,
    min_support: int = 6,
    min_consistency: float = 0.8,
    min_abs_coefficient: float = 0.5,
    max_single_point_delta: float = 0.30,
) -> list[Relation]:
    """Compare every domain pair that shares a key; keep the negative results."""
    keys = sorted({item.key for item in observations})
    domains = sorted({item.domain for item in observations})
    relations: list[Relation] = []

    for key in keys:
        for index, left in enumerate(domains):
            for right in domains[index + 1:]:
                pairs = _aligned(observations, key, left, right)
                support = len(pairs)
                evidence = tuple(
                    sorted({point.evidence_id for _, a, b in pairs for point in (a, b)})
                )
                xs = [a.value for _, a, _ in pairs]
                ys = [b.value for _, _, b in pairs]

                if support < min_support:
                    relations.append(Relation(key, left, right, support, 0.0, 0.0, None,
                                              False, "insufficient support", evidence))
                    continue
                if not _spread(xs) or not _spread(ys):
                    relations.append(Relation(key, left, right, support, 0.0, 0.0, None,
                                              False, "constant series", evidence))
                    continue

                coefficient = _pearson(xs, ys)
                consistency = _consistency(xs, ys, coefficient)
                half = support // 2
                first = _pearson(xs[:half], ys[:half]) if half >= 2 else 0.0
                second = _pearson(xs[half:], ys[half:]) if support - half >= 2 else 0.0

                if abs(coefficient) < min_abs_coefficient:
                    reason = "weak coefficient"
                elif consistency < min_consistency:
                    reason = "inconsistent direction"
                elif math.copysign(1.0, first) != math.copysign(1.0, second):
                    reason = "split-half sign flip"
                else:
                    reason = ""
                    deltas = []
                    for drop in range(support):
                        reduced_x = xs[:drop] + xs[drop + 1:]
                        reduced_y = ys[:drop] + ys[drop + 1:]
                        deltas.append(abs(_pearson(reduced_x, reduced_y) - coefficient))
                    if deltas and max(deltas) > max_single_point_delta:
                        reason = "single-point dependence"

                relations.append(Relation(
                    key=key,
                    left=left,
                    right=right,
                    support=support,
                    coefficient=round(coefficient, 4),
                    consistency=round(consistency, 4),
                    split_half_sign=(round(first, 4), round(second, 4)),
                    holds=not reason,
                    reason=reason,
                    evidence_ids=evidence,
                ))
    return relations


def holding(relations: list[Relation]) -> list[Relation]:
    return [relation for relation in relations if relation.holds]
