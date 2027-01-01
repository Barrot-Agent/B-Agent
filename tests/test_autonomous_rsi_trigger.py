"""TASK_021 — env gate test for RSI activation."""
import os
import pytest
from barrot_agent.rsi.integration import maybe_run_rsi_cycle


def _fake_qc():
    return {"rms_dbfs": -20.0, "peak_dbfs": -1.5, "phase_correlation": 0.83,
            "clipping_count": 0, "vocalist_ready": False,
            "duration_seconds": 80.0, "sr": 44100, "bit_depth": 24}


@pytest.mark.parametrize("val", ["1", "true", "yes", "TRUE", "Yes", "1 "])
def test_disabled_by_env(monkeypatch, tmp_path, val):
    monkeypatch.setenv("BARROT_RSI_DISABLED", val)
    r = maybe_run_rsi_cycle(
        workspace=tmp_path,
        baseline=None,
        current=_fake_qc(),
        deficiency_key="boost_3db",
        approval_granted=False,
    )
    assert r["ran"] is False
    assert r["outcome"] == "disabled"


@pytest.mark.parametrize("val", ["0", "false", "no", "", "  "])
def test_enabled_by_env(monkeypatch, tmp_path, val):
    monkeypatch.setenv("BARROT_RSI_DISABLED", val)
    r = maybe_run_rsi_cycle(
        workspace=tmp_path,
        baseline=None,
        current=_fake_qc(),
        deficiency_key="boost_3db",
        approval_granted=False,
    )
    # gate passes -> baseline should be established (or cycle attempted)
    assert r["ran"] is True or r["outcome"] != "disabled"


def test_no_env_var_enables(monkeypatch, tmp_path):
    monkeypatch.delenv("BARROT_RSI_DISABLED", raising=False)
    r = maybe_run_rsi_cycle(
        workspace=tmp_path,
        baseline=None,
        current=_fake_qc(),
        deficiency_key="boost_3db",
        approval_granted=False,
    )
    assert r["outcome"] != "disabled"


def test_disabled_returns_reason(monkeypatch, tmp_path):
    monkeypatch.setenv("BARROT_RSI_DISABLED", "1")
    r = maybe_run_rsi_cycle(
        workspace=tmp_path,
        baseline=None,
        current=_fake_qc(),
        deficiency_key="boost_3db",
        approval_granted=False,
    )
    assert "BARROT_RSI_DISABLED" in r.get("reason", "")


def test_disabled_never_writes_baseline(monkeypatch, tmp_path):
    monkeypatch.setenv("BARROT_RSI_DISABLED", "1")
    maybe_run_rsi_cycle(
        workspace=tmp_path,
        baseline=None,
        current=_fake_qc(),
        deficiency_key="boost_3db",
        approval_granted=False,
    )
    assert not (tmp_path / ".barrot" / "rsi" / "baseline.json").exists()
