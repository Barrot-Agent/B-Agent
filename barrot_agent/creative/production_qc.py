"""Deterministic technical QC for rendered WAV files.

Standard library `wave` plus numpy only: no soundfile, no network, no model.
True peak is a 4x linear-interpolation estimate and is labelled as such.
These are technical measurements, not an artistic-quality score.
"""
from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SILENCE_DBFS = -120.0
CLIP_LEVEL = 0.9999
OVERSAMPLE = 4


def _decode(raw: bytes, width: int) -> np.ndarray:
    """Decode interleaved PCM bytes to float64 in [-1, 1]."""
    if width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    elif width == 3:
        buf = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        value = buf[:, 0] | (buf[:, 1] << 8) | (buf[:, 2] << 16)
        value = np.where(value & 0x800000, value - 0x1000000, value)
        data = value.astype(np.float64) / 8388608.0
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
    else:
        raise ValueError(f"unsupported PCM width: {width} bytes")
    return data


def read_wav(path: str | Path) -> tuple[np.ndarray, int, int]:
    """Return (frames x channels float64, sample_rate, bit_depth)."""
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    if channels < 1:
        raise ValueError("wav has no channels")
    data = _decode(raw, width)
    if data.size % channels:
        raise ValueError("wav payload is not a whole number of frames")
    return data.reshape(-1, channels), rate, width * 8


def _db(level: float) -> float:
    if not math.isfinite(level) or level <= 0.0:
        return SILENCE_DBFS
    return round(20.0 * math.log10(level), 3)


def _true_peak(audio: np.ndarray) -> float:
    """4x linear-interpolation peak estimate, the maximum over channels."""
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    for channel in range(audio.shape[1]):
        column = audio[:, channel]
        if column.size < 2:
            continue
        count = column.size
        dense = np.interp(
            np.linspace(0.0, count - 1.0, (count - 1) * OVERSAMPLE + 1),
            np.arange(count, dtype=np.float64),
            column,
        )
        peak = max(peak, float(np.max(np.abs(dense))))
    return peak


def _phase_correlation(audio: np.ndarray) -> float:
    """Pearson correlation of the two channels; 1.0 when mono."""
    if audio.shape[1] < 2:
        return 1.0
    left = audio[:, 0]
    right = audio[:, 1]
    left = left - left.mean()
    right = right - right.mean()
    denom = float(np.sqrt(np.sum(left * left) * np.sum(right * right)))
    if denom <= 0.0:
        return 1.0
    return round(float(np.sum(left * right) / denom), 4)


def measure_audio(audio: np.ndarray, sample_rate: int) -> dict:
    """Measure one float audio buffer; shape (frames, channels)."""
    if audio.ndim != 2 or audio.shape[1] < 1:
        raise ValueError("audio must be shaped (frames, channels)")
    if sample_rate < 1:
        raise ValueError("sample_rate must be positive")
    frames = int(audio.shape[0])
    duration = round(frames / float(sample_rate), 6)
    if frames == 0:
        return {
            "peak_dbfs": SILENCE_DBFS,
            "true_peak_dbtp": SILENCE_DBFS,
            "rms_dbfs": SILENCE_DBFS,
            "dc_offset": 0.0,
            "phase_correlation": 1.0,
            "clipping_count": 0,
            "duration": 0.0,
            "duration_seconds": 0.0,
            "sr": int(sample_rate),
        }
    peak = float(np.max(np.abs(audio)))
    rms = float(np.sqrt(np.mean(np.square(audio))))
    return {
        "peak_dbfs": _db(peak),
        "true_peak_dbtp": _db(_true_peak(audio)),
        "rms_dbfs": _db(rms),
        "dc_offset": round(float(np.mean(audio)), 8),
        "phase_correlation": _phase_correlation(audio),
        "clipping_count": int(np.count_nonzero(np.abs(audio) >= CLIP_LEVEL)),
        "duration": duration,
        "duration_seconds": duration,
        "sr": int(sample_rate),
    }


def analyze_wav(path: str | Path) -> dict:
    """Measure one WAV file on disk and return its technical report."""
    audio, rate, depth = read_wav(path)
    report = measure_audio(audio, rate)
    report["bit_depth"] = depth
    report["channels"] = int(audio.shape[1])
    return report


def vocalist_ready_check(qc: dict) -> tuple[bool, list[str]]:
    """Return (ready, blockers). Ready only if ALL pass."""
    blockers = []
    peak = qc.get("peak_dbfs", 0.0)
    tp = qc.get("true_peak_dbtp", 0.0)
    clip = qc.get("clipping_count", 0)
    phase = qc.get("phase_correlation", 1.0)
    rms = qc.get("rms_dbfs", -99.0)
    dc = qc.get("dc_offset", 0.0)
    dur = qc.get("duration_seconds", 0.0)
    stems = qc.get("stem_peak_dbfs", {}) or {}

    if peak > -1.0:
        blockers.append(f"peak {peak:.2f} dBFS above -1.0 target")
    if tp > -1.0:
        blockers.append(f"true peak {tp:.2f} dBTP above -1.0 target")
    if clip > 0:
        blockers.append(f"{clip} clipping samples detected")
    if not (0.30 <= phase <= 0.95):
        blockers.append(f"phase correlation {phase:.3f} outside 0.30-0.95 (mono or out-of-phase)")
    if rms < -18.0:
        blockers.append(f"RMS {rms:.2f} dBFS below -18.0 (mix too quiet)")
    if abs(dc) > 0.01:
        blockers.append(f"DC offset {dc:.4f} above 0.01")
    if dur <= 30.0:
        blockers.append(f"duration {dur:.1f}s not above 30s (likely a loop)")
    for name, sp in stems.items():
        if sp <= -60.0:
            blockers.append(f"stem '{name}' peak {sp:.1f} dBFS (inaudible)")
    return (len(blockers) == 0, blockers)
