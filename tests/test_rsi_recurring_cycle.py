"""Tests for the recurring RSI cycle entry point."""
import json

import pytest

from barrot_agent.rsi import integration
from barrot_agent.rsi.integration import run_recurring_cycle


def test_run_recurring_cycle_returns_expected_shape(tmp_path):
    result = run_recurring_cycle(workspace=tmp_path, n_trials=2)
    for key in (
        "status",
        "hypothesis_source",
        "hypothesis",
        "verdict",
        "delta_promote",
        "ci95",
    ):
        assert key in result
    assert result["status"] == "ok"
    assert result["hypothesis_source"] in {"failure_analysis", "mutation"}
    assert result["hypothesis"]
    assert result["verdict"] in {"SUPPORTED", "REJECTED", "INCONCLUSIVE"}
    assert result["n_trials"] == 2


def test_run_recurring_cycle_appends_existing_results(tmp_path):
    exp = tmp_path / ".barrot" / "experiment_rsi_selection"
    exp.mkdir(parents=True)
    prior = {
        "n": 3,
        "single_first": ["promoted", "rejected_neutral", "promoted"],
        "try_all_pick_best": ["promoted", "promoted", "promoted"],
        "delta_promote": 0.0,
        "ci95": [0.0, 0.0],
    }
    (exp / "results.json").write_text(json.dumps(prior))

    result = run_recurring_cycle(workspace=tmp_path, n_trials=2)

    saved = json.loads((exp / "results.json").read_text())
    assert saved["n"] == 5
    assert saved["single_first"][:3] == prior["single_first"]
    assert saved["try_all_pick_best"][:3] == prior["try_all_pick_best"]
    assert len(saved["single_first"]) == 5
    assert result["n_trials"] == 5


def test_run_recurring_cycle_logs_proposal(tmp_path):
    run_recurring_cycle(workspace=tmp_path, n_trials=1)
    ledger = tmp_path / ".barrot" / "mmi" / "execution_ledger.jsonl"
    assert ledger.exists()
    events = [
        json.loads(line)["event"]
        for line in ledger.read_text().splitlines()
        if line.strip()
    ]
    assert "EXPERIMENT_PROPOSED" in events


def test_run_recurring_cycle_is_deterministic(tmp_path):
    first = run_recurring_cycle(workspace=tmp_path / "a", n_trials=2)
    second = run_recurring_cycle(workspace=tmp_path / "b", n_trials=2)
    assert first["delta_promote"] == second["delta_promote"]
    assert first["ci95"] == second["ci95"]
    assert first["verdict"] == second["verdict"]
    assert first["hypothesis"] == second["hypothesis"]


def test_run_recurring_cycle_rejects_invalid_n_trials(tmp_path):
    with pytest.raises(ValueError):
        run_recurring_cycle(workspace=tmp_path, n_trials=0)
    with pytest.raises(ValueError):
        run_recurring_cycle(workspace=tmp_path, n_trials=True)


def test_verdict_thresholds():
    assert integration._verdict(0.01, 0.2) == "SUPPORTED"
    assert integration._verdict(-0.2, -0.01) == "REJECTED"
    assert integration._verdict(-0.01, 0.01) == "INCONCLUSIVE"



def test_build_proposal_overrides_amount():
    from barrot_agent.rsi.loop import PROPOSALS, build_proposal
    base = {"phase_correlation": 0.9, "rms_dbfs": -20.0, "clipping_count": 3}
    t0 = PROPOSALS["widen_stereo"].transform(base)
    t1 = build_proposal("widen_stereo", amount=0.075).transform(base)
    assert t0["phase_correlation"] != t1["phase_correlation"]
    assert PROPOSALS["widen_stereo"].transform(base) == t0


def test_find_pending_empty(tmp_path):
    from barrot_agent.rsi.integration import find_pending_hypothesis
    assert find_pending_hypothesis(tmp_path / "ledger.jsonl") is None


def test_find_pending_roundtrip(tmp_path):
    import json
    from barrot_agent.rsi.integration import find_pending_hypothesis
    p = tmp_path / "ledger.jsonl"
    p.write_text(json.dumps({"event": "EXPERIMENT_PROPOSED", "payload": {
        "hypothesis_signature": "abc123", "hypothesis": "H",
        "iv": {"name": "widen_stereo", "levels": [0.15, 0.075]}}}) + "\n")
    assert find_pending_hypothesis(p)["hypothesis_signature"] == "abc123"
    with p.open("a") as f:
        f.write(json.dumps({"event": "EXPERIMENT_OUTCOME",
                            "payload": {"hypothesis_signature": "abc123"}}) + "\n")
    assert find_pending_hypothesis(p) is None


def test_run_pending_hypothesis_returns_verdict(tmp_path):
    from barrot_agent.rsi.integration import run_pending_hypothesis
    pending = {"hypothesis_signature": "deadbeef", "hypothesis": "H",
               "iv": {"name": "widen_stereo", "levels": [0.15, 0.075]},
               "proposal_id": "pid"}
    (tmp_path / ".barrot" / "mmi").mkdir(parents=True)
    r = run_pending_hypothesis(pending, n_trials=10, root=tmp_path)
    assert r["verdict"] in ("SUPPORTED", "REJECTED", "INCONCLUSIVE")
    assert r["n_trials"] == 10
    assert len(r["ci95"]) == 2


def test_cycle_dispatches_to_pending(tmp_path, monkeypatch):
    import json
    from barrot_agent.ingestion import mmi_ledger
    monkeypatch.setattr(mmi_ledger.MMILedger, "verify", lambda self: True)
    monkeypatch.setattr(mmi_ledger.MMILedger, "append", lambda self, *a, **kw: {})
    from barrot_agent.rsi.integration import run_recurring_cycle
    (tmp_path / ".barrot" / "mmi").mkdir(parents=True)
    (tmp_path / ".barrot" / "mmi" / "execution_ledger.jsonl").write_text(
        json.dumps({"event": "EXPERIMENT_PROPOSED", "payload": {
            "hypothesis_signature": "sig1",
            "hypothesis": "Scaling widen_stereo from 0.15 to 0.075 improves promote rate",
            "iv": {"name": "widen_stereo", "levels": [0.15, 0.075]},
            "proposal_id": "p1"}}) + "\n")
    r = run_recurring_cycle(workspace=str(tmp_path), n_trials=10)
    assert r.get("experiment") == "pending_hypothesis"
    assert r["hypothesis_tested"].startswith("Scaling widen_stereo")


def test_generate_all_excludes_resolved_signatures():
    from barrot_agent.science.hypothesis_generator import generate_all
    from barrot_agent.rsi.loop import PROPOSALS
    all_hyps = generate_all(proposals=PROPOSALS)
    assert len(all_hyps) >= 2
    first_sig = all_hyps[0].signature
    filtered = generate_all(proposals=PROPOSALS, exclude_signatures={first_sig})
    assert all(h.signature != first_sig for h in filtered)
    assert filtered[0].signature == all_hyps[1].signature


def test_resolved_signatures_helper(tmp_path):
    import json
    from barrot_agent.rsi.integration import resolved_signatures
    p = tmp_path / "execution_ledger.jsonl"
    assert resolved_signatures(p) == set()
    p.write_text(
        json.dumps({"event": "EXPERIMENT_PROPOSED", "payload": {"hypothesis_signature": "s1"}}) + "\n"
        + json.dumps({"event": "EXPERIMENT_OUTCOME", "payload": {"hypothesis_signature": "s1"}}) + "\n"
        + json.dumps({"event": "EXPERIMENT_PROPOSED", "payload": {"hypothesis_signature": "s2"}}) + "\n",
        encoding="utf-8",
    )
    assert resolved_signatures(p) == {"s1"}


def test_run_pending_hypothesis_delta_scale_and_unsupported_iv(tmp_path):
    from barrot_agent.rsi.integration import run_pending_hypothesis
    (tmp_path / ".barrot" / "mmi").mkdir(parents=True)
    r_scale = run_pending_hypothesis(
        {"hypothesis_signature": "sig_scale", "hypothesis": "Scale test",
         "iv": {"name": "delta_scale", "levels": [0.5, 1.0, 2.0]}, "proposal_id": "p_scale"},
        n_trials=10,
        root=tmp_path,
    )
    assert r_scale["verdict"] in ("SUPPORTED", "REJECTED", "INCONCLUSIVE")
    assert r_scale["n_trials"] == 10

    r_unsup = run_pending_hypothesis(
        {"hypothesis_signature": "sig_unsup", "hypothesis": "Unknown IV",
         "iv": {"name": "nonexistent_knob", "levels": [1, 2]}, "proposal_id": "p_unsup"},
        n_trials=10,
        root=tmp_path,
    )
    assert r_unsup["verdict"] == "UNSUPPORTED_IV"
