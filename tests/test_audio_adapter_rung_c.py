from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import pytest

from barrot_agent.mcp_pingpong import MCPPingPong
from barrot_agent.science.audio_adapter import (
    DspTransform,
    LocalWavAdapter,
    propose_dsp_candidates,
)


def _write_stereo_sine(path: Path, amp: float = 0.25, sr: int = 16000, frames: int = 4000) -> None:
    samples: list[int] = []
    for i in range(frames):
        l_val = int(round(amp * math.sin(2.0 * math.pi * 440.0 * i / sr) * 32767.0))
        r_val = int(round(amp * math.sin(2.0 * math.pi * 440.0 * i / sr + 0.15) * 32767.0))
        samples.extend([l_val, r_val])
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def test_dsp_transform_enforces_bounds() -> None:
    with pytest.raises(ValueError, match="gain_db"):
        DspTransform(gain_db=9.0)
    with pytest.raises(ValueError, match="stereo_width"):
        DspTransform(stereo_width=2.5)


def test_propose_dsp_candidates_renders_and_locks_proposal_hash(tmp_path: Path) -> None:
    base_wav = tmp_path / "base.wav"
    _write_stereo_sine(base_wav, amp=0.25)

    renders = propose_dsp_candidates(
        base_wav=base_wav,
        work_dir=tmp_path / "renders",
        transforms=[DspTransform(gain_db=1.5, stereo_width=1.05, limiter_ceiling_db=-1.0)],
        adapter=LocalWavAdapter(),
    )
    assert len(renders) == 1
    cand = renders[0]
    assert cand.output_wav.exists()
    assert cand.clipping_count == 0
    assert cand.phase_correlation >= 0.5
    assert cand.passed is True
    assert cand.proposal.verify_hash() is True

    # Verify MCPPingPong accepts the untampered candidate and rejects post-registration edits
    record = MCPPingPong().run(cand.proposal)
    assert record.proposal.proposal_hash == cand.proposal.proposal_hash
    cand.proposal.score = 0.01
    with pytest.raises(ValueError, match="proposal_hash mismatch"):
        MCPPingPong().run(cand.proposal)
