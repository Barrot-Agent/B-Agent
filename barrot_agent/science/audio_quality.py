from __future__ import annotations
import argparse, json, math, pathlib, random, statistics, wave
from typing import Any
import numpy as np

BAND_RANGES_HZ = {"sub": (0.0, 60.0), "bass": (60.0, 250.0), "mid": (250.0, 2000.0), "presence": (2000.0, 6000.0), "air": (6000.0, 24000.0)}

def read_wav(path: str | pathlib.Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        ch, sw, sr, nf = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
        raw = wf.readframes(nf)
    if sw != 2:
        raise ValueError(f"Expected 16-bit PCM, got {sw} bytes")
    if nf == 0:
        return np.zeros((ch, 0), dtype=np.float64), sr
    return (np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0).reshape(nf, ch).T.copy(), sr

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
    return {"passed": not reasons, "reasons": reasons, "deltas": {"rms_db": round(after["rms_db"] - before["rms_db"], 3), "crest_db": round(after["crest_db"] - before["crest_db"], 3), "phase_correlation": round(after["phase_correlation"] - before["phase_correlation"], 6)}}
