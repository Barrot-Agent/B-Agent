import json
import pytest
import numpy as np  # noqa
from pathlib import Path


def _mocks(tmp_path, monkeypatch, *, assess_ok, novelty_ok):
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps({"bpm": 120, "key": "C", "seed": 1}))
    monkeypatch.setattr("barrot_agent.rsi.real_proposals.latest_brief_path", lambda r: brief)
    monkeypatch.setattr("barrot_agent.creative.production_pipeline.produce_variant", lambda *a, **kw: {})
    monkeypatch.setattr("barrot_agent.science.audio_quality.analyze_wav",
                        lambda p: {"rms_db": -16.0, "peak_db": -1.0, "phase_correlation": 0.9, "clipping_count": 0})
    monkeypatch.setattr("barrot_agent.science.audio_quality.novelty_score",
                        lambda a, b: {"novelty_ok": novelty_ok})
    monkeypatch.setattr("barrot_agent.science.audio_quality.assess_audio_improvement",
                        lambda b, c: {"passed": assess_ok, "deltas": {"rms_db": 0.5 if assess_ok else 0.0}})
    recorded = []
    class FakeLedger:
        def __init__(self, path): self.path = path
        def append(self, ev, pl): recorded.append(pl)
    monkeypatch.setattr("barrot_agent.rsi.integration.MMILedger", FakeLedger)
    return recorded


def _pending():
    return {"hypothesis_signature": "sig", "hypothesis": "t",
            "iv": {"name": "bpm_up_10pct", "kind": "composition", "levels": [0, 1]}}


def test_mutation_fn_proposal_calls_produce_variant(tmp_path, monkeypatch):
    from barrot_agent.rsi.integration import _run_composition_hypothesis
    calls = []
    def fake_pv(brief, out, *, mutations=None, gain_offset_db=0.0):
        calls.append((str(out), mutations))
    monkeypatch.setattr("barrot_agent.creative.production_pipeline.produce_variant", fake_pv)
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps({"bpm": 120, "key": "C", "seed": 1}))
    monkeypatch.setattr("barrot_agent.rsi.real_proposals.latest_brief_path", lambda r: brief)
    monkeypatch.setattr("barrot_agent.science.audio_quality.analyze_wav",
                        lambda p: {"rms_db": -16.0, "peak_db": -1.0, "phase_correlation": 0.9, "clipping_count": 0})
    monkeypatch.setattr("barrot_agent.science.audio_quality.novelty_score", lambda a, b: {"novelty_ok": True})
    monkeypatch.setattr("barrot_agent.science.audio_quality.assess_audio_improvement",
                        lambda b, c: {"passed": True, "deltas": {"rms_db": 0.5}})
    class FakeLedger:
        def __init__(self, path): self.path = path
        def append(self, ev, pl): pass
    monkeypatch.setattr("barrot_agent.rsi.integration.MMILedger", FakeLedger)

    p = _pending()
    _run_composition_hypothesis(p, "bpm_up_10pct", p["iv"], tmp_path)
    assert len(calls) == 2
    assert calls[1][1] == {"bpm": 132.0}


def test_same_brief_no_mutation_novelty_false(tmp_path):
    from barrot_agent.science.audio_quality import write_wav, novelty_score
    sr = 44100
    t = np.linspace(0, 2, sr * 2, endpoint=False)
    sine = np.sin(2 * np.pi * 440 * t)
    samp = np.stack([sine, sine])
    a = tmp_path / "a.wav"; b = tmp_path / "b.wav"
    write_wav(a, samp, sr); write_wav(b, samp, sr)
    n = novelty_score(a, b)
    assert n["novelty_ok"] is False


def test_bpm_only_change_novelty_false(tmp_path):
    from barrot_agent.science.audio_quality import write_wav, novelty_score
    sr = 44100
    t1 = np.linspace(0, 2, sr * 2, endpoint=False)
    t2 = np.linspace(0, 3, sr * 3, endpoint=False)
    s1 = np.stack([np.sin(2 * np.pi * 440 * t1), np.sin(2 * np.pi * 440 * t1)])
    s2 = np.stack([np.sin(2 * np.pi * 440 * t2), np.sin(2 * np.pi * 440 * t2)])
    a = tmp_path / "a.wav"; b = tmp_path / "b.wav"
    write_wav(a, s1, sr); write_wav(b, s2, sr)
    n = novelty_score(a, b)
    assert n["novelty_ok"] is False


def test_novelty_true_assess_false_not_supported(tmp_path, monkeypatch):
    from barrot_agent.rsi.integration import _run_composition_hypothesis
    recorded = _mocks(tmp_path, monkeypatch, assess_ok=False, novelty_ok=True)
    p = _pending()
    r = _run_composition_hypothesis(p, "bpm_up_10pct", p["iv"], tmp_path)
    assert r["verdict"] == "REJECTED"
    assert recorded[-1].get("reject_reason") == "assess_failed"


def test_novelty_false_assess_true_not_supported(tmp_path, monkeypatch):
    from barrot_agent.rsi.integration import _run_composition_hypothesis
    recorded = _mocks(tmp_path, monkeypatch, assess_ok=True, novelty_ok=False)
    p = _pending()
    r = _run_composition_hypothesis(p, "bpm_up_10pct", p["iv"], tmp_path)
    assert r["verdict"] == "REJECTED"
    assert recorded[-1].get("reject_reason") == "novelty_failed"


def test_end_to_end_composition_supported_only_when_both(tmp_path, monkeypatch):
    from barrot_agent.rsi.integration import _run_composition_hypothesis
    _mocks(tmp_path, monkeypatch, assess_ok=True, novelty_ok=True)
    p = _pending()
    r = _run_composition_hypothesis(p, "bpm_up_10pct", p["iv"], tmp_path)
    assert r["verdict"] == "SUPPORTED"
