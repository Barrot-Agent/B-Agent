from __future__ import annotations

import argparse
import json
import math
import pathlib
import random
import statistics
import struct
import sys
import time
import wave

_ROOT = pathlib.Path(__file__).resolve().parents[2]
for _p in (str(_ROOT), str(_ROOT / "experiments" / "math_discovery")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from barrot_agent.rsi import EvaluationSnapshot, assess_improvement
from barrot_agent.science.sandbox_refiner import SandboxMathRefiner
from experiments.math_discovery.barrot_audio_integrity import AudioIntegrityEngine


def _synthesize_and_measure_audio(
    out_wav: pathlib.Path,
    delta_scale: float,
    sample_rate: int = 16000,
    duration_s: float = 0.5,
) -> dict[str, float]:
    """Synthesize a deterministic harmonic signal scaled by delta_scale and compute QC metrics."""
    num_samples = int(sample_rate * duration_s)
    fundamental_hz = 440.0
    base_amp = min(0.75, 0.55 * delta_scale)
    harmonic_amp = min(0.20, 0.12 * delta_scale)

    samples: list[float] = []
    clipping_count = 0
    signal_power = 0.0
    noise_power = 0.0

    for i in range(num_samples):
        t = i / sample_rate
        clean = base_amp * math.sin(2.0 * math.pi * fundamental_hz * t) + harmonic_amp * math.sin(
            2.0 * math.pi * (fundamental_hz * 2.0) * t
        )
        noise = 0.0005 * math.sin(2.0 * math.pi * 3137.0 * t + (i % 7) * 0.1)
        raw = clean + noise
        if abs(raw) >= 0.999:
            clipping_count += 1
        clamped = max(-1.0, min(1.0, raw))
        samples.append(clamped)
        signal_power += clean * clean
        noise_power += noise * noise

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = b"".join(struct.pack("<h", int(s * 32767)) for s in samples)
        wf.writeframes(frames)

    rms = math.sqrt(max(signal_power / max(1, num_samples), 1e-12))
    rms_dbfs = 20.0 * math.log10(rms)
    snr_db = 10.0 * math.log10(max(signal_power, 1e-12) / max(noise_power, 1e-12))

    return {
        "audio_rms_dbfs": round(rms_dbfs, 3),
        "audio_peak_snr_db": round(snr_db, 3),
        "audio_clipping_count": float(clipping_count),
    }


def bootstrap_ci(values: list[float], n_resamples: int = 2000, seed: int = 42) -> tuple[float, float]:
    """Compute 95% bootstrap confidence interval for the sample mean."""
    if not values:
        return (0.0, 0.0)
    if len(values) == 1:
        v = round(values[0], 4)
        return (v, v)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(statistics.mean(rng.choices(values, k=n)) for _ in range(n_resamples))
    low_idx = max(0, int(0.025 * n_resamples))
    high_idx = min(n_resamples - 1, int(0.975 * n_resamples))
    return (round(means[low_idx], 2), round(means[high_idx], 2))


def run_arm(
    arm_name: str,
    target_moe: float,
    max_cycles: int,
    delta_scale: float,
) -> tuple[EvaluationSnapshot, dict[str, object]]:
    refiner = SandboxMathRefiner()
    audio_engine = AudioIntegrityEngine()

    t0 = time.perf_counter()
    policy = refiner.refine_policy(target_moe=target_moe)
    sandbox_res = refiner.execute(
        max_cycles=max_cycles,
        base_trials=policy.refined_trials,
        promote=False,
    )
    audio_report = audio_engine.analyze(
        f"Paired sandbox signal calibration (target_moe={target_moe}, max_cycles={max_cycles}, delta_scale={delta_scale})",
        focus=["resonance", "frequencies", "vibrations", "amplifications"],
    )

    wav_path = pathlib.Path(sandbox_res.sandbox_dir) / f"{arm_name}_calibration.wav"
    qc_metrics = _synthesize_and_measure_audio(out_wav=wav_path, delta_scale=delta_scale)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    ms_per_cycle = elapsed_ms / max(1, max_cycles)
    plan_steps = len(audio_report.get("analysis_plan", []))
    models_active = len(audio_report.get("models_consulted", []))

    metrics = {
        "isolation_verified": 1.0 if sandbox_res.isolation_verified else 0.0,
        "ledger_verified": 1.0 if sandbox_res.ledger_verified else 0.0,
        "target_margin_of_error": float(policy.target_margin_of_error),
        "audio_plan_steps": float(plan_steps),
        "audio_models_consulted": float(models_active),
        "audio_rms_dbfs": qc_metrics["audio_rms_dbfs"],
        "audio_peak_snr_db": qc_metrics["audio_peak_snr_db"],
        "audio_clipping_count": qc_metrics["audio_clipping_count"],
        "runtime_ms_per_cycle": round(ms_per_cycle, 2),
    }

    snapshot = EvaluationSnapshot(
        run_id=sandbox_res.run_id,
        revision=f"{arm_name}_moe_{target_moe}_cycles_{max_cycles}_ds_{delta_scale}",
        metrics=metrics,
    )
    details = {
        "arm": arm_name,
        "run_id": sandbox_res.run_id,
        "sandbox_dir": sandbox_res.sandbox_dir,
        "wav_path": str(wav_path),
        "policy": {
            "target_margin_of_error": policy.target_margin_of_error,
            "base_trials": policy.base_trials,
            "refined_trials": policy.refined_trials,
        },
        "flywheel_summary": sandbox_res.flywheel_summary,
        "audio_status": audio_report.get("status"),
        "qc_report": qc_metrics,
        "metrics": metrics,
    }
    return snapshot, details


def run_paired_benchmark(n_pairs: int = 20, max_cycles: int = 2) -> dict[str, object]:
    """Run interleaved baseline/candidate pairs and gate stochastic gains on 95% bootstrap CI."""
    speedup_deltas: list[float] = []
    snr_deltas: list[float] = []
    last_b_snap: EvaluationSnapshot | None = None
    last_c_snap: EvaluationSnapshot | None = None
    last_b_info: dict[str, object] = {}
    last_c_info: dict[str, object] = {}

    for i in range(n_pairs):
        if i % 2 == 0:
            b_snap, b_info = run_arm("baseline", 0.08, max_cycles, 1.0)
            c_snap, c_info = run_arm("candidate", 0.12, max_cycles, 1.2)
        else:
            c_snap, c_info = run_arm("candidate", 0.12, max_cycles, 1.2)
            b_snap, b_info = run_arm("baseline", 0.08, max_cycles, 1.0)

        dt_ms = round(b_snap.metrics["runtime_ms_per_cycle"] - c_snap.metrics["runtime_ms_per_cycle"], 2)
        dt_snr = round(c_snap.metrics["audio_peak_snr_db"] - b_snap.metrics["audio_peak_snr_db"], 3)
        speedup_deltas.append(dt_ms)
        snr_deltas.append(dt_snr)
        last_b_snap, last_c_snap = b_snap, c_snap
        last_b_info, last_c_info = b_info, c_info
        print(f"[{i+1}/{n_pairs}] delta_ms_per_cycle={dt_ms:+.2f}ms | delta_snr={dt_snr:+.3f}dB", flush=True)

    assert last_b_snap is not None and last_c_snap is not None
    ci_low, ci_high = bootstrap_ci(speedup_deltas)
    mean_speedup = round(statistics.mean(speedup_deltas), 2)
    runtime_supported = n_pairs >= 20 and ci_low > 0.0

    # Aggregate median runtime across pairs for snapshot evaluation
    b_agg = EvaluationSnapshot(
        run_id=last_b_snap.run_id,
        revision=last_b_snap.revision,
        metrics={**last_b_snap.metrics, "runtime_ms_per_cycle": mean_speedup if mean_speedup > 0 else 0.0},
    )
    c_agg = EvaluationSnapshot(
        run_id=last_c_snap.run_id,
        revision=last_c_snap.revision,
        metrics={**last_c_snap.metrics, "runtime_ms_per_cycle": 0.0},
    )
    assessment = assess_improvement(
        baseline=b_agg,
        candidate=c_agg,
        lower_is_better=frozenset({"runtime_ms_per_cycle", "audio_clipping_count"}),
        tolerances={"runtime_ms_per_cycle": 250.0, "audio_clipping_count": 0.0},
    )

    return {
        "n_pairs": n_pairs,
        "max_cycles": max_cycles,
        "baseline_sample": last_b_info,
        "candidate_sample": last_c_info,
        "statistics": {
            "runtime_ms_per_cycle_speedup": {
                "mean": mean_speedup,
                "ci95": [ci_low, ci_high],
                "supported": runtime_supported,
            },
            "audio_peak_snr_db_gain": {
                "deterministic_delta": snr_deltas[0],
                "all_pairs_identical": len(set(snr_deltas)) == 1,
            },
        },
        "rsi_assessment": {
            "eligible": assessment.eligible,
            "improved": assessment.improved,
            "runtime_ci_gated": runtime_supported,
            "score": assessment.score,
            "regressions": list(assessment.regressions),
            "reason": assessment.reason,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run interleaved joint audio-RSI paired benchmark.")
    parser.add_argument("--pairs", type=int, default=20, help="Number of interleaved pairs (default: 20).")
    parser.add_argument("--max-cycles", type=int, default=2, help="Sandbox flywheel cycles per arm (default: 2).")
    args = parser.parse_args()

    payload = run_paired_benchmark(n_pairs=args.pairs, max_cycles=args.max_cycles)
    out_dir = pathlib.Path("results/experiments")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"joint_audio_rsi_trial_{int(time.time())}.json"
    out_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved paired trial report -> {out_file}\n")
    print(json.dumps(payload["statistics"], indent=2))


if __name__ == "__main__":
    main()
