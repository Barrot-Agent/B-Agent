"""Tests for the deterministic, LLM-free hypothesis generator."""
from barrot_agent.rsi.loop import PROPOSALS, ChangeProposal
from barrot_agent.science.hypothesis_generator import (
    generate_all,
    generate_from_composition_mutations,
    generate_from_failures,
    generate_from_mutations,
    score_hypothesis,
)


def test_generate_from_failures_with_reverted():
    result = generate_from_failures(["promoted", "reverted", "promoted"])
    assert len(result) >= 1
    assert all(h.source == "failure_analysis" for h in result)
    assert any("reverted" in h.hypothesis for h in result)
    assert all(h.suggested_iv == {"name": "delta_scale", "levels": [0.5, 1.0, 2.0]}
               for h in result)


def test_generate_from_failures_all_promoted():
    assert generate_from_failures(["promoted", "promoted"]) == []


def test_generate_from_mutations_with_proposals():
    result = generate_from_mutations(PROPOSALS)
    assert len(result) >= 3
    assert all(h.source == "mutation" for h in result)
    assert all(h.parent for h in result)
    assert {h.parent for h in result} == set(PROPOSALS)


def test_generate_from_mutations_empty():
    assert generate_from_mutations({}) == []


def test_score_hypothesis_novel():
    candidate = generate_from_mutations(PROPOSALS)[0]
    assert score_hypothesis(candidate, []) > 0.5


def test_generate_all_deduplicates():
    # A zero-valued parameter rescales to itself at 0.5x and 2.0x, producing a
    # genuine duplicate signature that generate_all must collapse.
    proposals = {
        "zero_delta": ChangeProposal(
            key="zero_delta",
            description="Set gain to 0 dB",
            transform=lambda metrics: metrics,
        )
    }
    result = generate_all(
        trial_history=["reverted", "reverted", "rejected_neutral"],
        proposals=proposals,
    )
    signatures = [h.signature for h in result]
    assert len(signatures) == len(set(signatures))
    assert sum(h.source == "failure_analysis" for h in result) == 2
    assert sum(h.source == "mutation" for h in result) == 1
    assert sum(h.source == "composition_mutation" for h in result) == (
        len(generate_from_composition_mutations()))
    assert sum(h.source == "audio_mutation" for h in result) >= 1


def test_determinism():
    history = {"single_first": ["promoted", "reverted"], "n": 2}
    first = generate_all(trial_history=history, proposals=PROPOSALS)
    second = generate_all(trial_history=history, proposals=PROPOSALS)
    assert [h.signature for h in first] == [h.signature for h in second]
    assert [h.hypothesis for h in first] == [h.hypothesis for h in second]
