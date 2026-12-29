"""Deterministic, evidence-bounded pattern analysis.

These routines report observable numeric structure only. They do not infer
causation, semantic meaning, calibrated probabilities, or emergent phenomena.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from itertools import combinations
from typing import Any


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def identify_sequences(data: Sequence[Any], reasoning_depth: int = 2) -> list[dict[str, Any]]:
    """Find maximal monotonic runs in a sequence of finite numeric scalars."""
    values = [_number(item) for item in data]
    results: list[dict[str, Any]] = []
    start = 0
    direction = 0
    for index in range(1, len(values)):
        left, right = values[index - 1], values[index]
        step = 0 if left is None or right is None else (1 if right > left else -1 if right < left else 0)
        if step == 0 or (direction and step != direction):
            if direction and index - start >= 3:
                results.append({
                    "start_index": start,
                    "end_index": index - 1,
                    "direction": "increasing" if direction > 0 else "decreasing",
                    "values": [values[pos] for pos in range(start, index)],
                })
            start = index - 1 if step else index
            direction = step
        elif not direction:
            direction = step
    if direction and len(values) - start >= 3:
        results.append({
            "start_index": start,
            "end_index": len(values) - 1,
            "direction": "increasing" if direction > 0 else "decreasing",
            "values": [values[pos] for pos in range(start, len(values))],
        })
    return results


def identify_correlations(data: Sequence[Any], reasoning_depth: int = 3) -> list[dict[str, Any]]:
    """Compute Pearson correlations for numeric columns in mapping rows."""
    columns: dict[str, dict[int, float]] = {}
    for row_index, row in enumerate(data):
        if not isinstance(row, Mapping):
            continue
        for key, value in row.items():
            number = _number(value)
            if number is not None:
                columns.setdefault(str(key), {})[row_index] = number
    results = []
    for left_name, right_name in combinations(sorted(columns), 2):
        shared_indices = sorted(set(columns[left_name]) & set(columns[right_name]))
        if len(shared_indices) < 3:
            continue
        left = [columns[left_name][index] for index in shared_indices]
        right = [columns[right_name][index] for index in shared_indices]
        mean_left, mean_right = sum(left) / len(left), sum(right) / len(right)
        centered_left = [value - mean_left for value in left]
        centered_right = [value - mean_right for value in right]
        denominator = math.sqrt(
            sum(value * value for value in centered_left)
            * sum(value * value for value in centered_right)
        )
        if denominator == 0:
            continue
        coefficient = sum(a * b for a, b in zip(centered_left, centered_right)) / denominator
        results.append({
            "left": left_name,
            "right": right_name,
            "pearson_r": max(-1.0, min(1.0, coefficient)),
            "sample_size": len(left),
            "row_indices": shared_indices,
            "interpretation": "association_only; not_causation",
        })
    return results


def identify_anomalies(data: Sequence[Any], reasoning_depth: int = 2) -> list[dict[str, Any]]:
    """Flag Tukey 1.5-IQR outliers in scalar data or numeric mapping columns."""
    columns: dict[str, list[tuple[int, float]]] = {}
    for index, row in enumerate(data):
        if isinstance(row, Mapping):
            for key, value in row.items():
                number = _number(value)
                if number is not None:
                    columns.setdefault(str(key), []).append((index, number))
        else:
            number = _number(row)
            if number is not None:
                columns.setdefault("value", []).append((index, number))
    results = []
    for name, indexed in sorted(columns.items()):
        ordered = sorted(value for _, value in indexed)
        if len(ordered) < 4:
            continue
        def quantile(values: list[float], probability: float) -> float:
            # Linear interpolation at (n - 1) * p. This keeps quartiles
            # deterministic for odd and even sample sizes and matches the
            # documented test convention for small samples.
            position = (len(values) - 1) * probability
            lower = math.floor(position)
            upper = math.ceil(position)
            if lower == upper:
                return values[lower]
            weight = position - lower
            return values[lower] * (1.0 - weight) + values[upper] * weight

        q1, q3 = quantile(ordered, 0.25), quantile(ordered, 0.75)
        spread = q3 - q1
        low, high = q1 - 1.5 * spread, q3 + 1.5 * spread
        for index, value in indexed:
            if value < low or value > high:
                results.append({
                    "column": name,
                    "index": index,
                    "value": value,
                    "lower_fence": low,
                    "upper_fence": high,
                    "method": "Tukey 1.5*IQR",
                    "interpretation": "statistical_outlier_candidate; investigate_context",
                })
    return results


def pattern_report(data: Sequence[Any], reasoning_depth: int = 2) -> dict[str, Any]:
    """Return observable patterns and explicit limits; never fabricate confidence."""
    if isinstance(data, (str, bytes)) or not isinstance(data, Sequence):
        raise TypeError("data must be a non-string sequence")
    return {
        "data_points_analyzed": len(data),
        "patterns": {
            "sequences": identify_sequences(data),
            "correlations": identify_correlations(data),
            "anomalies": identify_anomalies(data),
            "emergent_properties": {
                "status": "not_assessed",
                "reason": "No validated operational definition is configured.",
                "candidates": [],
            },
        },
        "confidence": None,
        "confidence_semantics": "No calibrated confidence model is configured; no probability is asserted.",
        "methods": {
            "sequences": "maximal monotonic runs of at least three finite numeric values",
            "correlations": "Pearson r over aligned numeric mapping columns (n >= 3)",
            "anomalies": "Tukey 1.5*IQR fences (n >= 4)",
        },
        "limitations": [
            "Patterns describe supplied observations only.",
            "Correlation does not establish causation.",
            "Outlier flags require contextual investigation.",
            "Emergent properties are not inferred.",
        ],
    }
