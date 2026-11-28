"""Assemble and sign a policy-v6 XRP model-readiness report.

The evaluator is a strict assembler, not a model trainer and not a bootstrap
runner. It maps an already-evaluated chronological walk-forward result plus a
``readiness_evidence`` envelope into the exact report schema verified by
``ForecastLedger.register_readiness_report``, signs the canonical document with
a caller-supplied Ed25519 key, and returns the canonical bytes and raw receipts.

It never invents readiness evidence. Missing, inconsistent, or non-passing
evidence fails closed with :class:`ReadinessEvaluationError`.

The input result must carry the standard walk-forward identity fields
(``asset``, ``venue``, ``horizon_seconds``, ``embargo_seconds``, ``status``,
``metrics``) and a ``readiness_evidence`` mapping (or the same keys at the top
level) with the evidence the ledger requires:

``candidate_model_id``, ``model_version``, ``baseline_model_version``,
``dataset_manifest``, ``raw_receipt_bytes``, ``training_sample_count``,
``out_of_sample_sample_count``, ``shadow_evaluation_sample_count``,
``out_of_sample_effective_sample_size``,
``shadow_evaluation_effective_sample_size``, the four evaluation-window
timestamps, ``leakage_check_status``, ``calibration_status``, ``drift_status``,
``shadow_evaluation_status``, ``weighted_calibration_error``,
``model_metrics``, ``baseline_metrics``, ``paired_uncertainty``,
``evaluation_data_cutoff_utc``, ``evaluation_completed_at_utc``,
``evaluator_version``, ``evaluation_code_sha256``, and
``evaluation_artifact_sha256``.

``paired_uncertainty`` must already have the policy-v6 shape produced by
``evaluate_candidate_readiness_uncertainty``. The generic
``evaluate_paired_block_bootstrap`` output is not accepted.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .forecast_ledger import HORIZONS, ForecastLedgerError, _validate_readiness_report
from .source_independence import canonical_independence_groups

__all__ = ["ReadinessEvaluationError", "produce_signed_readiness_report"]

_SCHEMA_VERSION = "barrot.xrp.model-readiness.v6"
_EVALUATION_TYPE = "chronological_walk_forward_model_evaluation"
_POLICY_ID = "xrp_forecast_readiness_v6"
_PURGE_POLICY = "training_start_and_outcome_available_by_cutoff_minus_embargo"
_EFFECTIVE_SAMPLE_SIZE_METHOD = "greedy_non_overlapping_target_intervals_v1"
_EVALUATOR_ATTESTATION_DOMAIN = b"BARROT_XRP_MODEL_READINESS_V6\0"
_REQUIRED_BASELINES = (
    "naive_class_prior",
    "momentum_sign",
    "mean_reversion_sign",
    "volatility_normal",
)
_MIN_SOURCE_GROUPS = 5
_MAX_WEIGHTED_CALIBRATION_ERROR = 0.05
_MIN_HORIZON_MULTIPLE = 10
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class ReadinessEvaluationError(ValueError):
    """The walk-forward result cannot support a policy-v6 readiness report."""


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReadinessEvaluationError(f"{field} must be a non-empty string")
    return value.strip()


def _mapping(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ReadinessEvaluationError(f"{field} must be a mapping")
    return value


def _integer(value: Any, field: str, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReadinessEvaluationError(f"{field} must be an integer")
    if minimum is not None and value < minimum:
        raise ReadinessEvaluationError(f"{field} must be at least {minimum}")
    return value


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ReadinessEvaluationError(f"{field} must be numeric, not boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ReadinessEvaluationError(f"{field} must be numeric") from exc
    if not math.isfinite(number) or number < 0:
        raise ReadinessEvaluationError(f"{field} must be finite and >= 0")
    return number


def _digest(value: Any, field: str) -> str:
    text = _text(value, field)
    if not _SHA256.fullmatch(text):
        raise ReadinessEvaluationError(f"{field} must be a lowercase SHA-256 digest")
    return text


def _utc(value: Any, field: str) -> datetime:
    text = _text(value, field)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReadinessEvaluationError(f"{field} is not valid ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ReadinessEvaluationError(f"{field} must include UTC timezone")
    return parsed.astimezone(timezone.utc)


def _format_utc(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _canonical_bytes(value: Any, field: str) -> bytes:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ReadinessEvaluationError(
            f"{field} is not canonical-JSON serializable"
        ) from exc


def _sha256_hex(value: Any, field: str) -> str:
    return hashlib.sha256(_canonical_bytes(value, field)).hexdigest()


def _string_list(value: Any, field: str) -> list[str]:
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(item, str) or not item.strip() for item in value)
    ):
        raise ReadinessEvaluationError(f"{field} must be a non-empty list of strings")
    cleaned = [item.strip() for item in value]
    if len(cleaned) != len(set(cleaned)):
        raise ReadinessEvaluationError(f"{field} contains duplicates")
    return cleaned


def _metrics_pair(value: Any, field: str) -> dict[str, float]:
    source = _mapping(value, field)
    return {
        "mean_brier_score": _number(
            source.get("mean_brier_score"), f"{field}.mean_brier_score"
        ),
        "mean_log_loss": _number(
            source.get("mean_log_loss"), f"{field}.mean_log_loss"
        ),
    }


def produce_signed_readiness_report(
    walk_forward_result: Mapping[str, Any],
    *,
    signing_key: Ed25519PrivateKey,
    key_id: str,
    asset: str,
    horizon_seconds: int,
) -> tuple[bytes, str, Mapping[str, bytes]]:
    """Return (canonical_report_bytes, receipt_id, raw_receipt_bytes)."""
    if not isinstance(signing_key, Ed25519PrivateKey):
        raise ReadinessEvaluationError("signing_key must be an Ed25519PrivateKey")
    key_id = _text(key_id, "key_id")
    asset = _text(asset, "asset").upper()
    horizon = _integer(horizon_seconds, "horizon_seconds")
    if horizon not in HORIZONS:
        raise ReadinessEvaluationError(f"horizon_seconds must be one of {HORIZONS}")

    result = _mapping(walk_forward_result, "walk_forward_result")
    result_asset = _text(result.get("asset"), "walk_forward_result.asset").upper()
    if result_asset != asset:
        raise ReadinessEvaluationError(
            f"walk_forward_result.asset {result_asset!r} does not match asset {asset!r}"
        )
    result_horizon = _integer(
        result.get("horizon_seconds"), "walk_forward_result.horizon_seconds"
    )
    if result_horizon != horizon:
        raise ReadinessEvaluationError(
            "walk_forward_result.horizon_seconds "
            f"{result_horizon} does not match {horizon}"
        )
    venue = _text(result.get("venue"), "walk_forward_result.venue")
    status = _text(result.get("status"), "walk_forward_result.status")
    if status != "SCORED":
        raise ReadinessEvaluationError(
            f"walk_forward_result.status is {status!r}; readiness requires 'SCORED'"
        )

    envelope_value = result.get("readiness_evidence")
    if envelope_value is None:
        envelope: Mapping[str, Any] = {}
    elif isinstance(envelope_value, Mapping):
        envelope = envelope_value
    else:
        raise ReadinessEvaluationError(
            "walk_forward_result.readiness_evidence must be a mapping"
        )

    def evidence(key: str) -> Any:
        if key in envelope:
            return envelope[key]
        return result.get(key)

    paired_uncertainty = _mapping(
        evidence("paired_uncertainty"), "readiness_evidence.paired_uncertainty"
    )
    if "out_of_sample" not in paired_uncertainty or "shadow_evaluation" not in paired_uncertainty:
        raise ReadinessEvaluationError(
            "readiness_evidence.paired_uncertainty is not policy-v6 shaped; supply "
            "the output of evaluate_candidate_readiness_uncertainty"
        )

    candidate_model_id = _text(
        evidence("candidate_model_id") or paired_uncertainty.get("candidate_model_id"),
        "readiness_evidence.candidate_model_id",
    )
    if candidate_model_id in _REQUIRED_BASELINES:
        raise ReadinessEvaluationError(
            "candidate_model_id must be distinct from every required baseline"
        )
    model_version = _text(
        evidence("model_version")
        or evidence("candidate_model_version")
        or paired_uncertainty.get("candidate_model_id"),
        "readiness_evidence.model_version",
    )
    if model_version != candidate_model_id:
        raise ReadinessEvaluationError(
            "paired_uncertainty candidate_model_id must equal the evaluated model_version"
        )
    baseline_model_version = _text(
        evidence("baseline_model_version") or result.get("model_version"),
        "readiness_evidence.baseline_model_version",
    )
    if model_version == baseline_model_version:
        raise ReadinessEvaluationError(
            "evaluated model_version must be distinct from baseline_model_version"
        )

    dataset = dict(
        _mapping(evidence("dataset_manifest"), "readiness_evidence.dataset_manifest")
    )
    if dataset.get("model_eligible") is not True:
        raise ReadinessEvaluationError("dataset_manifest.model_eligible must be true")
    if dataset.get("quality_status") != "verified":
        raise ReadinessEvaluationError(
            "dataset_manifest.quality_status must be 'verified'"
        )
    if dataset.get("asset") != asset:
        raise ReadinessEvaluationError(
            "dataset_manifest.asset must match the report asset"
        )
    if dataset.get("venue") != venue:
        raise ReadinessEvaluationError(
            "dataset_manifest.venue must match the walk-forward venue"
        )

    _string_list(dataset.get("feature_ids"), "dataset_manifest.feature_ids")
    source_ids = _string_list(dataset.get("source_ids"), "dataset_manifest.source_ids")
    feature_snapshot_ids = _string_list(
        dataset.get("feature_snapshot_ids"), "dataset_manifest.feature_snapshot_ids"
    )
    for index, snapshot_id in enumerate(feature_snapshot_ids):
        _digest(snapshot_id, f"dataset_manifest.feature_snapshot_ids[{index}]")

    receipts_value = dataset.get("raw_source_receipts")
    if not isinstance(receipts_value, list) or not receipts_value:
        raise ReadinessEvaluationError(
            "dataset_manifest.raw_source_receipts must be a non-empty list"
        )
    receipts = [
        _mapping(item, f"dataset_manifest.raw_source_receipts[{index}]")
        for index, item in enumerate(receipts_value)
    ]
    receipt_sources = {
        _text(
            receipt.get("source_id"),
            f"dataset_manifest.raw_source_receipts[{index}].source_id",
        )
        for index, receipt in enumerate(receipts)
    }
    if receipt_sources != set(source_ids):
        raise ReadinessEvaluationError(
            "dataset_manifest.source_ids must exactly match the raw receipt sources"
        )

    grouping_receipts = [
        {
            "independence_group": _text(
                receipt.get("independence_group"),
                f"dataset_manifest.raw_source_receipts[{index}].independence_group",
            ),
            "source_uri": _text(
                receipt.get("source_uri"),
                f"dataset_manifest.raw_source_receipts[{index}].source_uri",
            ),
        }
        for index, receipt in enumerate(receipts)
    ]
    try:
        groups = canonical_independence_groups(grouping_receipts)
    except ValueError as exc:
        raise ReadinessEvaluationError(
            f"dataset_manifest source lineage is invalid: {exc}"
        ) from exc
    if len(groups) < _MIN_SOURCE_GROUPS:
        raise ReadinessEvaluationError(
            "dataset_manifest needs at least "
            f"{_MIN_SOURCE_GROUPS} independent source groups"
        )
    declared_groups = _string_list(
        dataset.get("source_independence_groups"),
        "dataset_manifest.source_independence_groups",
    )
    if set(declared_groups) != set(groups):
        raise ReadinessEvaluationError(
            "dataset_manifest.source_independence_groups do not match the receipt lineage"
        )

    raw_receipt_bytes = _mapping(
        evidence("raw_receipt_bytes"), "readiness_evidence.raw_receipt_bytes"
    )
    validated_raw: dict[str, bytes] = {}
    for index, receipt in enumerate(receipts):
        receipt_id = _text(
            receipt.get("receipt_id"),
            f"dataset_manifest.raw_source_receipts[{index}].receipt_id",
        )
        digest = _digest(
            receipt.get("raw_content_sha256"),
            f"dataset_manifest.raw_source_receipts[{index}].raw_content_sha256",
        )
        raw_bytes = raw_receipt_bytes.get(receipt_id)
        if not isinstance(raw_bytes, bytes) or not raw_bytes:
            raise ReadinessEvaluationError(
                f"raw_receipt_bytes is missing exact bytes for receipt {receipt_id!r}"
            )
        if hashlib.sha256(raw_bytes).hexdigest() != digest:
            raise ReadinessEvaluationError(
                f"raw_receipt_bytes for receipt {receipt_id!r} do not match its SHA-256"
            )
        canonical_receipt = receipt.get("raw_receipt")
        if isinstance(canonical_receipt, Mapping):
            if canonical_receipt.get("raw_content_sha256") != digest:
                raise ReadinessEvaluationError(
                    f"receipt {receipt_id!r} canonical digest does not match its outer digest"
                )
            if canonical_receipt.get("payload_size_bytes") != len(raw_bytes):
                raise ReadinessEvaluationError(
                    f"receipt {receipt_id!r} payload_size_bytes does not match its raw bytes"
                )
        validated_raw[receipt_id] = raw_bytes
    extra_raw = set(raw_receipt_bytes) - set(validated_raw)
    if extra_raw:
        raise ReadinessEvaluationError(
            "raw_receipt_bytes contains unknown receipt IDs: "
            + repr(sorted(map(str, extra_raw)))
        )

    dataset_sha256 = _sha256_hex(dataset, "dataset_manifest")
    dataset_receipt_id = _text(
        evidence("dataset_receipt_id") or f"dataset-{dataset_sha256}",
        "readiness_evidence.dataset_receipt_id",
    )

    training_count = _integer(
        evidence("training_sample_count"), "training_sample_count", 100
    )
    out_of_sample_value = evidence("out_of_sample_sample_count")
    if out_of_sample_value is None:
        out_of_sample_value = result.get("out_of_sample_origin_count")
    out_of_sample_count = _integer(
        out_of_sample_value, "out_of_sample_sample_count", 100
    )
    shadow_count = _integer(
        evidence("shadow_evaluation_sample_count"),
        "shadow_evaluation_sample_count",
        100,
    )
    oos_effective_value = evidence("out_of_sample_effective_sample_size")
    if oos_effective_value is None:
        oos_effective_value = result.get("out_of_sample_effective_sample_size")
    oos_effective = _integer(
        oos_effective_value, "out_of_sample_effective_sample_size", _MIN_HORIZON_MULTIPLE
    )
    shadow_effective = _integer(
        evidence("shadow_evaluation_effective_sample_size"),
        "shadow_evaluation_effective_sample_size",
        _MIN_HORIZON_MULTIPLE,
    )

    def span(start_key: str, end_key: str, label: str) -> tuple[datetime, datetime]:
        start = _utc(evidence(start_key), start_key)
        end = _utc(evidence(end_key), end_key)
        if end <= start:
            raise ReadinessEvaluationError(f"{label} span end must follow its start")
        if (end - start).total_seconds() < horizon * _MIN_HORIZON_MULTIPLE:
            raise ReadinessEvaluationError(
                f"{label} span must cover at least {_MIN_HORIZON_MULTIPLE} forecast horizons"
            )
        return start, end

    oos_start, oos_end = span(
        "out_of_sample_start_utc", "out_of_sample_end_utc", "out-of-sample"
    )
    shadow_start, shadow_end = span(
        "shadow_evaluation_start_utc", "shadow_evaluation_end_utc", "shadow"
    )
    if shadow_start < oos_end:
        raise ReadinessEvaluationError(
            "shadow evaluation must follow the independent out-of-sample window"
        )

    leakage_check_status = _text(
        evidence("leakage_check_status"), "leakage_check_status"
    )
    if leakage_check_status != "PASS":
        raise ReadinessEvaluationError("leakage_check_status must be 'PASS'")
    calibration_status = _text(
        evidence("calibration_status"), "calibration_status"
    )
    if calibration_status != "PASS":
        raise ReadinessEvaluationError("calibration_status must be 'PASS'")
    drift_status = _text(evidence("drift_status"), "drift_status")
    if drift_status != "STABLE":
        raise ReadinessEvaluationError("drift_status must be 'STABLE'")
    shadow_evaluation_status = _text(
        evidence("shadow_evaluation_status"), "shadow_evaluation_status"
    )
    if shadow_evaluation_status != "PASS":
        raise ReadinessEvaluationError("shadow_evaluation_status must be 'PASS'")

    model_metrics_source = evidence("model_metrics")
    if model_metrics_source is None:
        result_metrics = _mapping(result.get("metrics"), "walk_forward_result.metrics")
        model_metrics_source = result_metrics.get(candidate_model_id)
        if model_metrics_source is None:
            raise ReadinessEvaluationError(
                "model_metrics is required when walk_forward_result.metrics has "
                "no candidate entry"
            )
    model_metrics = _metrics_pair(model_metrics_source, "model_metrics")

    baseline_metrics_source = evidence("baseline_metrics")
    if baseline_metrics_source is None:
        baseline_metrics_source = result.get("metrics")
    baseline_source_map = _mapping(baseline_metrics_source, "baseline_metrics")
    baseline_metrics: dict[str, dict[str, float]] = {}
    for baseline in _REQUIRED_BASELINES:
        if baseline not in baseline_source_map:
            raise ReadinessEvaluationError(
                f"baseline_metrics is missing {baseline!r}"
            )
        baseline_metrics[baseline] = _metrics_pair(
            baseline_source_map[baseline], f"baseline_metrics.{baseline}"
        )
    for baseline, metrics in baseline_metrics.items():
        if (
            model_metrics["mean_brier_score"] >= metrics["mean_brier_score"]
            or model_metrics["mean_log_loss"] >= metrics["mean_log_loss"]
        ):
            raise ReadinessEvaluationError(
                f"model must beat the {baseline} baseline on both Brier score "
                "and log loss"
            )

    weighted_calibration_error_value = evidence("weighted_calibration_error")
    if weighted_calibration_error_value is None and isinstance(
        model_metrics_source, Mapping
    ):
        calibration = model_metrics_source.get("calibration")
        if isinstance(calibration, Mapping):
            weighted_calibration_error_value = calibration.get(
                "weighted_calibration_error"
            )
    if weighted_calibration_error_value is None:
        raise ReadinessEvaluationError(
            "weighted_calibration_error is required (top-level or "
            "model_metrics.calibration)"
        )
    weighted_calibration_error = _number(
        weighted_calibration_error_value, "weighted_calibration_error"
    )
    if weighted_calibration_error > _MAX_WEIGHTED_CALIBRATION_ERROR:
        raise ReadinessEvaluationError(
            "weighted_calibration_error exceeds "
            f"{_MAX_WEIGHTED_CALIBRATION_ERROR}"
        )

    evaluation_data_cutoff_value = evidence("evaluation_data_cutoff_utc")
    if evaluation_data_cutoff_value is None:
        evaluation_data_cutoff_value = result.get("evaluation_as_of_utc")
    evaluation_data_cutoff = _utc(
        evaluation_data_cutoff_value, "evaluation_data_cutoff_utc"
    )
    evaluation_completed = _utc(
        evidence("evaluation_completed_at_utc"), "evaluation_completed_at_utc"
    )
    dataset_cutoff = _utc(
        dataset.get("data_cutoff_utc"), "dataset_manifest.data_cutoff_utc"
    )
    if evaluation_data_cutoff < dataset_cutoff:
        raise ReadinessEvaluationError(
            "evaluation data cutoff precedes the dataset manifest cutoff"
        )
    if evaluation_completed < evaluation_data_cutoff:
        raise ReadinessEvaluationError(
            "evaluation completion precedes its data cutoff"
        )
    if evaluation_completed < oos_end or evaluation_completed < shadow_end:
        raise ReadinessEvaluationError(
            "evaluation completion precedes an evaluated window"
        )

    evaluator_version = _text(evidence("evaluator_version"), "evaluator_version")
    evaluation_code_sha256 = _digest(
        evidence("evaluation_code_sha256"), "evaluation_code_sha256"
    )
    evaluation_artifact_sha256 = _digest(
        evidence("evaluation_artifact_sha256"), "evaluation_artifact_sha256"
    )
    evaluation_id = _text(
        evidence("evaluation_id")
        or f"{asset.lower()}-{horizon}-{model_version}-{dataset_sha256[:16]}",
        "evaluation_id",
    )

    attested_value = evidence("attested_at_utc")
    attested_at = (
        evaluation_completed
        if attested_value is None
        else _utc(attested_value, "attested_at_utc")
    )
    if attested_at < evaluation_completed:
        raise ReadinessEvaluationError(
            "attested_at_utc cannot precede evaluation completion"
        )

    embargo_value = evidence("embargo_seconds")
    if embargo_value is None:
        embargo_value = result.get("embargo_seconds")
    embargo = _integer(embargo_value, "embargo_seconds")
    if embargo < horizon:
        raise ReadinessEvaluationError(
            "embargo_seconds must be at least horizon_seconds"
        )
    purge_policy = evidence("purge_policy") or result.get("purge_policy")
    if purge_policy is not None and purge_policy != _PURGE_POLICY:
        raise ReadinessEvaluationError(f"purge_policy must be {_PURGE_POLICY!r}")
    effective_method = evidence("effective_sample_size_method") or result.get(
        "effective_sample_size_method"
    )
    if effective_method is not None and effective_method != _EFFECTIVE_SAMPLE_SIZE_METHOD:
        raise ReadinessEvaluationError(
            f"effective_sample_size_method must be {_EFFECTIVE_SAMPLE_SIZE_METHOD!r}"
        )

    report = {
        "schema_version": _SCHEMA_VERSION,
        "evaluation_type": _EVALUATION_TYPE,
        "status": "PASS",
        "policy_id": _POLICY_ID,
        "evaluation_id": evaluation_id,
        "model_version": model_version,
        "baseline_model_version": baseline_model_version,
        "asset": asset,
        "venue": venue,
        "horizon_seconds": horizon,
        "embargo_seconds": embargo,
        "purge_policy": _PURGE_POLICY,
        "dataset_receipt_id": dataset_receipt_id,
        "dataset_sha256": dataset_sha256,
        "dataset_manifest": dataset,
        "source_independence_group_count": len(groups),
        "training_sample_count": training_count,
        "out_of_sample_sample_count": out_of_sample_count,
        "shadow_evaluation_sample_count": shadow_count,
        "effective_sample_size_method": _EFFECTIVE_SAMPLE_SIZE_METHOD,
        "out_of_sample_effective_sample_size": oos_effective,
        "shadow_evaluation_effective_sample_size": shadow_effective,
        "out_of_sample_start_utc": _format_utc(oos_start),
        "out_of_sample_end_utc": _format_utc(oos_end),
        "shadow_evaluation_start_utc": _format_utc(shadow_start),
        "shadow_evaluation_end_utc": _format_utc(shadow_end),
        "leakage_check_status": leakage_check_status,
        "calibration_status": calibration_status,
        "drift_status": drift_status,
        "shadow_evaluation_status": shadow_evaluation_status,
        "weighted_calibration_error": weighted_calibration_error,
        "model_metrics": model_metrics,
        "baseline_metrics": baseline_metrics,
        "paired_uncertainty": dict(paired_uncertainty),
        "evaluation_data_cutoff_utc": _format_utc(evaluation_data_cutoff),
        "evaluation_completed_at_utc": _format_utc(evaluation_completed),
        "evaluator_id": key_id,
        "evaluator_version": evaluator_version,
        "evaluation_code_sha256": evaluation_code_sha256,
        "evaluation_artifact_sha256": evaluation_artifact_sha256,
    }

    try:
        _validate_readiness_report(report)
    except ForecastLedgerError as exc:
        raise ReadinessEvaluationError(
            f"assembled report fails policy v6: {exc}"
        ) from exc

    attestation_metadata = {
        "scheme": "Ed25519",
        "key_id": key_id,
        "attested_at_utc": _format_utc(attested_at),
    }
    signed_document = {"report": report, "attestation": attestation_metadata}
    signed_payload = _canonical_bytes(signed_document, "signed readiness payload")
    signed_payload_sha256 = hashlib.sha256(signed_payload).hexdigest()
    signature = signing_key.sign(
        _EVALUATOR_ATTESTATION_DOMAIN + bytes.fromhex(signed_payload_sha256)
    )

    signed_report = dict(report)
    signed_report["evaluator_attestation"] = {
        **attestation_metadata,
        "signed_payload_sha256": signed_payload_sha256,
        "signature_base64": base64.b64encode(signature).decode("ascii"),
    }
    report_bytes = _canonical_bytes(signed_report, "signed readiness report")
    report_sha256 = hashlib.sha256(report_bytes).hexdigest()
    receipt_id = f"readiness-{report_sha256}"
    return report_bytes, receipt_id, dict(validated_raw)
