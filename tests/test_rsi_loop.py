"""Tests for the bounded RSI loop machinery (TASK_018)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget, BudgetExhausted
from barrot_agent.rsi.loop import PROPOSALS, RSILoop

LOOP_SOURCE = Path(__file__).resolve().parents[1] / "barrot_agent" / "rsi" / "loop.py"
LEDGER_FILE = "execution_ledger.jsonl"


def test_increase_gain_is_fixed_and_does_not_mutate_input():
    current = {"rms_dbfs": -21.0}
    proposed = PROPOSALS["increase_gain"].transform(current)
    assert proposed["rms_dbfs"] == pytest.approx(-18.0)
    assert current == {"rms_dbfs": -21.0}


def test_widen_stereo_and_reduce_clipping_transforms():
    widened = PROPOSALS["widen_stereo"].transform({"phase_correlation": 0.90})
    assert widened["phase_correlation"] == pytest.approx(0.75)
    reduced = PROPOSALS["reduce_clipping"].transform({"clipping_count": 4})
    assert reduced["clipping_count"] == 0


def test_improved_with_approval_is_promoted():
    ledger = []
    loop = RSILoop({"rms_dbfs": -20.0}, Budget(), ledger, approval_granted=True)
    result = loop.run_cycle("increase_gain", {"rms_dbfs": -21.0})
    assert result["outcome"] == "promoted"
    assert result["proposal_key"] == "increase_gain"
    assert result["verdict"]["outcome"] == "improved"


def test_improved_without_approval_needs_approval():
    ledger = []
    loop = RSILoop({"rms_dbfs": -20.0}, Budget(), ledger, approval_granted=False)
    result = loop.run_cycle("increase_gain", {"rms_dbfs": -21.0})
    assert result["outcome"] == "needs_approval"


def test_regression_is_reverted_and_never_promoted():
    ledger = []
    baseline = {"rms_dbfs": -20.0, "clipping_count": 0}
    current = {"rms_dbfs": -21.0, "clipping_count": 5}
    loop = RSILoop(baseline, Budget(), ledger, approval_granted=True)
    result = loop.run_cycle("increase_gain", current)
    assert result["verdict"]["outcome"] == "regressed"
    assert result["outcome"] == "reverted"
    assert all(entry["outcome"] != "promoted" for entry in ledger)


def test_neutral_is_rejected():
    ledger = []
    loop = RSILoop({"clipping_count": 0}, Budget(), ledger, approval_granted=True)
    result = loop.run_cycle("reduce_clipping", {"clipping_count": 0})
    assert result["outcome"] == "rejected_neutral"


def test_unknown_deficiency_returns_no_proposal():
    ledger = []
    loop = RSILoop({"rms_dbfs": -20.0}, Budget(), ledger, approval_granted=True)
    result = loop.run_cycle("boost_bass", {"rms_dbfs": -21.0})
    assert result == {"outcome": "no_proposal"}
    assert ledger == []


def test_budget_exhaustion_records_attempt_then_raises():
    ledger = []
    budget = Budget(max_compute_units=0)
    loop = RSILoop({"rms_dbfs": -20.0}, budget, ledger, approval_granted=True)
    with pytest.raises(BudgetExhausted):
        loop.run_cycle("increase_gain", {"rms_dbfs": -21.0})
    assert len(ledger) == 1
    assert ledger[0]["event"] == "RSI_CYCLE_LOOP"
    assert ledger[0]["outcome"] == "budget_exhausted"
    assert ledger[0]["proposal_key"] == "increase_gain"
    assert ledger[0]["deltas"] == {}
    assert budget.tokens_used == 0


def test_full_cycle_appends_exactly_one_complete_entry():
    ledger = []
    loop = RSILoop({"rms_dbfs": -20.0}, Budget(), ledger, approval_granted=True)
    result = loop.run_cycle("increase_gain", {"rms_dbfs": -21.0})
    assert len(ledger) == 1
    entry = ledger[0]
    assert set(entry) == {"event", "outcome", "proposal_key", "deltas"}
    assert entry["event"] == "RSI_CYCLE_LOOP"
    assert entry["outcome"] == result["outcome"] == "promoted"
    assert entry["proposal_key"] == "increase_gain"
    assert entry["deltas"] == result["deltas"]


def test_charge_budget_wraps_budget_charges():
    budget = Budget()
    loop = RSILoop({}, budget, [])
    loop.charge_budget(tokens=7, compute=2)
    assert (budget.tokens_used, budget.compute_units_used) == (7, 2)


def test_real_mmi_ledger_integration(tmp_path):
    ledger = MMILedger(tmp_path / LEDGER_FILE)
    loop = RSILoop({"rms_dbfs": -20.0}, Budget(), ledger, approval_granted=True)
    result = loop.run_cycle("increase_gain", {"rms_dbfs": -21.0})
    assert result["outcome"] == "promoted"
    assert ledger.verify()
    records = [json.loads(line) for line in
               (tmp_path / LEDGER_FILE).read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    assert records[0]["event"] == "RSI_CYCLE_LOOP"
    assert records[0]["payload"]["outcome"] == "promoted"
    assert records[0]["payload"]["proposal_key"] == "increase_gain"
    assert records[0]["payload"]["deltas"] == result["deltas"]


def test_loop_does_not_import_pipeline_modules():
    source = LOOP_SOURCE.read_text(encoding="utf-8")
    import_lines = [line for line in source.splitlines()
                    if line.startswith(("import ", "from "))]
    assert import_lines
    for line in import_lines:
        for forbidden in ("production_pipeline", "production_qc", "mix_master"):
            assert forbidden not in line
    allowed = {
        "from __future__ import annotations",
        "from dataclasses import dataclass",
        "from typing import Callable",
        "import functools as _functools",
        "from barrot_agent.rsi.budget import Budget, BudgetExhausted",
        "from barrot_agent.rsi.evaluator import evaluate",
    }
    assert set(import_lines) <= allowed, import_lines
