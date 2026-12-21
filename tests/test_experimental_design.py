import json
from pathlib import Path

import pytest

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.science.experimental_design import (
    ExperimentDesignerError,
    ExperimentalDesigner,
    Variable,
)


def test_empty_hypothesis_raises():
    d = ExperimentalDesigner()
    with pytest.raises(ExperimentDesignerError):
        d.propose("")
    with pytest.raises(ExperimentDesignerError):
        d.propose("   ")


def test_explicit_iv_dv():
    d = ExperimentalDesigner()
    proposal = d.propose(
        "Higher context improves accuracy",
        iv=Variable("context", "context window", levels=[4000, 24000]),
        dvs=[Variable("accuracy", "match rate", unit="%")],
    )
    assert proposal.iv is not None
    assert proposal.iv.name == "context"
    assert len(proposal.iv.levels) == 2
    assert len(proposal.dvs) == 1
    assert proposal.dvs[0].unit == "%"
    assert proposal.needs_human_input is False
    assert proposal.statistical_test == "paired_block_bootstrap"
    assert proposal.sample_size_per_condition == 30


def test_missing_iv_marks_needs_human_input():
    d = ExperimentalDesigner()
    proposal = d.propose("Something vague happens elsewhere")
    assert proposal.needs_human_input is True
    assert any("IV" in w for w in proposal.warnings)


def test_three_levels_switches_stat_test():
    d = ExperimentalDesigner()
    proposal = d.propose(
        "More context is better",
        iv=Variable("context", "context window", levels=[4000, 12000, 24000]),
        dvs=[Variable("accuracy", "match rate", unit="%")],
    )
    assert proposal.statistical_test == "block_anova_or_kruskal"


def test_signature_deterministic():
    d = ExperimentalDesigner()
    p1 = d.propose(
        "Same hypothesis",
        iv=Variable("x", "d", levels=[1, 2]),
        dvs=[Variable("y", "d", unit="u")],
    )
    p2 = d.propose(
        "same hypothesis",
        iv=Variable("x", "d", levels=[1, 2]),
        dvs=[Variable("y", "d", unit="u")],
    )
    assert p1.hypothesis_signature == p2.hypothesis_signature


def test_cost_estimate_populated():
    d = ExperimentalDesigner()
    proposal = d.propose(
        "Higher context improves accuracy",
        iv=Variable("context", "context window", levels=[4000, 24000]),
        dvs=[Variable("accuracy", "match rate", unit="%")],
    )
    assert proposal.cost_estimate["n_conditions"] == 2
    assert proposal.cost_estimate["n_trials_per_condition"] == 30
    assert proposal.cost_estimate["total_trials"] == 60


def test_default_held_constant():
    d = ExperimentalDesigner()
    proposal = d.propose(
        "Test hypothesis",
        iv=Variable("x", "d", levels=[1, 2]),
        dvs=[Variable("y", "d", unit="u")],
    )
    joined = " ".join(proposal.held_constant).lower()
    assert "random seed" in joined
    assert "hardware" in joined


def test_brain_enrichment():
    def stub_brain(prompt):
        return json.dumps(
            {
                "iv": {
                    "name": "temperature",
                    "description": "sampling temp",
                    "levels": [0.1, 0.7],
                },
                "dvs": [
                    {
                        "name": "coherence",
                        "description": "human-rated",
                        "unit": "score",
                    }
                ],
            }
        )

    d = ExperimentalDesigner(brain=stub_brain)
    proposal = d.propose("Higher temperature hurts coherence")
    assert proposal.iv is not None
    assert proposal.iv.name == "temperature"
    assert len(proposal.dvs) == 1


def test_brain_failure_fallback():
    def bad_brain(prompt):
        raise RuntimeError("LLM is down")

    d = ExperimentalDesigner(brain=bad_brain)
    proposal = d.propose("Hypothesis without supplied IV")
    assert proposal.needs_human_input is True


def test_ledger_logging_and_prior(tmp_path):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    d = ExperimentalDesigner(ledger=ledger)
    proposal = d.propose(
        "Test logging flow",
        iv=Variable("x", "d", levels=[1, 2]),
        dvs=[Variable("y", "d", unit="u")],
    )
    record_hash = d.log_proposal(proposal)
    assert record_hash
    prior = d.query_prior(
        proposal.hypothesis, proposal.hypothesis_signature
    )
    assert len(prior) >= 1
    assert prior[0]["hypothesis_signature"] == proposal.hypothesis_signature


def test_propose_experiment_via_integration(tmp_path):
    """propose_experiment logs to MMI and returns proposal + record hash."""
    from barrot_agent.rsi.integration import propose_experiment

    result = propose_experiment(
        "Increasing batch size from 32 to 64 improves throughput",
        workspace=tmp_path,
    )
    assert result["ran"] is True
    assert result["outcome"] == "PROPOSAL_LOGGED"
    assert result["ledger_record_hash"]
    assert result["proposal"]["proposal_id"]
    ledger_file = tmp_path / ".barrot" / "mmi" / "execution_ledger.jsonl"
    assert ledger_file.exists()
    assert "EXPERIMENT_PROPOSED" in ledger_file.read_text()
