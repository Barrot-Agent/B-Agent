"""Gate D & Experiment 5 tests for cross-domain transfer validation."""

from __future__ import annotations

from pathlib import Path
import pytest

from barrot_agent.ingestion.mmi_ledger import CHECKPOINT_SECRET_ENV, MMILedger
from barrot_agent.research.cross_domain_transfer import (
    evaluate_longevity_dataset,
    evaluate_populated_non_math_dataset,
)
from barrot_agent.research.millennium_claim_registry import EvidenceGrade
from barrot_agent.research.video_claim_intake import ResearchClaimLedger

ROOT = Path(__file__).resolve().parents[1]


def test_experiment_5_longevity_template_stays_unresolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(CHECKPOINT_SECRET_ENV, "test-secret-for-v41-gate-d")
    mmi = MMILedger(tmp_path / "mmi" / "execution_ledger.jsonl")
    res_ledger = ResearchClaimLedger(tmp_path / "research_claims.jsonl")

    result = evaluate_longevity_dataset(
        ROOT / "data" / "longevity_unified.json",
        research_ledger=res_ledger,
        mmi_ledger=mmi,
    )
    assert result["domain"] == "biology"
    assert result["evidence_grade"] == EvidenceGrade.UNRESOLVED.value
    assert result["validation_verdict"] == "TEMPLATE_OR_INSUFFICIENT_EMPIRICAL_DATA"
    assert result["written"] is True
    assert result["mmi_logged"] is True
    assert any("template=true" in o for o in result["unresolved_obligations"])
    assert mmi.verify_detailed(full=True)["ok"] is True

    # Idempotent repeat does not duplicate MMI or claim records
    repeat = evaluate_longevity_dataset(
        ROOT / "data" / "longevity_unified.json",
        research_ledger=res_ledger,
        mmi_ledger=mmi,
    )
    assert repeat["written"] is False
    assert repeat["mmi_logged"] is False


def test_experiment_5_populated_non_math_dataset_validates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(CHECKPOINT_SECRET_ENV, "test-secret-for-v41-gate-d2")
    mmi = MMILedger(tmp_path / "mmi" / "execution_ledger.jsonl")
    res_ledger = ResearchClaimLedger(tmp_path / "research_claims.jsonl")

    result = evaluate_populated_non_math_dataset(
        ROOT / "data" / "merge_conflict_unified.json",
        research_ledger=res_ledger,
        mmi_ledger=mmi,
    )
    assert result["domain"] == "software_engineering"
    assert result["evidence_grade"] == EvidenceGrade.COMPUTATIONALLY_CHECKED.value
    assert result["validation_verdict"] == "STRUCTURED_NON_MATH_DATA_PRESENT"
    assert result["total_items"] > 0
    assert result["mmi_logged"] is True
    assert mmi.verify_detailed(full=True)["ok"] is True
