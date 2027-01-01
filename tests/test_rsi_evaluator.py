"""Tests for the independent RSI evaluator (TASK_017)."""
from __future__ import annotations

from pathlib import Path

import pytest

from barrot_agent.rsi.evaluator import evaluate

EVALUATOR_SOURCE = Path(__file__).resolve().parents[1] / "barrot_agent" / "rsi" / "evaluator.py"


def test_ready_false_to_true_is_improved():
    result = evaluate({"vocalist_ready": False}, {"vocalist_ready": True})
    assert result["outcome"] == "improved"
    assert isinstance(result["deltas"], dict)


def test_ready_true_to_false_is_regressed():
    result = evaluate({"vocalist_ready": True}, {"vocalist_ready": False})
    assert result["outcome"] == "regressed"


def test_new_clipping_is_regressed():
    result = evaluate({"clipping_count": 0}, {"clipping_count": 3})
    assert result["outcome"] == "regressed"
    assert result["deltas"]["clipping_count"] == 3


def test_rms_toward_target_is_improved():
    result = evaluate({"rms_dbfs": -20.0}, {"rms_dbfs": -17.0})
    assert result["outcome"] == "improved"
    assert result["deltas"]["rms_dbfs"] == pytest.approx(3.0)


def test_phase_toward_target_is_improved():
    result = evaluate({"phase_correlation": 0.40}, {"phase_correlation": 0.70})
    assert result["outcome"] == "improved"
    assert result["deltas"]["phase_correlation"] == pytest.approx(0.30)


def test_no_change_is_neutral():
    baseline = {"rms_dbfs": -16.0, "phase_correlation": 0.65, "clipping_count": 0}
    result = evaluate(baseline, dict(baseline))
    assert result["outcome"] == "neutral"
    assert result["deltas"] == {"rms_dbfs": 0.0, "phase_correlation": 0.0, "clipping_count": 0.0}


def test_missing_metrics_cannot_claim_improvement():
    result = evaluate({}, {"rms_dbfs": -16.0, "vocalist_ready": True})
    assert result["outcome"] == "neutral"
    assert result["deltas"] == {}


def test_unknown_mission_fails_closed():
    with pytest.raises(ValueError):
        evaluate({}, {}, mission="video")


def test_evaluator_imports_only_stdlib_and_rsi():
    source = EVALUATOR_SOURCE.read_text(encoding="utf-8")
    import_lines = [line for line in source.splitlines()
                    if line.startswith(("import ", "from "))]
    assert import_lines
    for line in import_lines:
        assert "production" not in line
        assert "proposer" not in line
    allowed = {"import math", "from __future__ import annotations"}
    assert all(line in allowed or line.startswith("from barrot_agent.rsi.budget import ")
               for line in import_lines), import_lines
