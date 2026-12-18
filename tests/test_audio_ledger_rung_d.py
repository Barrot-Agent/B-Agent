from __future__ import annotations

from pathlib import Path
import pytest

from barrot_agent.science.audio_adapter import DspTransform, propose_dsp_candidates
from barrot_agent.science.audio_ledger import AudioLedgerEvent, AudioQualityLedger
from tests.test_audio_adapter_rung_c import _write_stereo_sine

def test_ledger_isolates_measurement_gate_from_human_and_llm_streams(tmp_path: Path) -> None:
    base_wav = tmp_path / "base.wav"
    _write_stereo_sine(base_wav, amp=0.25)
    cand = propose_dsp_candidates(
        base_wav=base_wav,
        work_dir=tmp_path / "renders",
        transforms=[DspTransform(gain_db=1.5, stereo_width=1.05, limiter_ceiling_db=-1.0)],
    )[0]

    ledger = AudioQualityLedger(tmp_path / "audio_ledger.jsonl")

    # HUMAN_VERDICT and LLM_JUDGE passes alone must NEVER promote a candidate
    ledger.append(AudioLedgerEvent(stream="HUMAN_VERDICT", proposal_hash=cand.proposal.proposal_hash, proposal_id=cand.proposal.proposal_id, passed=True, metrics={"listener": "sean"}))
    ledger.append(AudioLedgerEvent(stream="LLM_JUDGE", proposal_hash=cand.proposal.proposal_hash, proposal_id=cand.proposal.proposal_id, passed=True, metrics={"judge": "grok"}))
    assert ledger.can_promote_candidate(cand.proposal.proposal_hash) is False

    # Recording the objective MEASUREMENT_GATE unlocks promotion
    ledger.append(AudioLedgerEvent(
        stream="MEASUREMENT_GATE",
        proposal_hash=cand.proposal.proposal_hash,
        proposal_id=cand.proposal.proposal_id,
        passed=cand.passed,
        metrics={"rms_db": cand.rms_db, "phase_correlation": cand.phase_correlation, "clipping_count": cand.clipping_count},
    ))
    assert ledger.can_promote_candidate(cand.proposal.proposal_hash) is True
    assert len(ledger.read_stream("MEASUREMENT_GATE")) == 1
    assert len(ledger.read_stream("HUMAN_VERDICT")) == 1
    assert len(ledger.read_stream("LLM_JUDGE")) == 1

def test_ledger_rejects_unknown_stream() -> None:
    with pytest.raises(ValueError, match="Unsupported stream"):
        AudioLedgerEvent(stream="UNVERIFIED", proposal_hash="a" * 64, proposal_id="p-1", passed=True, metrics={})  # type: ignore[arg-type]
