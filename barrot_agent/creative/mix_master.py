"""Mix and master chain. numpy + scipy only. No external deps beyond librosa."""
from __future__ import annotations
import math
import numpy as np
from scipy.ndimage import minimum_filter1d, uniform_filter1d
from scipy.signal import butter, filtfilt, hilbert

SR_DEFAULT = 44100


def _hp(x, cutoff, sr):
    b, a = butter(2, cutoff / (sr / 2), btype="high")
    return filtfilt(b, a, x, axis=0)


def _lp(x, cutoff, sr):
    b, a = butter(2, cutoff / (sr / 2), btype="low")
    return filtfilt(b, a, x, axis=0)


def _compress(x, sr, thresh_db=-18.0, ratio=3.0, attack_ms=10.0, release_ms=100.0):
    """Simple peak compressor. x shape (n, channels) or (n,)."""
    x = np.atleast_2d(x.T).T if x.ndim == 1 else x
    env = np.abs(x).max(axis=1)
    a_att = np.exp(-1.0 / (sr * attack_ms / 1000.0))
    a_rel = np.exp(-1.0 / (sr * release_ms / 1000.0))
    follow = np.zeros_like(env)
    for i in range(1, len(env)):
        a = a_att if env[i] > follow[i-1] else a_rel
        follow[i] = a * follow[i-1] + (1-a) * env[i]
    thresh = 10 ** (thresh_db / 20.0)
    gain = np.ones_like(follow)
    over = follow > thresh
    gain[over] = (thresh + (follow[over] - thresh) / ratio) / follow[over]
    if x.ndim == 1:
        return (x * gain).astype(np.float32)
    return (x * gain[:, None]).astype(np.float32)


def _quadrature(x):
    """Return a 90-degree phase-shifted copy of x (Hilbert imaginary part).

    The result has the same spectral magnitude as x and is orthogonal to it
    over the window, which is what makes it usable as a side signal without
    changing the mono sum.
    """
    n = x.size
    if n == 0:
        return x
    pad = min(n - 1, 4096)
    padded = np.pad(x, (pad, pad), mode="reflect") if pad else x
    shifted = hilbert(padded).imag
    return shifted[pad:pad + n] if pad else shifted


def _ms_corr(mid, side):
    """Correlation of mid+side and mid-side without building both channels."""
    mid = mid - mid.mean()
    side = side - side.mean()
    em = float(np.dot(mid, mid))
    es = float(np.dot(side, side))
    cross = float(np.dot(mid, side))
    denom = math.sqrt(max((em + es) ** 2 - 4.0 * cross * cross, 0.0))
    return (em - es) / denom if denom > 1e-12 else 1.0


def _ms_widen(x, sr, width=1.3, mono_below_hz=200.0,
              target_corr=0.80, floor_corr=0.35):
    """Mid/side widening that keeps the low band mono and the mono sum intact.

    Existing side content is widened. When the input is narrow (correlation
    above ``target_corr``), a quadrature side signal derived from the high band
    of the mid is added until the correlation reaches the target. Because the
    side is added as ``M +/- S``, ``L + R`` is always ``2 * M``: mono
    compatibility is preserved by construction, not by a post-hoc repair.
    """
    if x.ndim != 2 or x.shape[1] != 2:
        return x
    left, right = x[:, 0].astype(np.float64), x[:, 1].astype(np.float64)
    mid = (left + right) / 2.0
    side = (left - right) / 2.0
    mid_low = _lp(mid, mono_below_hz, sr)
    mid_high = mid - mid_low
    side_low = _lp(side, mono_below_hz, sr)
    side_high = side - side_low
    new_side = side_high * width

    em = float(np.dot(mid, mid))
    em_high = float(np.dot(mid_high, mid_high))
    corr = _ms_corr(mid, new_side)

    if corr > target_corr and em > 1e-12 and em_high / em >= 0.01:
        quadrature = _hp(_quadrature(mid_high), mono_below_hz, sr)
        eq = float(np.dot(quadrature, quadrature))
        if eq > 1e-12:
            # Cap the synthetic side at 0.6x the mid RMS. This prevents a
            # bass-only input from being widened with filter leakage.
            lo, hi = 0.0, 0.6 * math.sqrt(em / eq)
            if _ms_corr(mid, new_side + hi * quadrature) > target_corr:
                gain = hi
            else:
                for _ in range(40):
                    mid_gain = (lo + hi) / 2.0
                    if _ms_corr(mid, new_side + mid_gain * quadrature) > target_corr:
                        lo = mid_gain
                    else:
                        hi = mid_gain
                gain = hi
            new_side = new_side + gain * quadrature
    elif corr < floor_corr and em > 1e-12:
        # Genuine out-of-phase content: pull the side down until the mix is
        # mono-compatible. A true mono null (em == 0) is left untouched.
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid_scale = (lo + hi) / 2.0
            if _ms_corr(mid, new_side * mid_scale) >= floor_corr:
                lo = mid_scale
            else:
                hi = mid_scale
        new_side = new_side * lo

    # Enforce the low-band mono rule on the final side, including any side
    # introduced above. L + R is still 2 * M.
    new_side = _hp(new_side, mono_below_hz, sr)
    return np.stack([mid + new_side, mid - new_side], axis=1).astype(np.float32)


def _measure_lufs(x, sr):
    try:
        import pyloudnorm as pyln
        if x.ndim == 1:
            x = np.stack([x, x], axis=1)
        meter = pyln.Meter(sr)
        return float(meter.integrated_loudness(x.astype(np.float64)))
    except Exception:
        return -70.0

def _limiter(x, ceiling_dbtp=-1.0, sr=SR_DEFAULT, lookahead_ms=5.0,
             margin_db=0.5):
    """Look-ahead peak limiter. No blanket saturation.

    A symmetric minimum of the required gain opens a window around each peak; a
    short moving average turns each drop into a ramp. Only samples above the
    ceiling are attenuated, so the body of the signal keeps its level. A static
    trim catches any residual overshoot from the smoothing.
    """
    audio = np.asarray(x, dtype=np.float32)
    if audio.size == 0:
        return audio
    ceiling = 10 ** (ceiling_dbtp / 20.0)
    limit = ceiling * 10 ** (-margin_db / 20.0)
    peak = (np.max(np.abs(audio), axis=1) if audio.ndim == 2
            else np.abs(audio))
    if float(np.max(peak)) <= limit:
        return audio

    required = np.minimum(1.0, limit / np.maximum(peak, 1e-12))
    lookahead = max(1, int(round(sr * lookahead_ms / 1000.0)))
    # Offline render: a symmetric minimum holds the gain down on both sides of
    # the peak, so the moving average cannot let the peak back through. This
    # avoids a global trim and leaves the body untouched.
    gain = minimum_filter1d(required, size=2 * lookahead + 1, origin=0,
                            mode="nearest")
    gain = uniform_filter1d(gain, size=lookahead, mode="nearest")
    gain = np.minimum(gain, 1.0)
    limited = audio * gain[:, None] if audio.ndim == 2 else audio * gain

    residual = float(np.max(np.abs(limited)))
    if residual > limit:
        limited = limited * (limit / residual)
    return limited.astype(np.float32)


def _normalize_loudness(x, sr, target_lufs):
    """Two-way BS.1770 normalization. Returns (audio, measured, gain_db)."""
    lufs = _measure_lufs(x, sr)
    if not math.isfinite(lufs) or lufs <= -70.0:
        return x, lufs, 0.0
    gain_db = max(-24.0, min(24.0, target_lufs - lufs))
    gain = 10 ** (gain_db / 20.0)
    return (x * gain).astype(np.float32), lufs, gain_db


def _to_stereo(x):
    if x.ndim == 1:
        return np.stack([x, x], axis=1)
    if x.ndim == 2 and x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    return x


def _phase_corr(x):
    if x.ndim != 2 or x.shape[1] != 2:
        return 1.0
    L, R = x[:, 0], x[:, 1]
    if np.std(L) < 1e-9 or np.std(R) < 1e-9:
        return 1.0
    return float(np.corrcoef(L, R)[0, 1])


def mix_and_master(stems: dict[str, np.ndarray], *, sr: int = SR_DEFAULT,
                   target_lufs: float = -14.0, target_true_peak_dbtp: float = -1.0,
                   gain_offset_db: float = 0.0):
    """Stems dict: name -> (n,) or (n,ch) float32 at sr. Returns (final, mix_report).

    ``gain_offset_db`` trims the summed mix before loudness normalization and
    shifts the normalization target by the same amount, so the requested level
    change survives normalization (and still applies when the loudness meter
    is unavailable). Default 0.0 leaves the signal path byte-identical.
    """
    hpf = {"kick": 30, "snare": 100, "hat": 200, "bass": 30, "keys": 80, "pad": 80, "lead": 150, "fx": 100}
    gain_db = {"kick": 0.0, "snare": -2.0, "bass": -1.0, "keys": -8.0, "pad": -8.0, "lead": 2.0, "hat": -6.0, "fx": -4.0}
    pan = {"kick": 0.0, "snare": 0.0, "bass": 0.0, "lead": 0.0, "hat": 0.0, "keys": 30.0, "pad": 30.0, "fx": 15.0}

    processed = {}
    report = {"input_stem_rms": {}}
    for name, x in stems.items():
        x = _to_stereo(np.asarray(x, dtype=np.float32))
        low = next((hz for k, hz in hpf.items() if k in name.lower()), 80)
        x = _hp(x, low, sr)
        g = gain_db.get(next((k for k in gain_db if k in name.lower()), "fx"), -2.0)
        x = x * (10 ** (g / 20.0))
        p = pan.get(next((k for k in pan if k in name.lower()), "fx"), 0.0)
        if p != 0.0 and x.ndim == 2:
            lmul = np.cos(np.deg2rad(45 + p / 2))
            rmul = np.cos(np.deg2rad(45 - p / 2))
            x = x * np.array([lmul, rmul], dtype=np.float32)[None, :]
        processed[name] = x
        report["input_stem_rms"][name] = float(20 * np.log10(np.sqrt(np.mean(x**2) + 1e-12)))

    drums = [v for k, v in processed.items() if any(t in k.lower() for t in ("kick", "snare", "hat"))]
    if drums:
        n = min(d.shape[0] for d in drums)
        drum_bus = _compress(np.sum([d[:n] for d in drums], axis=0), sr, thresh_db=-15.0, ratio=3.0, attack_ms=10.0, release_ms=100.0)
        processed["_drum_bus"] = drum_bus
        for k in list(processed):
            if k != "_drum_bus" and any(t in k.lower() for t in ("kick", "snare", "hat")):
                del processed[k]

    n = min(v.shape[0] for v in processed.values())
    mix = np.sum([v[:n] for v in processed.values()], axis=0).astype(np.float32)
    mix = _compress(mix, sr, thresh_db=-16.0, ratio=2.0, attack_ms=30.0, release_ms=200.0)
    mix = _ms_widen(mix, sr, width=1.3, mono_below_hz=200.0)

    if gain_offset_db:
        mix = (mix * (10 ** (gain_offset_db / 20.0))).astype(np.float32)
    mix, pre_lufs, applied_db = _normalize_loudness(
        mix, sr, target_lufs + gain_offset_db)
    mix = _limiter(mix, ceiling_dbtp=target_true_peak_dbtp, sr=sr)

    report["pre_normalization_lufs"] = float(pre_lufs)
    report["normalization_gain_db"] = float(applied_db)
    report["output_rms"] = float(20 * np.log10(np.sqrt(np.mean(mix**2) + 1e-12)))
    report["output_lufs"] = float(_measure_lufs(mix, sr))
    report["output_true_peak"] = float(20 * np.log10(np.abs(mix).max() + 1e-12))
    report["phase_correlation"] = _phase_corr(mix)
    return mix.astype(np.float32), report
