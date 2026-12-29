import pytest
from barrot_agent.rsi.integration import run_pending_hypothesis
from barrot_agent.rsi.loop import PROPOSALS, _TRANSFORM_PARAM, build_proposal
from barrot_agent.rsi.real_proposals import REAL_PROPOSALS
from barrot_agent.science.hypothesis_generator import generate_from_audio_mutations


def test_rung2_audio_proposals_registered_and_bounded():
    for key in ("gain_db", "stereo_width", "limiter_ceiling_db", "fade_seconds"):
        assert key in PROPOSALS
        assert key in _TRANSFORM_PARAM
    assert "gain_db" in REAL_PROPOSALS

    prop = build_proposal("gain_db", gain_db=1.5)
    out = prop.transform({"rms_dbfs": -18.0, "peak_dbfs": -1.2, "phase_correlation": 0.9, "clipping_count": 0})
    assert out["rms_dbfs"] == -16.5

    with pytest.raises(ValueError):
        build_proposal("gain_db", gain_db=99.0).transform({"rms_dbfs": -18.0})


def test_run_pending_hypothesis_executes_f2_audio_mutation(tmp_path):
    audio_hyps = generate_from_audio_mutations()
    target = next(h for h in audio_hyps if h.suggested_iv["name"] == "gain_db")
    pending = {
        "hypothesis_signature": target.signature,
        "hypothesis": target.hypothesis,
        "iv": target.suggested_iv,
    }
    res = run_pending_hypothesis(pending, n_trials=6, root=tmp_path)
    assert res["verdict"] in {"SUPPORTED", "REJECTED", "INCONCLUSIVE"}
    assert res["n_trials"] == 6
