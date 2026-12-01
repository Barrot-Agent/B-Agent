import hashlib
import json
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from barrot_agent.evolution import forecast_ledger, readiness_evaluator
from barrot_agent.evolution.forecast_ledger import ForecastLedger, ForecastLedgerError
from barrot_agent.evolution.readiness_evaluator import (
    ReadinessEvaluationError,
    produce_signed_readiness_report,
)
from barrot_agent.evolution.source_independence import canonical_independence_groups

ASSET = "XRP"
VENUE = "kraken:XRP/USD"
HORIZON = 3600
KEY_ID = "test-readiness-evaluator"
DATASET_CUTOFF = "2026-11-03T15:59:30Z"
CAPTURED_AT = "2026-11-03T15:59:35Z"
EVALUATION_CUTOFF = "2026-11-03T15:59:40Z"
EVALUATION_COMPLETED = "2026-11-03T16:00:30Z"
REGISTERED_AT = datetime(2026, 11, 3, 16, 1, 30, tzinfo=timezone.utc)
BASELINES = (
    "naive_class_prior",
    "momentum_sign",
    "mean_reversion_sign",
    "volatility_normal",
)
SOURCES = (
    (
        "kraken-001",
        "kraken.com",
        "https://api.kraken.com/0/public/Ticker?pair=XRPUSD",
        b'{"pair":"XRP/USD","mid":1.27}',
    ),
    (
        "macro-001",
        "fred.stlouisfed.org",
        "https://api.stlouisfed.org/fred/series/observations",
        b'{"series":"DFF","value":"4.00"}',
    ),
    (
        "coinbase-001",
        "coinbase.com",
        "https://api.exchange.coinbase.com/products/XRP-USD/ticker",
        b'{"product_id":"XRP-USD","price":"1.27"}',
    ),
    (
        "binance-001",
        "binance.com",
        "https://api.binance.com/api/v3/ticker/price?symbol=XRPUSDT",
        b'{"symbol":"XRPUSDT","price":"1.27"}',
    ),
    (
        "okx-001",
        "okx.com",
        "https://www.okx.com/api/v5/market/ticker?instId=XRP-USDT",
        b'{"instId":"XRP-USDT","last":"1.27"}',
    ),
)


def _canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _raw_receipt(source_id, group, uri, payload):
    digest = hashlib.sha256(payload).hexdigest()
    canonical_payload = {
        "source_id": source_id,
        "source_uri": uri,
        "captured_at_utc": CAPTURED_AT,
        "source_data_as_of_utc": DATASET_CUTOFF,
        "source_http_date": None,
        "raw_content_sha256": digest,
        "payload_size_bytes": len(payload),
        "raw_payload_path": f"raw/sha256/{digest}.json",
        "raw_bytes_retained": True,
        "raw_retention_reason": "",
        "model_eligible_source": True,
        "raw_only_reason": "",
    }
    receipt_id = hashlib.sha256(
        _canonical(canonical_payload).encode("utf-8")
    ).hexdigest()
    return (
        {
            "source_id": source_id,
            "receipt_id": receipt_id,
            "raw_content_sha256": digest,
            "raw_capture_status": "byte_complete",
            "raw_receipt_sha256_verified": True,
            "independence_group": group,
            "source_uri": uri,
            "source_data_as_of_utc": DATASET_CUTOFF,
            "captured_at_utc": CAPTURED_AT,
            "raw_receipt": {**canonical_payload, "receipt_id": receipt_id},
        },
        payload,
    )


def _dataset():
    receipts = []
    raw_receipt_bytes = {}
    for source_id, group, uri, payload in SOURCES:
        receipt, exact_bytes = _raw_receipt(source_id, group, uri, payload)
        receipts.append(receipt)
        raw_receipt_bytes[receipt["receipt_id"]] = exact_bytes
    groups = canonical_independence_groups(
        [
            {
                "independence_group": receipt["independence_group"],
                "source_uri": receipt["source_uri"],
            }
            for receipt in receipts
        ]
    )
    return (
        {
            "model_eligible": True,
            "quality_status": "verified",
            "asset": ASSET,
            "venue": VENUE,
            "feature_ids": ["xrp.spot.mid_price"],
            "feature_snapshot_ids": ["a" * 64],
            "source_ids": [source[0] for source in SOURCES],
            "source_independence_groups": groups,
            "raw_source_receipts": receipts,
            "data_cutoff_utc": DATASET_CUTOFF,
        },
        raw_receipt_bytes,
        groups,
    )


def _cadence():
    return {
        "cadence_seconds": 3600.0,
        "cadence_source": "declared",
        "max_gap_multiple": 1.5,
        "contiguous_segment_count": 1,
        "contiguous_segment_lengths": [200],
        "largest_contiguous_segment": 200,
        "valid_block_window_count": 196,
    }


def _comparison(groups, origins):
    return {
        "paired_origin_count": origins,
        "mean_brier_difference_vs_benchmark": -0.05,
        "mean_log_loss_difference_vs_benchmark": -0.10,
        "temporal_moving_block_bootstrap": {
            "status": "ESTIMATED",
            "confidence_level": 0.99375,
            "brier_difference_ci": [-0.08, -0.02],
            "log_loss_difference_ci": [-0.15, -0.04],
            "sampling_diagnostics": _cadence(),
            "log_loss_sampling_diagnostics": _cadence(),
        },
        "source_clustered_moving_block_bootstrap": {
            "status": "ESTIMATED",
            "confidence_level": 0.99375,
            "source_cluster_count": len(groups),
            "source_group_ids": list(groups),
            "minimum_origins_per_source_cluster": 5,
            "observed_minimum_origins_per_source_cluster": 40,
            "equal_cluster_weighted_mean_brier_difference": -0.05,
            "equal_cluster_weighted_mean_log_loss_difference": -0.10,
            "brier_difference_ci": [-0.08, -0.02],
            "log_loss_difference_ci": [-0.15, -0.04],
            "brier_sampling_diagnostics": {
                "status": "ESTIMATED",
                "source_cluster_count": len(groups),
                "source_group_ids": list(groups),
                "per_cluster": {group: _cadence() for group in groups},
            },
            "log_loss_sampling_diagnostics": {
                "status": "ESTIMATED",
                "source_cluster_count": len(groups),
                "source_group_ids": list(groups),
                "per_cluster": {group: _cadence() for group in groups},
            },
        },
    }


def _paired_uncertainty(model_version, groups, origins=200):
    return {
        "method": "paired_temporal_and_source_clustered_moving_block_bootstrap_v1",
        "sampling_policy": "non_circular_contiguous_time_blocks_v1",
        "candidate_model_id": model_version,
        "familywise_confidence_level": 0.95,
        "familywise_comparison_count": 8,
        "multiplicity_method": "bonferroni",
        "individual_confidence_level": 0.99375,
        "bootstrap_replicates": 10000,
        "block_length_origins": 5,
        "minimum_paired_origins": 100,
        "minimum_source_clusters": 5,
        "minimum_origins_per_source_cluster": 5,
        "out_of_sample": {
            "status": "PASS",
            "comparisons": {
                baseline: _comparison(groups, origins) for baseline in BASELINES
            },
        },
        "shadow_evaluation": {
            "status": "PASS",
            "comparisons": {
                baseline: _comparison(groups, origins) for baseline in BASELINES
            },
        },
    }


def _baseline_metrics():
    return {
        "naive_class_prior": {"mean_brier_score": 0.24, "mean_log_loss": 0.65},
        "momentum_sign": {"mean_brier_score": 0.22, "mean_log_loss": 0.61},
        "mean_reversion_sign": {"mean_brier_score": 0.23, "mean_log_loss": 0.63},
        "volatility_normal": {"mean_brier_score": 0.21, "mean_log_loss": 0.59},
    }


def _walk_forward_result(
    *,
    status="SCORED",
    candidate_model_id="xrp-test-v1",
    model_version="xrp-test-v1",
):
    dataset, raw_receipt_bytes, groups = _dataset()
    baseline_metrics = _baseline_metrics()
    evidence = {
        "candidate_model_id": candidate_model_id,
        "model_version": model_version,
        "baseline_model_version": "naive-frequency-v1",
        "dataset_manifest": dataset,
        "raw_receipt_bytes": raw_receipt_bytes,
        "training_sample_count": 1000,
        "out_of_sample_sample_count": 200,
        "shadow_evaluation_sample_count": 200,
        "out_of_sample_effective_sample_size": 200,
        "shadow_evaluation_effective_sample_size": 200,
        "out_of_sample_start_utc": "2026-10-01T00:00:00Z",
        "out_of_sample_end_utc": "2026-10-20T00:00:00Z",
        "shadow_evaluation_start_utc": "2026-10-20T00:00:00Z",
        "shadow_evaluation_end_utc": "2026-11-03T15:00:00Z",
        "leakage_check_status": "PASS",
        "calibration_status": "PASS",
        "drift_status": "STABLE",
        "shadow_evaluation_status": "PASS",
        "weighted_calibration_error": 0.02,
        "model_metrics": {"mean_brier_score": 0.15, "mean_log_loss": 0.42},
        "baseline_metrics": baseline_metrics,
        "paired_uncertainty": _paired_uncertainty(model_version, groups),
        "evaluation_data_cutoff_utc": EVALUATION_CUTOFF,
        "evaluation_completed_at_utc": EVALUATION_COMPLETED,
        "evaluator_version": "test-evaluator-v1",
        "evaluation_code_sha256": "c" * 64,
        "evaluation_artifact_sha256": "d" * 64,
    }
    return {
        "schema_version": "barrot.xrp.walk-forward.v1",
        "evaluation_type": "chronological_walk_forward",
        "status": status,
        "asset": ASSET,
        "venue": VENUE,
        "horizon_seconds": HORIZON,
        "embargo_seconds": HORIZON,
        "purge_policy": "training_start_and_outcome_available_by_cutoff_minus_embargo",
        "effective_sample_size_method": "greedy_non_overlapping_target_intervals_v1",
        "evaluation_as_of_utc": EVALUATION_CUTOFF,
        "out_of_sample_origin_count": 200,
        "out_of_sample_effective_sample_size": 200,
        "metrics": baseline_metrics,
        "readiness_evidence": evidence,
    }


def _key():
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private_key, {KEY_ID: public_key}


def _produce(result=None, *, key_id=KEY_ID):
    private_key, trusted = _key()
    report_bytes, receipt_id, raw_receipt_bytes = produce_signed_readiness_report(
        _walk_forward_result() if result is None else result,
        signing_key=private_key,
        key_id=key_id,
        asset=ASSET,
        horizon_seconds=HORIZON,
    )
    return report_bytes, receipt_id, raw_receipt_bytes, trusted


def _ledger(tmp_path, trusted):
    return ForecastLedger(
        tmp_path / "forecast_ledger.sqlite3",
        clock=lambda: REGISTERED_AT,
        trusted_evaluator_public_keys=trusted,
    )


def test_produces_canonical_signed_report_that_registers(tmp_path):
    report_bytes, receipt_id, raw_receipt_bytes, trusted = _produce()
    report = json.loads(report_bytes)

    assert report["schema_version"] == "barrot.xrp.model-readiness.v6"
    assert report["evaluation_type"] == "chronological_walk_forward_model_evaluation"
    assert report["status"] == "PASS"
    assert report["policy_id"] == "xrp_forecast_readiness_v6"
    assert report["evaluator_id"] == KEY_ID
    assert report["model_version"] == "xrp-test-v1"
    assert report["baseline_model_version"] == "naive-frequency-v1"
    assert report["dataset_sha256"] == hashlib.sha256(
        _canonical(report["dataset_manifest"]).encode("utf-8")
    ).hexdigest()
    assert report_bytes == _canonical(report).encode("utf-8")

    attestation = report["evaluator_attestation"]
    assert set(attestation) == {
        "scheme",
        "key_id",
        "signed_payload_sha256",
        "signature_base64",
        "attested_at_utc",
    }
    assert attestation["scheme"] == "Ed25519"
    assert attestation["key_id"] == KEY_ID
    assert attestation["attested_at_utc"] == "2026-11-03T16:00:30.000000Z"
    assert receipt_id == "readiness-" + hashlib.sha256(report_bytes).hexdigest()
    assert set(raw_receipt_bytes) == {
        receipt["receipt_id"]
        for receipt in report["dataset_manifest"]["raw_source_receipts"]
    }

    ledger = _ledger(tmp_path, trusted)
    registered = ledger.register_readiness_report(
        report_bytes,
        receipt_id=receipt_id,
        raw_receipt_bytes=raw_receipt_bytes,
    )
    assert registered == hashlib.sha256(report_bytes).hexdigest()


def test_report_is_deterministic():
    private_key, _ = _key()
    result = _walk_forward_result()
    first = produce_signed_readiness_report(
        result,
        signing_key=private_key,
        key_id=KEY_ID,
        asset=ASSET,
        horizon_seconds=HORIZON,
    )
    second = produce_signed_readiness_report(
        result,
        signing_key=private_key,
        key_id=KEY_ID,
        asset=ASSET,
        horizon_seconds=HORIZON,
    )
    assert first[0] == second[0]
    assert first[1] == second[1]


def test_tampered_report_body_fails_attestation(tmp_path):
    report_bytes, receipt_id, raw_receipt_bytes, trusted = _produce()
    report = json.loads(report_bytes)
    report["model_metrics"]["mean_brier_score"] = 0.01
    tampered_bytes = _canonical(report).encode("utf-8")
    assert tampered_bytes != report_bytes

    ledger = _ledger(tmp_path, trusted)
    with pytest.raises(ForecastLedgerError, match="payload hash"):
        ledger.register_readiness_report(
            tampered_bytes,
            receipt_id=receipt_id,
            raw_receipt_bytes=raw_receipt_bytes,
        )


def test_untrusted_signing_key_fails_verification(tmp_path):
    report_bytes, receipt_id, raw_receipt_bytes, _ = _produce()
    _, other_trusted = _key()

    ledger = _ledger(tmp_path, other_trusted)
    with pytest.raises(ForecastLedgerError, match="signature verification failed"):
        ledger.register_readiness_report(
            report_bytes,
            receipt_id=receipt_id,
            raw_receipt_bytes=raw_receipt_bytes,
        )


def test_attestation_domain_matches_ledger_contract():
    assert (
        readiness_evaluator._EVALUATOR_ATTESTATION_DOMAIN
        == forecast_ledger._EVALUATOR_ATTESTATION_DOMAIN
    )


def test_rejects_non_scored_walk_forward_result():
    result = _walk_forward_result(status="INSUFFICIENT_HISTORY")
    with pytest.raises(ReadinessEvaluationError, match="SCORED"):
        _produce(result)


def test_rejects_candidate_that_is_a_required_baseline():
    result = _walk_forward_result(
        candidate_model_id="momentum_sign", model_version="momentum_sign"
    )
    with pytest.raises(ReadinessEvaluationError, match="distinct from every required baseline"):
        _produce(result)


def test_rejects_generic_bootstrap_output():
    result = _walk_forward_result()
    result["readiness_evidence"]["paired_uncertainty"] = {
        "method": "paired_temporal_and_source_clustered_moving_block_bootstrap_v1",
        "benchmark_model_id": "naive_class_prior",
        "comparisons": {},
    }
    with pytest.raises(ReadinessEvaluationError, match="policy-v6 shaped"):
        _produce(result)


def test_rejects_missing_raw_receipt_bytes():
    result = _walk_forward_result()
    raw_receipt_bytes = result["readiness_evidence"]["raw_receipt_bytes"]
    raw_receipt_bytes.pop(next(iter(raw_receipt_bytes)))
    with pytest.raises(ReadinessEvaluationError, match="missing exact bytes"):
        _produce(result)


def test_rejects_model_that_does_not_beat_baselines():
    result = _walk_forward_result()
    result["readiness_evidence"]["model_metrics"] = {
        "mean_brier_score": 0.30,
        "mean_log_loss": 0.70,
    }
    with pytest.raises(ReadinessEvaluationError, match="must beat"):
        _produce(result)


def test_rejects_attestation_before_evaluation_completion():
    result = _walk_forward_result()
    result["readiness_evidence"]["attested_at_utc"] = "2026-11-03T16:00:00Z"
    with pytest.raises(ReadinessEvaluationError, match="precede evaluation completion"):
        _produce(result)


def test_rejects_evaluation_cutoff_before_dataset_cutoff():
    result = _walk_forward_result()
    result["readiness_evidence"]["evaluation_data_cutoff_utc"] = "2026-11-03T15:00:00Z"
    with pytest.raises(ReadinessEvaluationError, match="precedes the dataset"):
        _produce(result)


def test_accepts_top_level_evidence_keys():
    result = _walk_forward_result()
    result.update(result.pop("readiness_evidence"))
    report_bytes, _, _, _ = _produce(result)
    assert json.loads(report_bytes)["status"] == "PASS"
