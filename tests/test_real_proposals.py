"""Tests for real audio proposals (TASK_020)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np  # noqa
import pytest

from barrot_agent.creative import production_pipeline
from barrot_agent.creative.mix_master import mix_and_master
from barrot_agent.rsi import loop as loop_module
from barrot_agent.rsi.budget import Budget
from barrot_agent.rsi.loop import RSILoop
from barrot_agent.rsi.real_proposals import REAL_PROPOSALS, propose_gain_offset

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "briefs" / "darkchild_fm_95.json"
QC_KEYS = {"rms_dbfs", "peak_dbfs", "phase_correlation", "clipping_count"}
GOOD_QC = {"rms_dbfs": -13.0, "peak_dbfs": -1.0,
           "phase_correlation": 0.7, "clipping_count": 0}


def _stems(sr: int = 8000):
    t = np.arange(sr, dtype=np.float32) / sr
    return {"kick": 0.3 * np.sin(2 * np.pi * 60 * t),
            "keys": 0.15 * np.sin(2 * np.pi * 440 * t)}, sr


def _rms(signal) -> float:
    data = np.asarray(signal, dtype=np.float64)
    return float(20 * np.log10(np.sqrt(np.mean(data ** 2)) + 1e-12))


def _stub_pipeline(monkeypatch, qc=None):
    calls = []
    payload = dict(GOOD_QC if qc is None else qc)

    def produce(brief_path, output_dir, *, gain_offset_db=0.0):
        calls.append((Path(brief_path), Path(output_dir), gain_offset_db))
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "qc_report.json").write_text(json.dumps(payload), encoding="utf-8")
        return payload

    monkeypatch.setattr(production_pipeline, "produce", produce)
    return calls


def _loop(tmp_path, baseline, *, approval=True, ledger=None):
    return RSILoop(baseline, Budget(), [] if ledger is None else ledger,
                   approval_granted=approval,
                   proposals_override=REAL_PROPOSALS,
                   brief_path=tmp_path / "brief.json", workspace=tmp_path)


def test_zero_offset_keeps_current_mix_chain_byte_identical():
    stems, sr = _stems()
    base, _ = mix_and_master(stems, sr=sr)
    zero, _ = mix_and_master(stems, sr=sr, gain_offset_db=0.0)
    assert hashlib.sha256(base.tobytes()).hexdigest() == \
        hashlib.sha256(zero.tobytes()).hexdigest()


def test_positive_offset_raises_rms():
    stems, sr = _stems()
    base, _ = mix_and_master(stems, sr=sr)
    boosted, _ = mix_and_master(stems, sr=sr, gain_offset_db=3.0)
    assert _rms(boosted) - _rms(base) == pytest.approx(3.0, abs=0.1)


def test_negative_offset_lowers_rms():
    stems, sr = _stems()
    base, _ = mix_and_master(stems, sr=sr)
    cut, _ = mix_and_master(stems, sr=sr, gain_offset_db=-3.0)
    assert _rms(cut) - _rms(base) == pytest.approx(-3.0, abs=0.1)


def test_propose_gain_offset_returns_qc_report(tmp_path, monkeypatch):
    calls = _stub_pipeline(monkeypatch)
    qc = propose_gain_offset({"rms_dbfs": -16.0}, 3.0,
                             tmp_path / "brief.json", tmp_path)
    assert QC_KEYS <= set(qc)
    assert len(calls) == 1
    brief, out, offset = calls[0]
    assert brief == tmp_path / "brief.json"
    assert out.parent == tmp_path / "tracks" / "builds"
    assert offset == 3.0
    assert out.is_dir()


def test_real_proposals_override_runs_a_cycle(tmp_path, monkeypatch):
    _stub_pipeline(monkeypatch)
    ledger = []
    loop = _loop(tmp_path, {"rms_dbfs": -21.0, "clipping_count": 0},
                 ledger=ledger)
    current = {"rms_dbfs": -21.0, "clipping_count": 0}
    result = loop.run_cycle("boost_3db", current)
    assert result["outcome"] == "promoted"
    assert result["proposal_key"] == "boost_3db"
    assert ledger[0]["proposal_key"] == "boost_3db"
    assert ledger[0]["outcome"] == "promoted"


def test_real_callable_result_is_passed_to_evaluate(tmp_path, monkeypatch):
    _stub_pipeline(monkeypatch, {"rms_dbfs": -16.0, "peak_dbfs": -1.0,
                                 "phase_correlation": 0.7, "clipping_count": 0})
    seen = {}
    real_evaluate = loop_module.evaluate

    def spy(baseline, current, **kwargs):
        seen["current"] = dict(current)
        return real_evaluate(baseline, current, **kwargs)

    monkeypatch.setattr(loop_module, "evaluate", spy)
    loop = _loop(tmp_path, {"rms_dbfs": -10.0, "clipping_count": 0})
    loop.run_cycle("cut_3db", {"rms_dbfs": -10.0, "clipping_count": 0})
    assert seen["current"]["rms_dbfs"] == -16.0


def test_promotion_requires_approval_and_improvement(tmp_path, monkeypatch):
    _stub_pipeline(monkeypatch)
    strict = _loop(tmp_path, {"rms_dbfs": -21.0}, approval=False)
    assert strict.run_cycle("boost_3db", {"rms_dbfs": -21.0})["outcome"] \
        == "needs_approval"

    neutral = _loop(tmp_path, dict(GOOD_QC), approval=True)
    assert neutral.run_cycle("boost_3db", dict(GOOD_QC))["outcome"] \
        == "rejected_neutral"


def test_loop_reverts_when_real_render_regresses(tmp_path, monkeypatch):
    regressed = {"rms_dbfs": -10.0, "peak_dbfs": -0.5,
                 "phase_correlation": 0.7, "clipping_count": 2}
    _stub_pipeline(monkeypatch, regressed)
    ledger = []
    loop = _loop(tmp_path, {"rms_dbfs": -16.0, "clipping_count": 0},
                 ledger=ledger)
    result = loop.run_cycle("boost_3db", {"rms_dbfs": -13.0, "clipping_count": 0})
    assert result["deltas"]["rms_dbfs"] > 0.0  # further from the -16.0 target
    assert result["deltas"]["clipping_count"] == 2
    assert result["verdict"]["outcome"] == "regressed"
    assert result["outcome"] == "reverted"
    assert {entry["outcome"] for entry in ledger} == {"reverted"}


def test_real_proposals_registry_shape():
    assert {"boost_3db", "boost_1_5db", "cut_3db", "cut_1_5db", "gain_db"} <= set(REAL_PROPOSALS)
    assert {"bpm_up_10pct", "bpm_down_10pct", "key_up_fifth", "seed_variation"} <= set(REAL_PROPOSALS)
    assert sum("mutation_fn" in entry for entry in REAL_PROPOSALS.values()) == 4
    deltas = [REAL_PROPOSALS[key]["delta_db"]
              for key in ("boost_3db", "boost_1_5db", "cut_3db")]
    assert deltas == [3.0, 1.5, -3.0]
    for entry in REAL_PROPOSALS.values():
        assert entry["description"]
        assert callable(entry["real_callable"])


@pytest.mark.skipif(os.environ.get("PYTEST_SLOW") != "1",
                    reason="set PYTEST_SLOW=1 to run the real pipeline")
def test_real_pipeline_gain_offset_end_to_end(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data.update(
        title="RSI Offset Probe",
        duration_bars=2,
        sections=[{"name": "intro", "bars": 1}, {"name": "hook", "bars": 1}],
        parts=[
            {"name": "drums", "kind": "drums",
             "sample": "tracks/kits/pd/kick_808.wav"},
            {"name": "keys", "kind": "keys",
             "sample": "tracks/kits/pd/harp_F4.wav"},
        ],
    )
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps(data), encoding="utf-8")
    base_qc = propose_gain_offset({}, 0.0, brief, tmp_path / "run0")
    plus_qc = propose_gain_offset({}, 3.0, brief, tmp_path / "run1")
    assert plus_qc["rms_dbfs"] - base_qc["rms_dbfs"] >= 1.0
