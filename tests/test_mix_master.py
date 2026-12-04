import numpy as np
from barrot_agent.creative.mix_master import mix_and_master, _phase_corr

SR = 44100


def _stem(freq, dur=2.0, sr=SR, amp=0.3):
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_silent_returns_no_nan():
    stems = {"kick": np.zeros(SR * 2, dtype=np.float32)}
    mix, rep = mix_and_master(stems, sr=SR)
    assert not np.isnan(mix).any()


def test_peak_limited():
    stems = {"kick": _stem(60, amp=0.9), "snare": _stem(200, amp=0.9)}
    mix, _ = mix_and_master(stems, sr=SR)
    tp = 20 * np.log10(np.abs(mix).max() + 1e-12)
    assert tp <= -0.9


def test_narrow_input_widened():
    mono = _stem(400, amp=0.3)
    stems = {"keys": np.stack([mono, mono], axis=1)}
    mix, _ = mix_and_master(stems, sr=SR)
    p = _phase_corr(mix)
    assert p < 0.99


def test_quiet_input_normalized():
    stems = {"kick": _stem(60, amp=0.05)}
    mix, rep = mix_and_master(stems, sr=SR, target_lufs=-14.0)
    assert rep["output_lufs"] > -25.0


def test_low_band_stays_mono():
    stems = {"bass": _stem(80, amp=0.4)}
    mix, _ = mix_and_master(stems, sr=SR)
    if mix.ndim == 2 and mix.shape[1] == 2:
        assert abs(float(np.mean(mix[:, 0] - mix[:, 1]))) < 0.05


def test_loud_input_below_ceiling():
    stems = {"kick": _stem(60, amp=1.0), "bass": _stem(80, amp=1.0), "snare": _stem(300, amp=1.0)}
    mix, _ = mix_and_master(stems, sr=SR, target_true_peak_dbtp=-1.0)
    tp = 20 * np.log10(np.abs(mix).max() + 1e-12)
    assert tp <= -0.9
