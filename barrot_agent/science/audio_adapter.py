"""Generator adapter and bounded DSP mutation proposals for audio mastering (Rung C)."""
from __future__ import annotations

import math
import struct
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from barrot_agent.mcp_pingpong import MCPProposal

GAIN_DB_BOUNDS = (-6.0, 6.0)
STEREO_WIDTH_BOUNDS = (0.0, 2.0)
LIMITER_CEILING_DB_BOUNDS = (-2.0, -0.5)
FADE_SECONDS_BOUNDS = (0.0, 5.0)


@dataclass(frozen=True)
class DspTransform:
    """Bounded DSP transformation parameters applied to a WAV render."""

    gain_db: float = 0.0
    stereo_width: float = 1.0
    limiter_ceiling_db: float = -1.0
    fade_seconds: float = 0.0

    def __post_init__(self) -> None:
        for name, val, (lo, hi) in (
            ("gain_db", self.gain_db, GAIN_DB_BOUNDS),
            ("stereo_width", self.stereo_width, STEREO_WIDTH_BOUNDS),
            ("limiter_ceiling_db", self.limiter_ceiling_db, LIMITER_CEILING_DB_BOUNDS),
            ("fade_seconds", self.fade_seconds, FADE_SECONDS_BOUNDS),
        ):
            if not (lo <= val <= hi):
                raise ValueError(f"{name}={val} outside bounds [{lo}, {hi}]")


@dataclass(frozen=True)
class CandidateRender:
    """Result of rendering and quality-scoring one DSP candidate."""

    proposal: MCPProposal
    transform: DspTransform
    output_wav: Path
    rms_db: float
    peak_db: float
    phase_correlation: float
    clipping_count: int
    passed: bool
    reasons: list[str] = field(default_factory=list)


class GeneratorAdapter(Protocol):
    """Pluggable interface for local WAV or remote audio generators."""

    adapter_name: str

    def render_candidate(self, base_wav: Path, transform: DspTransform, out_wav: Path) -> Path:
        ...


class LocalWavAdapter:
    """Deterministic 16-bit PCM WAV renderer applying bounded DSP transforms."""

    adapter_name = "LocalWavAdapter"

    def render_candidate(self, base_wav: Path, transform: DspTransform, out_wav: Path) -> Path:
        with wave.open(str(base_wav), "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            sr = wf.getframerate()
            n_frames = wf.getnframes()
            raw = wf.readframes(n_frames)
        if sampwidth != 2:
            raise ValueError(f"Expected 16-bit PCM WAV, got {sampwidth * 8}-bit")

        samples = list(struct.unpack(f"<{n_frames * n_channels}h", raw))
        gain_lin = 10.0 ** (transform.gain_db / 20.0)
        ceil_lin = 10.0 ** (transform.limiter_ceiling_db / 20.0)
        fade_frames = int(transform.fade_seconds * sr)

        out_samples: list[int] = []
        for frame_idx in range(n_frames):
            fade_scale = 1.0
            if fade_frames > 0:
                if frame_idx < fade_frames:
                    fade_scale = frame_idx / fade_frames
                elif frame_idx >= n_frames - fade_frames:
                    fade_scale = max(0.0, (n_frames - 1 - frame_idx) / fade_frames)

            if n_channels == 2:
                left = (samples[frame_idx * 2] / 32768.0) * gain_lin * fade_scale
                right = (samples[frame_idx * 2 + 1] / 32768.0) * gain_lin * fade_scale
                mid = 0.5 * (left + right)
                side = 0.5 * (left - right) * transform.stereo_width
                ch_vals = [mid + side, mid - side]
            else:
                ch_vals = [
                    (samples[frame_idx * n_channels + ch] / 32768.0) * gain_lin * fade_scale
                    for ch in range(n_channels)
                ]

            for v in ch_vals:
                clamped = max(-ceil_lin, min(ceil_lin, v))
                out_samples.append(int(round(max(-1.0, min(1.0, clamped)) * 32767.0)))

        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(n_channels)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(struct.pack(f"<{len(out_samples)}h", *out_samples))
        return out_wav


def evaluate_pcm_wav(wav_path: Path, min_phase: float = 0.5, rms_band: tuple[float, float] = (-24.0, -8.0)) -> tuple[float, float, float, int, bool, list[str]]:
    """Compute RMS dB, peak dB, phase correlation, clipping count, and hard-gate verdict."""
    with wave.open(str(wav_path), "rb") as wf:
        ch, sw, nf = wf.getnchannels(), wf.getsampwidth(), wf.getnframes()
        raw = wf.readframes(nf)
    if sw != 2 or nf == 0:
        raise ValueError("Invalid or empty 16-bit PCM WAV")
    vals = [s / 32768.0 for s in struct.unpack(f"<{nf * ch}h", raw)]
    sq_sum = sum(v * v for v in vals)
    peak = max(abs(v) for v in vals)
    clipping = sum(1 for v in vals if abs(v) >= 0.999)
    rms_db = 20.0 * math.log10(max(math.sqrt(sq_sum / len(vals)), 1e-12))
    peak_db = 20.0 * math.log10(max(peak, 1e-12))

    if ch == 2:
        l_vals, r_vals = vals[0::2], vals[1::2]
        num = sum(a * b for a, b in zip(l_vals, r_vals))
        den = math.sqrt(sum(a * a for a in l_vals) * sum(b * b for b in r_vals))
        phase = num / den if den > 0 else 1.0
    else:
        phase = 1.0

    reasons: list[str] = []
    if clipping > 0:
        reasons.append(f"clipping_count={clipping}")
    if phase < min_phase:
        reasons.append(f"phase_correlation={phase:.3f}<{min_phase}")
    if not (rms_band[0] <= rms_db <= rms_band[1]):
        reasons.append(f"rms_db={rms_db:.2f} outside {rms_band}")
    return rms_db, peak_db, phase, clipping, len(reasons) == 0, reasons


def propose_dsp_candidates(
    base_wav: Path,
    work_dir: Path,
    transforms: list[DspTransform] | None = None,
    adapter: GeneratorAdapter | None = None,
) -> list[CandidateRender]:
    """Generate SHA-256 hash-locked MCPProposal candidates and score each render."""
    active_adapter = adapter or LocalWavAdapter()
    grid = transforms or [
        DspTransform(gain_db=1.5, stereo_width=1.05, limiter_ceiling_db=-1.0),
        DspTransform(gain_db=2.5, stereo_width=1.10, limiter_ceiling_db=-1.0),
        DspTransform(gain_db=0.5, stereo_width=1.00, limiter_ceiling_db=-1.2),
    ]
    results: list[CandidateRender] = []
    for idx, tx in enumerate(grid):
        out_wav = work_dir / f"candidate_{idx:02d}.wav"
        active_adapter.render_candidate(base_wav, tx, out_wav)
        rms_db, peak_db, phase, clip, passed, reasons = evaluate_pcm_wav(out_wav)
        score = round(max(0.0, min(1.0, (phase * 0.5) + (0.5 if passed else 0.0))), 4)
        proposal = MCPProposal(
            server_id="local-audio-dsp",
            description=f"DSP candidate {idx}: gain={tx.gain_db}dB width={tx.stereo_width} ceil={tx.limiter_ceiling_db}dB",
            score=score,
            adapter_class=active_adapter.adapter_name,
            rationale=f"Bounded DSP mastering mutation (fade={tx.fade_seconds}s)",
            risks=["Excess gain or stereo widening could reduce mono phase"],
            mitigations=["Hard limiter ceiling and phase_correlation >= 0.5 gate"],
        )
        results.append(
            CandidateRender(
                proposal=proposal,
                transform=tx,
                output_wav=out_wav,
                rms_db=round(rms_db, 3),
                peak_db=round(peak_db, 3),
                phase_correlation=round(phase, 4),
                clipping_count=clip,
                passed=passed,
                reasons=reasons,
            )
        )
    return results


class BriefGeneratorAdapter:
    """GeneratorAdapter for composition-level generation via produce_variant.

    Unlike LocalWavAdapter (DSP on fixed WAV), renders a NEW track from a
    brief plus a composition mutation key from REAL_PROPOSALS.
    """

    def __init__(self, root: Path | str = "."):
        self.root = Path(root)

    def render_from_brief(self, brief_path, out_dir, mutation_key=None):
        """Render a new track from brief + optional composition mutation.

        Returns path to the rendered final.wav.
        """
        import json as _json
        from barrot_agent.creative.production_pipeline import produce_variant
        from barrot_agent.rsi.real_proposals import REAL_PROPOSALS

        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        if mutation_key is not None:
            if mutation_key not in REAL_PROPOSALS:
                raise KeyError(f"unknown mutation_key: {mutation_key}")
            prop = REAL_PROPOSALS[mutation_key]
            if "mutation_fn" not in prop:
                raise ValueError(f"{mutation_key} is not a composition mutation")
            brief_data = _json.loads(Path(brief_path).read_text())
            mutations = prop["mutation_fn"](brief_data)
        else:
            mutations = None

        produce_variant(brief_path, out_dir, mutations=mutations)
        return out_dir / "final.wav"

    def render_candidate(self, base_wav, transform, out_wav):
        """GeneratorAdapter protocol — routes via transform.mutation_key."""
        mutation_key = getattr(transform, "mutation_key", None)
        if mutation_key is None:
            raise ValueError("BriefGeneratorAdapter requires transform.mutation_key")
        brief_path = Path(base_wav).parent / "brief_resolved.json"
        if not brief_path.exists():
            raise FileNotFoundError(f"no brief_resolved.json beside {base_wav}")
        return self.render_from_brief(brief_path, Path(out_wav).parent, mutation_key=mutation_key)
