import json
from pathlib import Path
from scripts.rsi_cycle import compare_audio


def _qc(rms, phase, ready, clip=0):
    return {"rms_dbfs": rms, "phase_correlation": phase, "vocalist_ready": ready,
            "clipping_count": clip, "peak_dbfs": -1.0, "duration_seconds": 80.0}


def test_ready_false_to_true_is_improved():
    r = compare_audio(_qc(-21, 0.98, False), _qc(-16, 0.83, True))
    assert r["outcome"] == "improved"


def test_ready_true_to_false_is_regressed():
    r = compare_audio(_qc(-16, 0.83, True), _qc(-21, 0.98, False))
    assert r["outcome"] == "regressed"


def test_clipping_introduced_is_regressed():
    r = compare_audio(_qc(-16, 0.83, True, clip=0), _qc(-16, 0.83, True, clip=5))
    assert r["outcome"] == "regressed"


def test_rms_toward_target_is_improved():
    r = compare_audio(_qc(-21, 0.83, True), _qc(-16, 0.83, True))
    assert r["outcome"] == "improved"


def test_no_change_is_neutral():
    q = _qc(-16, 0.83, True)
    r = compare_audio(q, dict(q))
    assert r["outcome"] == "neutral"
