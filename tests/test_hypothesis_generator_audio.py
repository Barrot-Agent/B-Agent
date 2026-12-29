from barrot_agent.science.hypothesis_generator import (
    generate_all,
    generate_from_audio_mutations,
)


def test_generate_from_audio_mutations_bounded_and_unique():
    hyps = generate_from_audio_mutations()
    assert len(hyps) == 12
    sigs = [h.signature for h in hyps]
    assert len(sigs) == len(set(sigs))
    assert all(h.source == "audio_mutation" for h in hyps)


def test_generate_all_includes_and_filters_audio_mutations():
    all_hyps = generate_all(trial_history=[], proposals={})
    audio_hyps = [h for h in all_hyps if h.source == "audio_mutation"]
    assert len(audio_hyps) == 12

    excluded = {audio_hyps[0].signature}
    filtered = generate_all(trial_history=[], proposals={}, exclude_signatures=excluded)
    assert all(h.signature not in excluded for h in filtered)
