"""Tests for the RSI integration hook (TASK_019)."""
from __future__ import annotations

import json
from pathlib import Path

from barrot_agent.rsi import integration
from barrot_agent.rsi.budget import Budget
from barrot_agent.rsi.integration import maybe_run_rsi_cycle

BASELINE = {"rms_dbfs": -20.0, "clipping_count": 0}
CURRENT = {"rms_dbfs": -21.0, "clipping_count": 0}
LEDGER = Path(".barrot") / "mmi" / "execution_ledger.jsonl"


def _ledger_entries(workspace: Path) -> list[dict]:
    path = workspace / LEDGER
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_baseline_none_establishes_baseline(tmp_path):
    result = maybe_run_rsi_cycle(
        workspace=tmp_path, baseline=None, current=CURRENT,
        deficiency_key="increase_gain",
    )
    assert result["ran"] is True
    assert result["outcome"] == "baseline_established"
    assert result["proposal_key"] is None
    saved = json.loads((tmp_path / ".barrot" / "rsi" / "baseline.json").read_text())
    assert saved == CURRENT
    entries = _ledger_entries(tmp_path)
    assert len(entries) == 1
    assert entries[0]["event"] == "RSI_CYCLE"
    assert entries[0]["payload"]["outcome"] == "baseline_established"


def test_equal_baseline_is_no_change(tmp_path):
    result = maybe_run_rsi_cycle(
        workspace=tmp_path, baseline=dict(CURRENT), current=dict(CURRENT),
        deficiency_key="increase_gain",
    )
    assert result["ran"] is False
    assert result["outcome"] == "no_change"
    assert result["reason"] == "deterministic output, no variance"
    assert _ledger_entries(tmp_path) == []


def test_improved_without_approval_needs_approval(tmp_path):
    result = maybe_run_rsi_cycle(
        workspace=tmp_path, baseline=BASELINE, current=CURRENT,
        deficiency_key="increase_gain", approval_granted=False,
    )
    assert result["ran"] is True
    assert result["outcome"] == "needs_approval"
    assert result["proposal_key"] == "increase_gain"
    entries = _ledger_entries(tmp_path)
    assert len(entries) == 1
    assert entries[0]["payload"]["outcome"] == "needs_approval"


def test_improved_with_approval_is_promoted(tmp_path):
    result = maybe_run_rsi_cycle(
        workspace=tmp_path, baseline=BASELINE, current=CURRENT,
        deficiency_key="increase_gain", approval_granted=True,
    )
    assert result["outcome"] == "promoted"
    assert result["proposal_key"] == "increase_gain"
    entries = _ledger_entries(tmp_path)
    assert len(entries) == 1
    assert entries[0]["payload"]["outcome"] == "promoted"


def test_budget_exhaustion_is_returned_not_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(integration, "Budget", lambda: Budget(max_compute_units=0))
    result = maybe_run_rsi_cycle(
        workspace=tmp_path, baseline=BASELINE, current=CURRENT,
        deficiency_key="increase_gain",
    )
    assert result["ran"] is True
    assert result["outcome"] == "budget_exhausted"
    entries = _ledger_entries(tmp_path)
    assert len(entries) == 1
    assert entries[0]["payload"]["outcome"] == "budget_exhausted"


def test_ledger_failure_does_not_raise(tmp_path, monkeypatch):
    class BrokenLedger:
        def __init__(self, *args, **kwargs):
            pass

        def append(self, *args, **kwargs):
            raise RuntimeError("ledger chain broken")

    monkeypatch.setattr(integration, "MMILedger", BrokenLedger)
    result = maybe_run_rsi_cycle(
        workspace=tmp_path, baseline=BASELINE, current=CURRENT,
        deficiency_key="increase_gain",
    )
    assert result["ran"] is True
    assert result["outcome"] == "error"
    assert "ledger chain broken" in result["reason"]


def test_unknown_deficiency_returns_no_proposal(tmp_path):
    result = maybe_run_rsi_cycle(
        workspace=tmp_path, baseline=BASELINE, current=CURRENT,
        deficiency_key="boost_bass",
    )
    assert result["outcome"] == "no_proposal"
    assert result["proposal_key"] is None


def test_integration_does_not_import_pipeline_or_qc(tmp_path):
    source = Path(integration.__file__).read_text(encoding="utf-8")
    imports = [line for line in source.splitlines()
               if line.startswith(("import ", "from "))]
    assert imports
    for line in imports:
        assert "production_pipeline" not in line
        assert "production_qc" not in line


def test_autonomous_loop_references_hook_once():
    loop_path = (Path(__file__).resolve().parents[1]
                 / "barrot_agent" / "orchestration" / "autonomous_loop.py")
    source = loop_path.read_text(encoding="utf-8")
    assert source.count("maybe_run_rsi_cycle") == 1


def test_autonomous_hook_consumes_newest_build_qc(tmp_path):
    from barrot_agent.orchestration.autonomous_loop import BarrotAutonomousLoop

    build = tmp_path / "tracks" / "builds" / "build-1"
    build.mkdir(parents=True)
    (build / "qc_report.json").write_text(json.dumps(CURRENT), encoding="utf-8")
    baseline_path = tmp_path / ".barrot" / "rsi" / "baseline.json"
    baseline_path.parent.mkdir(parents=True)
    baseline_path.write_text(json.dumps(BASELINE), encoding="utf-8")
    loop = object.__new__(BarrotAutonomousLoop)
    loop.workspace = tmp_path
    loop._run_rsi_cycle_once()
    entries = _ledger_entries(tmp_path)
    assert len(entries) == 1
    assert entries[0]["payload"]["outcome"] == "needs_approval"
