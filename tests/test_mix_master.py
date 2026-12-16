import pytest

np = pytest.importorskip("numpy")
_signal = pytest.importorskip("scipy.signal")
butter = _signal.butter
filtfilt = _signal.filtfilt

from barrot_agent.creative.mix_master import (
    _limiter,
    _ms_widen,
    _phase_corr,
    mix_and_master,
)

SR = 44100


def _stem(freq, dur=2.0, sr=SR, amp=0.3):
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _lowpass(x, cutoff=120.0, sr=SR):
    b, a = butter(4, cutoff / (sr / 2), btype="low")
    return filtfilt(b, a, x)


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
    assert 0.30 <= p <= 0.95


def test_narrow_input_gets_real_side_energy():
    mono = _stem(400, amp=0.3)
    widened = _ms_widen(np.stack([mono, mono], axis=1), SR)
    side = (widened[:, 0] - widened[:, 1]) / 2.0
    assert float(np.sqrt(np.mean(side**2))) > 0.01
    assert _phase_corr(widened) < 0.95


def test_widening_preserves_mono_sum():
    t = np.linspace(0, 2.0, SR * 2, endpoint=False)
    left = 0.3 * np.sin(2 * np.pi * 400 * t)
    right = 0.24 * np.sin(2 * np.pi * 400 * t) + 0.06 * np.sin(2 * np.pi * 300 * t)
    source = np.stack([left, right], axis=1).astype(np.float32)
    widened = _ms_widen(source, SR)
    mono_before = (source[:, 0] + source[:, 1]) / 2.0
    mono_after = (widened[:, 0] + widened[:, 1]) / 2.0
    assert np.allclose(mono_after, mono_before, atol=1e-6)
    assert _phase_corr(widened) < _phase_corr(source)
    assert 0.30 <= _phase_corr(widened) <= 0.95


def test_quiet_input_normalized():
    stems = {"kick": _stem(60, amp=0.05)}
    mix, rep = mix_and_master(stems, sr=SR, target_lufs=-14.0)
    assert abs(rep["output_lufs"] - (-14.0)) <= 1.5
    assert rep["normalization_gain_db"] > 0.0


def test_loud_input_normalized_down():
    stems = {"kick": _stem(400, amp=0.5)}
    mix, rep = mix_and_master(stems, sr=SR, target_lufs=-14.0)
    assert rep["normalization_gain_db"] < 0.0
    assert abs(rep["output_lufs"] - (-14.0)) <= 1.5


def test_low_band_stays_mono():
    stems = {"bass": _stem(80, amp=0.4)}
    mix, _ = mix_and_master(stems, sr=SR)
    assert mix.ndim == 2 and mix.shape[1] == 2
    low_side = _lowpass(mix[:, 0] - mix[:, 1])
    assert float(np.sqrt(np.mean(low_side**2))) < 1e-3


def test_loud_input_below_ceiling():
    stems = {"kick": _stem(60, amp=1.0), "bass": _stem(80, amp=1.0), "snare": _stem(300, amp=1.0)}
    mix, _ = mix_and_master(stems, sr=SR, target_true_peak_dbtp=-1.0)
    tp = 20 * np.log10(np.abs(mix).max() + 1e-12)
    assert tp <= -0.9


def test_limiter_preserves_body_and_limits_peak():
    body = _stem(100, amp=0.05)
    source = np.stack([body, body], axis=1)
    source[SR, :] = 0.99
    limited = _limiter(source, ceiling_dbtp=-1.0, sr=SR)
    peak_db = 20 * np.log10(np.abs(limited).max() + 1e-12)
    body_before = float(np.sqrt(np.mean(source[: SR // 2] ** 2)))
    body_after = float(np.sqrt(np.mean(limited[: SR // 2] ** 2)))
    assert peak_db <= -0.9
    assert abs(20 * np.log10(body_after / body_before)) < 0.5


def test_limiter_is_not_blanket_tanh():
    source = np.stack([_stem(60, amp=0.95)] * 2, axis=1)
    limited = _limiter(source, ceiling_dbtp=-1.0, sr=SR)
    peak_db = 20 * np.log10(np.abs(limited).max() + 1e-12)
    rms_db = 20 * np.log10(np.std(limited) / np.std(source))
    assert peak_db <= -0.9
    assert peak_db >= -1.8
    assert rms_db >= -2.0
