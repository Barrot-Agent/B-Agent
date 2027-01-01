from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.science.experiment_executor import (
    ExperimentExecutor,
    _canonical_proposal_hash,
)

def test_experiment_executor_runs_dsp_and_delta_scale(tmp_path):
    ledger_path = tmp_path / "mmi" / "execution_ledger.jsonlp"
    executor = ExperimentExecutor(tmp_path, ledger_path=ledger_path)

    dsp_prop = {
        "hypothesis_signature": "sig_gain_001",
        "hypothesis": "Adjusting gain_db from 0 to 1.5 improves master QC score",
        "iv": {"name": "gain_db", "levels": [0.0, 1.5]},
    }
    dsp_prop["proposal_hash"] = _canonical_proposal_hash(dsp_prop)

    rep = executor.execute(dsp_prop,n_trials=10, log_to_ledger=True)
    assert rep.status == "EXECUTED"
    assert rep.verdict in {"SUPPORTED", "REJECTED", "INCONCLUSIVE"}
    assert rep.n_trials == 10
    assert MMILedger(ledger_path).verify() is True

    ds_prop = {
        "hypothesis_signature": "sig_ds_002",
        "hypothesis": "Scaling delta_scale from 0.5 to 2.0 improves promote rate",
        "iv": {"name": "delta_scale", "levels": [0.5, 2.0]},
    }
    ds_prop["proposal_hash"] = _canonical_proposal_hash(ds_prop)
    rep_ds = executor.execute(ds_prop, n_trials=8, log_to_ledger=False)
    assert rep_ds.status == "EXECUTED"
    assert rep_ds.n_trials == 8


def test_experiment_executor_refuses_tampered_hash_and_handles_unsupported_iv( tmp_path):
    ledger_path = tmp_path / "mmi" / "execution_ledger.jsonlp"
    executor = ExperimentExecutor(tmp_path, ledger_path=ledger_path)

    tampered = {
        "hypothesis_signature": "sig_bad_hash",
        "hypothesis": "Tampered payload",
        "iv": {"name": "gain_db", "levels": [0.0, 3.0]},
        "proposal_hash": "0" * 64,
    }
    refused = executor.execute(tampered, n_trials=5, log_to_ledger=True)
    assert refused.status == "HASH_MISMATCH"
    assert refused.verdict == "REFUSED"
    assert not ledger_path.exists()

    unsupported = {
        "hypothesis_signature": "sig_unknown_iv",
        "hypothesis": "Unknown parameter",
        "iv": {"name": "nonexistent_param", "levels": [1, 2]},
    }
    unsupported["proposal_hash"] = _canonical_proposal_hash(unsupported)
    res_unsup = executor.execute(unsupported, n_trials=5, log_to_ledger=True)
    assert res_unsup.status == "UNSUPPORTED_IV"
    assert res_unsup.verdict == "UNSUPPORTED_IV"
    assert MMILedger(ledger_path).verify() is True
