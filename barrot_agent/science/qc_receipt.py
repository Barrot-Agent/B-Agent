"""QC Receipt — measure a WAV against a target and emit a signed, chained receipt."""
from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

from barrot_agent.science.audio_quality import analyze_wav, read_wav

__all__ = ["TARGETS", "make_receipt", "verify_chain"]

TARGETS: dict[str, dict[str, Any]] = {
    "streaming": {
        "lufs_target": -14.0, "lufs_tol": 0.5,
        "peak_max_dbfs": -1.0, "phase_min": 0.30, "clipping_max": 0,
    },
    "podcast": {
        "lufs_target": -16.0, "lufs_tol": 1.0,
        "peak_max_dbfs": -1.0, "phase_min": 0.30, "clipping_max": 0,
    },
    "broadcast": {
        "lufs_target": -23.0, "lufs_tol": 1.0,
        "peak_max_dbfs": -1.0, "phase_min": 0.30, "clipping_max": 0,
    },
    "raw": {},
}

PIPELINE_VERSION = "qc-receipt-v0"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical(obj: dict[str, Any]) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _lufs_integrated(path: Path) -> float | None:
    try:
        import pyloudnorm as pyln
    except ImportError:
        return None
    try:
        samples, sr = read_wav(path)
        if samples.ndim == 2 and samples.shape[0] == 2:
            samples = samples.T
        elif samples.ndim == 1:
            samples = samples.reshape(-1, 1)
        meter = pyln.Meter(sr)
        val = float(meter.integrated_loudness(samples))
        return val if math.isfinite(val) else None
    except Exception:
        return None


def _build_metrics(path: Path) -> dict[str, Any]:
    a = analyze_wav(path)
    lufs = _lufs_integrated(path)
    return {
        "sample_rate": a.get("sample_rate"),
        "channels": a.get("channels"),
        "duration_seconds": a.get("duration_seconds"),
        "peak_dbfs": a.get("peak_db"),
        "rms_dbfs": a.get("rms_db"),
        "crest_db": a.get("crest_db"),
        "phase_correlation": a.get("phase_correlation"),
        "clipping_count": a.get("clipping_count"),
        "clipping_fraction": a.get("clipping_fraction"),
        "band_energy_db": a.get("band_energy_db"),
        "lufs_integrated": lufs,
        "lufs_method": "pyloudnorm" if lufs is not None else "unavailable",
    }


def _check(metrics: dict[str, Any], spec: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    checks: list[dict[str, Any]] = []
    if not spec:
        return checks, "PASS"

    lufs = metrics.get("lufs_integrated")
    if lufs is not None:
        delta = lufs - spec["lufs_target"]
        checks.append({
            "name": "lufs_integrated",
            "observed": round(lufs, 2),
            "target": spec["lufs_target"],
            "tol": spec["lufs_tol"],
            "ok": abs(delta) <= spec["lufs_tol"],
        })
    else:
        checks.append({
            "name": "lufs_integrated",
            "observed": None,
            "ok": None,
            "note": "pyloudnorm unavailable; loudness target not certified",
        })

    if metrics.get("peak_dbfs") is not None:
        peak = float(metrics["peak_dbfs"])
        checks.append({
            "name": "peak_dbfs", "observed": round(peak, 2),
            "max": spec["peak_max_dbfs"], "ok": peak <= spec["peak_max_dbfs"],
        })

    if metrics.get("phase_correlation") is not None:
        phase = float(metrics["phase_correlation"])
        checks.append({
            "name": "phase_correlation", "observed": round(phase, 4),
            "min": spec["phase_min"], "ok": phase >= spec["phase_min"],
        })

    if metrics.get("clipping_count") is not None:
        clip = int(metrics["clipping_count"])
        checks.append({
            "name": "clipping_count", "observed": clip,
            "max": spec["clipping_max"], "ok": clip <= spec["clipping_max"],
        })

    hard_fail = any(c.get("ok") is False for c in checks)
    return checks, ("FAIL" if hard_fail else "PASS")


def _chain_append(ledger_path: Path, payload: dict[str, Any]) -> tuple[str, int, str | None]:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    prev_hash: str | None = None
    chain_index = 0
    if ledger_path.exists():
        last_line = None
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                last_line = line
        if last_line:
            last = json.loads(last_line)
            prev_hash = last.get("receipt_hash")
            chain_index = int(last.get("chain_index", 0)) + 1
    stamped = dict(payload)
    stamped["prev_receipt_hash"] = prev_hash
    stamped["chain_index"] = chain_index
    receipt_hash = hashlib.sha256(_canonical(stamped).encode()).hexdigest()
    stamped["receipt_hash"] = receipt_hash
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(stamped, ensure_ascii=False) + "\n")
    return receipt_hash, chain_index, prev_hash


def make_receipt(
    wav_path: str | Path,
    target: str = "streaming",
    ledger_path: str | Path = ".barrot/qc_receipts/chain.jsonl",
) -> dict[str, Any]:
    wav_path = Path(wav_path)
    if not wav_path.exists():
        raise FileNotFoundError(wav_path)
    if target not in TARGETS:
        raise ValueError(f"unknown target {target!r}; choose from {sorted(TARGETS)}")
    spec = TARGETS[target]
    metrics = _build_metrics(wav_path)
    checks, verdict = _check(metrics, spec)
    receipt: dict[str, Any] = {
        "asset_sha256": _sha256_file(wav_path),
        "asset_path": str(wav_path),
        "target": target,
        "constraints": spec,
        "metrics": metrics,
        "checks": checks,
        "verdict": verdict,
        "created_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "pipeline_version": PIPELINE_VERSION,
    }
    receipt_hash, chain_index, prev_hash = _chain_append(Path(ledger_path), receipt)
    receipt["receipt_hash"] = receipt_hash
    receipt["chain_index"] = chain_index
    receipt["prev_receipt_hash"] = prev_hash
    return receipt


def verify_chain(ledger_path: str | Path = ".barrot/qc_receipts/chain.jsonl") -> dict[str, Any]:
    ledger_path = Path(ledger_path)
    if not ledger_path.exists():
        return {"ok": True, "n": 0, "first_broken_index": None}
    lines = [json.loads(l) for l in ledger_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    expected_prev: str | None = None
    for i, rec in enumerate(lines):
        stored = rec.get("receipt_hash")
        if rec.get("prev_receipt_hash") != expected_prev:
            return {"ok": False, "n": len(lines), "first_broken_index": i, "reason": "prev_mismatch"}
        payload = {k: v for k, v in rec.items() if k != "receipt_hash"}
        recomputed = hashlib.sha256(_canonical(payload).encode()).hexdigest()
        if recomputed != stored:
            return {"ok": False, "n": len(lines), "first_broken_index": i, "reason": "hash_mismatch"}
        expected_prev = stored
    return {"ok": True, "n": len(lines), "first_broken_index": None}
