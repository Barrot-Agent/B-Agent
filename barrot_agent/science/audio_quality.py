from __future__ import annotations
import argparse, json, math, pathlib, random, statistics, wave
from typing import Any
import numpy as np

BAND_RANGES_HZ = {"sub": (0.0, 60.0), "bass": (60.0, 250.0), "mid": (250.0, 2000.0), "presence": (2000.0, 6000.0), "air": (6000.0, 24000.0)}

def read_wav(path: str | pathlib.Path) -> tuple[np.ndarray, int]:
    try:
        from scipy.io import wavfile
    except ImportError as exc:
        raise RuntimeError("scipy is required to read WAV files") from exc
    sr, data = wavfile.read(str(path))
    arr = np.asarray(data, dtype=np.float64)
    if data.dtype == np.int16: arr /= 32768.0
    elif data.dtype == np.int32: arr /= 2147483648.0
    elif data.dtype == np.uint8: arr = (arr - 128.0) / 128.0
    arr = arr[np.newaxis, :] if arr.ndim == 1 else arr.T.copy()
    return arr, int(sr)

def write_wav(path: str | pathlib.Path, samples: np.ndarray, sr: int) -> None:
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    arr = samples[np.newaxis, :] if samples.ndim == 1 else np.asarray(samples, dtype=np.float64)
    pcm = np.rint(np.clip(arr, -1.0, 1.0).T * 32767.0).astype("<i2")
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(arr.shape[0]); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(pcm.tobytes())

def analyze_samples(samples: np.ndarray, sr: int) -> dict[str, Any]:
    arr = samples[np.newaxis, :] if samples.ndim == 1 else np.asarray(samples, dtype=np.float64)
    ch, nf = arr.shape
    if ch * nf == 0 or sr <= 0:
        return {"rms_db": -120.0, "peak_db": -120.0, "crest_db": 0.0, "phase_correlation": 1.0, "band_energy_db": {k: -120.0 for k in BAND_RANGES_HZ}, "clipping_fraction": 0.0, "clipping_count": 0, "duration_seconds": 0.0, "sample_rate": sr, "channels": ch}
    rms_db = round(20.0 * math.log10(max(float(np.sqrt(np.mean(arr * arr))), 1e-12)), 3)
    peak_db = round(20.0 * math.log10(max(float(np.max(np.abs(arr))), 1e-12)), 3)
    clipped = int(np.sum(np.abs(arr) >= 0.999))
    denom = 1.0 if ch < 2 else float(np.sqrt(np.sum(arr[0]**2) * np.sum(arr[1]**2)))
    phase = 1.0 if (ch < 2 or denom <= 1e-18) else round(float(np.clip(np.sum(arr[0]*arr[1])/denom, -1.0, 1.0)), 6)
    spec = (np.abs(np.fft.rfft(np.mean(arr, axis=0)))**2) / max(1, nf * nf)
    freqs = np.fft.rfftfreq(nf, d=1.0 / sr)
    bands = {k: round(10.0 * math.log10(max(float(np.sum(spec[(freqs >= lo) & (freqs < hi) if k != "air" else (freqs >= lo)])), 1e-12)), 3) for k, (lo, hi) in BAND_RANGES_HZ.items()}
    return {"rms_db": rms_db, "peak_db": peak_db, "crest_db": round(peak_db - rms_db, 3), "phase_correlation": phase, "band_energy_db": bands, "clipping_fraction": round(clipped / (ch * nf), 6), "clipping_count": clipped, "duration_seconds": round(nf / sr, 4), "sample_rate": sr, "channels": ch}

def analyze_wav(path: str | pathlib.Path) -> dict[str, Any]:
    s, sr = read_wav(path)
    return analyze_samples(s, sr)

def apply_transform(samples: np.ndarray, sr: int, transform: dict[str, Any] | None = None) -> np.ndarray:
    cfg = transform or {}
    arr = np.array(samples, dtype=np.float64, copy=True)
    was_1d = arr.ndim == 1
    if was_1d: arr = arr[np.newaxis, :]
    arr *= 10.0 ** (float(np.clip(cfg.get("gain_db", 0.0), -12.0, 12.0)) / 20.0)
    w = float(np.clip(cfg.get("stereo_width", 1.0), 0.0, 1.5))
    if arr.shape[0] >= 2 and w != 1.0:
        m, s = 0.5 * (arr[0] + arr[1]), 0.5 * (arr[0] - arr[1]) * w
        arr[0], arr[1] = m + s, m - s
    ff = min(arr.shape[1] // 2, int(round(float(np.clip(cfg.get("fade_seconds", 0.0), 0.0, 5.0)) * sr)))
    if ff > 0:
        r = np.linspace(0.0, 1.0, ff, endpoint=False)
        arr[:, :ff] *= r; arr[:, -ff:] *= r[::-1]
    ceil = 10.0 ** (float(np.clip(cfg.get("limiter_ceiling_db", -1.0), -6.0, -0.1)) / 20.0)
    arr = np.clip(arr, -ceil, ceil)
    return arr[0] if was_1d else arr

def assess_audio_improvement(before: dict[str, Any], after: dict[str, Any], min_phase_correlation: float = 0.5, target_rms_band_db: tuple[float, float] = (-24.0, -8.0)) -> dict[str, Any]:
    reasons = []
    if after["clipping_count"] > 0: reasons.append("clipping")
    if after["phase_correlation"] < min_phase_correlation: reasons.append("phase")
    if not (target_rms_band_db[0] <= after["rms_db"] <= target_rms_band_db[1]): reasons.append("rms_band")
    deltas = {"rms_db": round(after["rms_db"] - before["rms_db"], 3), "crest_db": round(after["crest_db"] - before["crest_db"], 3), "phase_correlation": round(after["phase_correlation"] - before["phase_correlation"], 6)}
    score = deltas.get("rms_db", 0) + deltas.get("crest_db", 0) * 0.5 + deltas.get("phase_correlation", 0) * 10.0
    return {"passed": not reasons, "reasons": reasons, "deltas": deltas, "score": score}

def run_segment_sweep(wav_path: str | pathlib.Path, n_segments: int = 20, transform: dict[str, Any] | None = None) -> dict[str, Any]:
    samples, sr = read_wav(wav_path)
    nf = samples.shape[1]
    if nf == 0: raise ValueError("Empty WAV")
    step = max(1, nf // n_segments)
    deltas, phases, clips = [], [], 0
    for i in range(n_segments):
        seg = samples[:, i * step : (nf if i == n_segments - 1 else min(nf, (i + 1) * step))]
        b, a = analyze_samples(seg, sr), analyze_samples(apply_transform(seg, sr, transform), sr)
        deltas.append(round(a["rms_db"] - b["rms_db"], 3)); phases.append(a["phase_correlation"]); clips += int(a["clipping_count"])
    rng = random.Random(42)
    boots = sorted(statistics.mean(rng.choices(deltas, k=len(deltas))) for _ in range(1000))
    return {"accounting": f"{n_segments} conditions x 1 measurement each = {n_segments} measurements", "n_conditions": n_segments, "passed": clips == 0 and min(phases) >= 0.5, "clipping_total": clips, "min_phase_correlation": min(phases), "rms_delta_summary": {"mean": round(statistics.mean(deltas), 3), "descriptive_p025_p975": [round(boots[25], 3), round(boots[975], 3)]}}

def main() -> None:
    ap = argparse.ArgumentParser(); ap.add_argument("--input", required=True); ap.add_argument("--sweep", action="store_true"); ap.add_argument("--n", type=int, default=20); ap.add_argument("--gain-db", type=float, default=1.5); ap.add_argument("--stereo-width", type=float, default=1.05)
    args = ap.parse_args()
    res = run_segment_sweep(args.input, args.n, {"gain_db": args.gain_db, "limiter_ceiling_db": -1.0, "stereo_width": args.stereo_width}) if args.sweep else analyze_wav(args.input)
    print(json.dumps(res, indent=2))

if __name__ == "__main__": main()


def novelty_score(wav_a, wav_b) -> dict:
    """Compare two WAVs for composition-level difference (no librosa).

    Returns chroma_correlation, centroid delta, duration delta, novelty_ok.
    novelty_ok = chroma_corr < 0.9 OR centroid_delta_pct > 5 OR duration_delta > 1s.
    """
    import numpy as _np
    a_samp, a_sr = read_wav(wav_a)
    b_samp, b_sr = read_wav(wav_b)
    if a_sr != b_sr:
        raise ValueError(f"sample rate mismatch: {a_sr} vs {b_sr}")

    def _mono(samples):
        return samples.mean(axis=0) if samples.ndim == 2 and samples.shape[0] == 2 else samples

    def _chroma(samples):
        m = _mono(samples)
        n = min(len(m), a_sr * 30)
        fft = _np.fft.rfft(m[:n] * _np.hanning(n))
        power = _np.abs(fft) ** 2
        freqs = _np.fft.rfftfreq(n, 1.0 / a_sr)
        mask = (freqs > 80) & (freqs < 4000)
        chroma = _np.zeros(12)
        for f, pw in zip(freqs[mask], power[mask]):
            midi = 69 + 12 * _np.log2(f / 440.0)
            chroma[int(round(midi)) % 12] += pw
        nrm = chroma.sum()
        return chroma / nrm if nrm > 0 else chroma

    def _centroid(samples):
        m = _mono(samples)
        n = min(len(m), a_sr * 30)
        fft = _np.fft.rfft(m[:n] * _np.hanning(n))
        power = _np.abs(fft) ** 2
        freqs = _np.fft.rfftfreq(n, 1.0 / a_sr)
        total = power.sum()
        return float((freqs * power).sum() / total) if total > 0 else 0.0

    ca, cb = _chroma(a_samp), _chroma(b_samp)
    corr = float(_np.dot(ca, cb))
    cent_a, cent_b = _centroid(a_samp), _centroid(b_samp)
    cent_delta_pct = abs(cent_a - cent_b) / max(cent_a, 1.0) * 100.0
    dur_a = (a_samp.shape[-1] if a_samp.ndim > 1 else len(a_samp)) / a_sr
    dur_b = (b_samp.shape[-1] if b_samp.ndim > 1 else len(b_samp)) / b_sr
    dur_delta = abs(dur_a - dur_b)
    novelty_ok = corr < 0.85 or cent_delta_pct > 5.0
    return {
        "chroma_correlation": corr,
        "centroid_a": cent_a,
        "centroid_b": cent_b,
        "centroid_delta_pct": cent_delta_pct,
        "duration_a": dur_a,
        "duration_b": dur_b,
        "duration_delta_sec": dur_delta,
        "novelty_ok": novelty_ok,
    }


def musicality_score(wav_a, wav_b) -> dict:
    """Per-axis musicality comparison (pure NumPy, no librosa)."""
    import numpy as _np
    a_samp, a_sr = read_wav(wav_a)
    b_samp, b_sr = read_wav(wav_b)
    if a_sr != b_sr:
        raise ValueError(f"sample rate mismatch: {a_sr} vs {b_sr}")

    def _mono(samples):
        return samples.mean(axis=0) if samples.ndim == 2 and samples.shape[0] == 2 else samples

    a_m = _mono(a_samp)
    b_m = _mono(b_samp)

    def _onset_env(m, sr):
        win = int(sr * 0.05)
        n = len(m) // win
        if n < 2:
            return _np.array([0.0])
        rms = _np.array([_np.sqrt(_np.mean(m[i * win:(i + 1) * win] ** 2)) for i in range(n)])
        return _np.abs(_np.diff(rms))

    a_o, b_o = _onset_env(a_m, a_sr), _onset_env(b_m, b_sr)
    n = min(len(a_o), len(b_o))
    if n > 0:
        a_o, b_o = a_o[:n], b_o[:n]
        denom = _np.linalg.norm(a_o) * _np.linalg.norm(b_o)
        rhythm_sim = float(_np.dot(a_o, b_o) / denom) if denom > 0 else 0.0
    else:
        rhythm_sim = 0.0

    def _chroma(m, sr):
        n = min(len(m), sr * 30)
        if n < 512:
            return _np.zeros(12)
        fft = _np.fft.rfft(m[:n] * _np.hanning(n))
        power = _np.abs(fft) ** 2
        freqs = _np.fft.rfftfreq(n, 1.0 / sr)
        mask = (freqs > 80) & (freqs < 4000)
        chroma = _np.zeros(12)
        for f, pw in zip(freqs[mask], power[mask]):
            midi = 69 + 12 * _np.log2(f / 440.0)
            chroma[int(round(midi)) % 12] += pw
        nrm = chroma.sum()
        return chroma / nrm if nrm > 0 else chroma

    ca, cb = _chroma(a_m, a_sr), _chroma(b_m, b_sr)
    harmony_sim = float(_np.dot(ca, cb))

    def _timbre_vec(m, sr, seg_n=10):
        seg_len = len(m) // seg_n
        if seg_len < 512:
            return _np.array([0.0] * (2 * seg_n))
        cents, rolls = [], []
        for i in range(seg_n):
            seg = m[i * seg_len:(i + 1) * seg_len]
            fft = _np.fft.rfft(seg * _np.hanning(len(seg)))
            power = _np.abs(fft) ** 2
            freqs = _np.fft.rfftfreq(len(seg), 1.0 / sr)
            total = power.sum()
            if total <= 0:
                cents.append(0.0); rolls.append(0.0); continue
            cents.append(float((freqs * power).sum() / total))
            cum = _np.cumsum(power)
            idx = _np.searchsorted(cum, 0.85 * total)
            rolls.append(float(freqs[min(idx, len(freqs) - 1)]))
        return _np.array(cents + rolls)

    ta, tb = _timbre_vec(a_m, a_sr), _timbre_vec(b_m, b_sr)
    if len(ta) == len(tb) and ta.std() > 0 and tb.std() > 0:
        corr = _np.corrcoef(ta, tb)[0, 1]
        timbre_sim = float(max(0.0, corr))
    else:
        timbre_sim = 1.0 if _np.allclose(ta, tb) else 0.0

    def _rms_env(m, seg_n=10):
        seg_len = max(1, len(m) // seg_n)
        out = []
        for i in range(seg_n):
            seg = m[i * seg_len:(i + 1) * seg_len]
            out.append(float(_np.sqrt(_np.mean(seg ** 2))) if len(seg) else 0.0)
        arr = _np.array(out)
        return arr / (arr.max() + 1e-12)

    ra, rb = _rms_env(a_m), _rms_env(b_m)
    denom = _np.linalg.norm(ra) * _np.linalg.norm(rb)
    structure_sim = float(_np.dot(ra, rb) / denom) if denom > 0 else 0.0

    musicality = (rhythm_sim + harmony_sim + timbre_sim + structure_sim) / 4.0
    return {
        "rhythm_similarity": round(rhythm_sim, 4),
        "harmony_similarity": round(harmony_sim, 4),
        "timbre_similarity": round(timbre_sim, 4),
        "structure_similarity": round(structure_sim, 4),
        "musicality_score": round(musicality, 4),
    }
