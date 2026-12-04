"""Mix and master chain. numpy + scipy only. No external deps beyond librosa."""
from __future__ import annotations
import numpy as np
from scipy.signal import butter, filtfilt, resample_poly

SR_DEFAULT = 44100


def _hp(x, cutoff, sr):
    b, a = butter(2, cutoff / (sr / 2), btype="high")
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


def _ms_widen(x, sr, width=1.3, mono_below_hz=200.0):
    """Mid/side: keep low band mono, widen highs."""
    if x.ndim != 2 or x.shape[1] != 2:
        return x
    L, R = x[:, 0], x[:, 1]
    M, S = (L + R) / 2.0, (L - R) / 2.0
    b, a = butter(2, mono_below_hz / (sr / 2), btype="low")
    S_low = filtfilt(b, a, S)
    S_high = S - S_low
    S_new = S_low + S_high * width
    Ln = M + S_new
    Rn = M - S_new
    return np.stack([Ln, Rn], axis=1).astype(np.float32)


def _measure_lufs(x, sr):
    """Approximate LUFS via K-weighted RMS."""
    if x.ndim == 2:
        x = x.mean(axis=1)
    b1, a1 = butter(2, 1500 / (sr / 2), btype="high")
    x = filtfilt(b1, a1, x, axis=0)
    rms = np.sqrt(np.mean(x**2) + 1e-12)
    return 20 * np.log10(rms) - 0.691 if rms > 0 else -70.0


def _limiter(x, ceiling_dbtp=-1.0, sr=SR_DEFAULT):
    """Simple soft-clip limiter: 4x oversample, peak-limit, downsample."""
    if x.ndim == 2:
        up = np.stack([resample_poly(x[:, i], 4, 1) for i in range(x.shape[1])], axis=1)
    else:
        up = resample_poly(x, 4, 1)
    ceiling = 10 ** (ceiling_dbtp / 20.0)
    peak = np.abs(up).max()
    if peak > ceiling:
        up = up * (ceiling / peak)
    down = np.stack([resample_poly(up[:, i], 1, 4)[: len(x)] for i in range(x.shape[1])], axis=1) if up.ndim == 2 else resample_poly(up, 1, 4)[: len(x)]
    return down.astype(np.float32)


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
                   target_lufs: float = -14.0, target_true_peak_dbtp: float = -1.0):
    """Stems dict: name -> (n,) or (n,ch) float32 at sr. Returns (final, mix_report)."""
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

    peak = np.abs(mix).max()
    if peak > 0:
        mix = mix * (10 ** (target_true_peak_dbtp / 20.0) / peak)
    lufs = _measure_lufs(mix, sr)
    if lufs < target_lufs:
        gain = 10 ** ((target_lufs - lufs) / 20.0)
        mix = mix * gain
    mix = _limiter(mix, ceiling_dbtp=target_true_peak_dbtp, sr=sr)

    report["output_rms"] = float(20 * np.log10(np.sqrt(np.mean(mix**2) + 1e-12)))
    report["output_lufs"] = float(_measure_lufs(mix, sr))
    report["output_true_peak"] = float(20 * np.log10(np.abs(mix).max() + 1e-12))
    report["phase_correlation"] = _phase_corr(mix)
    return mix.astype(np.float32), report
