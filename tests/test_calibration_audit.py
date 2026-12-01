"""Tests for the E0 calibration instrument (CAC-001)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from barrot_agent.evolution.calibration_audit import (
    CalibrationError,
    audit,
    audit_file,
)


def test_unresolved_records_refuse_a_score():
    records = [
        {"confidence": 0.6, "outcome": None},
        {"confidence": 0.9, "outcome": None},
    ]
    result = audit(records)
    assert result.total == 2
    assert result.resolvable == 0
    assert result.brier is None
    assert result.ece is None
    assert "no resolved outcomes" in result.reason
    assert result.bins == ()


def test_empty_store_refuses_a_score():
    result = audit([])
    assert result.total == 0
    assert result.resolvable == 0
    assert result.brier is None


def test_perfect_predictions_score_zero():
    records = [
        {"confidence": 1.0, "outcome": True},
        {"confidence": 0.0, "outcome": False},
        {"confidence": 1.0, "outcome": 1},
        {"confidence": 0.0, "outcome": "failure"},
    ]
    result = audit(records)
    assert result.resolvable == 4
    assert result.brier == pytest.approx(0.0)
    assert result.ece == pytest.approx(0.0)


def test_brier_matches_the_hand_computed_value():
    records = [
        {"confidence": 0.8, "outcome": True},   # 0.04
        {"confidence": 0.8, "outcome": False},  # 0.64
        {"confidence": 0.2, "outcome": True},   # 0.64
        {"confidence": 0.2, "outcome": False},  # 0.04
    ]
    result = audit(records, bins=2)
    assert result.brier == pytest.approx((0.04 + 0.64 + 0.64 + 0.04) / 4)
    assert result.resolvable == 4


def test_ece_matches_the_hand_computed_value():
    records = [
        {"confidence": 0.9, "outcome": True},
        {"confidence": 0.9, "outcome": True},
        {"confidence": 0.1, "outcome": True},
        {"confidence": 0.1, "outcome": False},
    ]
    result = audit(records, bins=2)
    # bin [0.8,1.0): mean conf 0.9, accuracy 1.0, weight 0.5 -> 0.05
    # bin [0.0,0.2): mean conf 0.1, accuracy 0.5, weight 0.5 -> 0.20
    assert result.ece == pytest.approx(0.25)
    assert [row["count"] for row in result.bins] == [2, 2]


def test_confidence_outside_the_unit_interval_is_rejected():
    with pytest.raises(CalibrationError, match="outside"):
        audit([{"confidence": 1.4, "outcome": True}])


def test_unknown_outcome_label_is_rejected():
    with pytest.raises(CalibrationError, match="unrecognised outcome"):
        audit([{"confidence": 0.5, "outcome": "maybe"}])


def test_audit_file_reads_a_store(tmp_path: Path):
    path = tmp_path / "store.json"
    path.write_text(json.dumps([{"confidence": 0.75, "outcome": True}]), encoding="utf-8")
    result = audit_file(path)
    assert result.total == 1
    assert result.resolvable == 1
    assert result.brier == pytest.approx(0.0625)


def test_missing_store_is_rejected(tmp_path: Path):
    with pytest.raises(CalibrationError, match="does not exist"):
        audit_file(tmp_path / "absent.json")


def test_live_store_is_audited_without_imputation():
    """The shipped store has no resolved outcomes; the instrument must say so."""
    root = Path(__file__).resolve().parents[1]
    live = root / "data" / "evolution" / "confidence_calibration.json"
    if not live.is_file():
        pytest.skip("confidence store is not present")
    result = audit_file(live)
    assert result.total > 0
    assert result.resolvable == 0
    assert result.brier is None
