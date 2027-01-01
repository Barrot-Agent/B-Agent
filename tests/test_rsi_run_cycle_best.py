from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget
from barrot_agent.rsi.loop import RSILoop, PROPOSALS


def test_run_cycle_best_tries_all_and_picks_highest(tmp_path, monkeypatch):
    baseline = {"rms_dbfs": -18.0, "phase_correlation": 0.85, "clipping_count": 0}
    loop = RSILoop(
        baseline, Budget(), MMILedger(tmp_path / "l.jsonl"), approval_granted=True
    )

    calls = []

    def fake_run_cycle(key, current):
        calls.append(key)
        outcomes = {
            "increase_gain": {"outcome": "reverted", "proposal_key": key},
            "widen_stereo": {"outcome": "promoted", "proposal_key": key},
            "reduce_clipping": {"outcome": "rejected_neutral", "proposal_key": key},
        }
        return outcomes.get(key, {"outcome": "no_proposal", "proposal_key": key})

    monkeypatch.setattr(loop, "run_cycle", fake_run_cycle)
    result = loop.run_cycle_best(dict(baseline))

    assert set(calls) == set(PROPOSALS.keys()), f"expected all: {calls}"
    assert result["outcome"] == "promoted"
    assert result["proposal_key"] == "widen_stereo"


def test_run_cycle_best_all_reverted(tmp_path, monkeypatch):
    baseline = {"rms_dbfs": -18.0}
    loop = RSILoop(
        baseline, Budget(), MMILedger(tmp_path / "l2.jsonl"), approval_granted=True
    )

    def fake_run_cycle(key, current):
        return {"outcome": "reverted", "proposal_key": key}

    monkeypatch.setattr(loop, "run_cycle", fake_run_cycle)
    result = loop.run_cycle_best(dict(baseline))
    assert result["outcome"] == "reverted"
