from __future__ import annotations
import pytest
import math, pathlib, struct, wave, numpy as np
from barrot_agent.science.audio_quality import analyze_samples, analyze_wav, apply_transform, assess_audio_improvement, write_wav

def _sine(p, amp=0.5, inv=False, sr=16000):
    x = amp * np.sin(2.0 * math.pi * 440.0 * (np.arange(sr // 4, dtype=np.float64) / sr))
    write_wav(p, np.vstack([x, -x]) if inv else x[np.newaxis, :], sr)

def test_deterministic_and_mono(tmp_path):
    w = tmp_path / "a.wav"; _sine(w)
    assert analyze_wav(w) == analyze_wav(w)
    assert analyze_wav(w)["phase_correlation"] == 1.0

def test_clipping_and_inverted_phase(tmp_path):
    w = tmp_path / "c.wav"
    with wave.open(str(w), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000); wf.writeframes(struct.pack("<4h", 32767, -32767, 0, 0))
    assert analyze_wav(w)["clipping_count"] == 2
    inv = tmp_path / "i.wav"; _sine(inv, inv=True)
    assert analyze_wav(inv)["phase_correlation"] == -1.0

def test_transform_immutability_and_rms():
    sr = 16000; orig = (0.25 * np.sin(2.0 * math.pi * 440.0 * (np.arange(4000) / sr)))[np.newaxis, :]; snap = orig.copy()
    out = apply_transform(orig, sr, {"gain_db": 3.0, "limiter_ceiling_db": -1.0})
    assert np.array_equal(orig, snap)
    assert 2.8 <= (analyze_samples(out, sr)["rms_db"] - analyze_samples(orig, sr)["rms_db"]) <= 3.1

def test_limiter_gate():
    sr = 16000; orig = (0.6 * np.sin(2.0 * math.pi * 440.0 * (np.arange(4000) / sr)))[np.newaxis, :]
    out = apply_transform(orig, sr, {"gain_db": 8.0, "limiter_ceiling_db": -1.0})
    after = analyze_samples(out, sr)
    assert after["clipping_count"] == 0 and after["peak_db"] <= -0.99
    assert assess_audio_improvement(analyze_samples(orig, sr), after, target_rms_band_db=(-24.0, -1.0))["passed"] is True

def test_segment_sweep_twenty_conditions(tmp_path):
    from barrot_agent.science.audio_quality import run_segment_sweep
    w = tmp_path / "song.wav"; _sine(w, amp=0.3)
    res = run_segment_sweep(w, n_segments=20, transform={"gain_db": 1.5, "limiter_ceiling_db": -1.0})
    assert res["n_conditions"] == 20 and res["passed"] is True and res["clipping_total"] == 0

def test_read_wav_supports_float32(tmp_path):
    wavfile = pytest.importorskip("scipy.io.wavfile")
    w = tmp_path / "f32.wav"; sr = 16000
    sig = (0.5 * np.sin(2.0 * math.pi * 440.0 * (np.arange(4000) / sr))).astype(np.float32)
    wavfile.write(str(w), sr, sig)
    m = analyze_wav(w)
    assert m["clipping_count"] == 0 and m["sample_rate"] == sr
