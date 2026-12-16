"""Tests for the recurring RSI cycle entry point."""
import json

import pytest

from barrot_agent.rsi import integration
from barrot_agent.rsi.integration import run_recurring_cycle


def test_run_recurring_cycle_returns_expected_shape(tmp_path):
    result = run_recurring_cycle(workspace=tmp_path, n_trials=2)
    for key in (
        "status",
        "hypothesis_source",
        "hypothesis",
        "verdict",
        "delta_promote",
        "ci95",
    ):
        assert key in result
    assert result["status"] == "ok"
    assert result["hypothesis_source"] in {"failure_analysis", "mutation"}
    assert result["hypothesis"]
    assert result["verdict"] in {"SUPPORTED", "REJECTED", "INCONCLUSIVE"}
    assert result["n_trials"] == 2


def test_run_recurring_cycle_appends_existing_results(tmp_path):
    exp = tmp_path / ".barrot" / "experiment_rsi_selection"
    exp.mkdir(parents=True)
    prior = {
        "n": 3,
        "single_first": ["promoted", "rejected_neutral", "promoted"],
        "try_all_pick_best": ["promoted", "promoted", "promoted"],
        "delta_promote": 0.0,
        "ci95": [0.0, 0.0],
    }
    (exp / "results.json").write_text(json.dumps(prior))

    result = run_recurring_cycle(workspace=tmp_path, n_trials=2)

    saved = json.loads((exp / "results.json").read_text())
    assert saved["n"] == 5
    assert saved["single_first"][:3] == prior["single_first"]
    assert saved["try_all_pick_best"][:3] == prior["try_all_pick_best"]
    assert len(saved["single_first"]) == 5
    assert result["n_trials"] == 5


def test_run_recurring_cycle_logs_proposal(tmp_path):
    run_recurring_cycle(workspace=tmp_path, n_trials=1)
    ledger = tmp_path / ".barrot" / "mmi" / "execution_ledger.jsonl"
    assert ledger.exists()
    events = [
        json.loads(line)["event"]
        for line in ledger.read_text().splitlines()
        if line.strip()
    ]
    assert "EXPERIMENT_PROPOSED" in events


def test_run_recurring_cycle_is_deterministic(tmp_path):
    first = run_recurring_cycle(workspace=tmp_path / "a", n_trials=2)
    second = run_recurring_cycle(workspace=tmp_path / "b", n_trials=2)
    assert first["delta_promote"] == second["delta_promote"]
    assert first["ci95"] == second["ci95"]
    assert first["verdict"] == second["verdict"]
    assert first["hypothesis"] == second["hypothesis"]


def test_run_recurring_cycle_rejects_invalid_n_trials(tmp_path):
    with pytest.raises(ValueError):
        run_recurring_cycle(workspace=tmp_path, n_trials=0)
    with pytest.raises(ValueError):
        run_recurring_cycle(workspace=tmp_path, n_trials=True)


def test_verdict_thresholds():
    assert integration._verdict(0.01, 0.2) == "SUPPORTED"
    assert integration._verdict(-0.2, -0.01) == "REJECTED"
    assert integration._verdict(-0.01, 0.01) == "INCONCLUSIVE"
