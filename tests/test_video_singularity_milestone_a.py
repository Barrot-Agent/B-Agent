"""Gate A & Experiment 4 tests for video register intake and evidence integrity."""

from __future__ import annotations

import json
import os
from pathlib import Path
import pytest

from barrot_agent.ingestion.mmi_ledger import CHECKPOINT_SECRET_ENV, MMILedger
from barrot_agent.research.millennium_claim_registry import (
    ClaimLedger,
    EvidenceGrade,
)
from barrot_agent.research.video_claim_intake import (
    ClaimIntakeError,
    GeneralResearchClaim,
    ResearchClaimLedger,
    ingest_video_register,
)

REGISTER_PATH = (
    Path(__file__).resolve().parents[1]
    / "brain_corpus"
    / "video_singularity_D8x9Fp0j_3g_register.json"
)


def _ledgers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(CHECKPOINT_SECRET_ENV, "test-secret-for-v41-gate-a")
    mmi = MMILedger(tmp_path / "mmi" / "execution_ledger.jsonl")
    mill = ClaimLedger(tmp_path / "millennium_claims.jsonl")
    res = ResearchClaimLedger(tmp_path / "research_claims.jsonl")
    return mmi, mill, res


def test_register_ingests_cleanly_and_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mmi, mill, res = _ledgers(tmp_path, monkeypatch)

    first = ingest_video_register(
        REGISTER_PATH,
        mmi_ledger=mmi,
        millennium_ledger=mill,
        research_ledger=res,
    )
    assert first["mmi_event_recorded"] is True
    assert first["rejected"] == []
    assert first["millennium_written"] == 3  # VS-001, VS-002, VS-007
    assert first["research_written"] == 10  # remaining non-Millennium claims
    assert "VS-010" in first["quarantined_claims"]
    assert "VS-013" in first["quarantined_claims"]

    # v4.1 HMAC checkpoint verification must succeed incrementally AND full-chain
    assert mmi.verify_detailed(full=False)["ok"] is True
    assert mmi.verify_detailed(full=True)["ok"] is True

    # Second ingestion of the identical register must produce ZERO duplicates
    second = ingest_video_register(
        REGISTER_PATH,
        mmi_ledger=mmi,
        millennium_ledger=mill,
        research_ledger=res,
    )
    assert second["mmi_event_recorded"] is False
    assert second["millennium_written"] == 0
    assert second["millennium_skipped"] == 3
    assert second["research_written"] == 0
    assert second["research_skipped"] == 10
    assert len(mill.list_claims()) == 3
    assert len(res.list_claims()) == 10


def test_weak_evidence_cannot_overwrite_stronger_positive_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, res = _ledgers(tmp_path, monkeypatch)
    strong = GeneralResearchClaim(
        claim_id="EXP4-001",
        domain="general_math",
        statement="Test theorem formalized in checker.",
        source_id="src-1",
        source_url="https://example.org/formal",
        source_title="Formal Proof",
        source_publisher="Verifier",
        evidence_grade=EvidenceGrade.FORMALIZED.value,
    )
    written, _ = res.record(strong, transition_reason="verified artifact")
    assert written is True

    # Attempt downgrade with weaker CLAIMED evidence — must be rejected
    weak = GeneralResearchClaim(
        claim_id="EXP4-001",
        domain="general_math",
        statement="Video assertion repeating claim.",
        source_id="src-2",
        source_url="https://youtu.be/D8x9Fp0j_3g",
        source_title="Video",
        source_publisher="YouTube",
        evidence_grade=EvidenceGrade.CLAIMED.value,
    )
    with pytest.raises(ClaimIntakeError, match="cannot overwrite stronger evidence"):
        res.record(weak, transition_reason="video mention")


def test_contradictory_evidence_is_preserved_non_linearly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, res = _ledgers(tmp_path, monkeypatch)
    initial = GeneralResearchClaim(
        claim_id="EXP4-002",
        domain="materials",
        statement="Candidate superconductor claim.",
        source_id="src-1",
        source_url="https://example.org/preprint",
        source_title="Preprint",
        source_publisher="Lab",
        evidence_grade=EvidenceGrade.PREPRINT_AVAILABLE.value,
    )
    res.record(initial)

    # Silent CHALLENGED without counterevidence/reason must fail
    silent = GeneralResearchClaim(
        claim_id="EXP4-002",
        domain="materials",
        statement="Candidate superconductor claim.",
        source_id="src-2",
        source_url="https://example.org/replication",
        source_title="Replication",
        source_publisher="Independent Lab",
        evidence_grade=EvidenceGrade.CHALLENGED.value,
    )
    with pytest.raises(ClaimIntakeError, match="requires counterevidence or reason"):
        res.record(silent)

    # Explicit CHALLENGED with counterevidence succeeds and preserves history
    challenged = GeneralResearchClaim(
        claim_id="EXP4-002",
        domain="materials",
        statement="Candidate superconductor claim.",
        source_id="src-2",
        source_url="https://example.org/replication",
        source_title="Replication",
        source_publisher="Independent Lab",
        evidence_grade=EvidenceGrade.CHALLENGED.value,
        counterevidence=["Independent replication failed to observe zero resistance"],
    )
    written, rec = res.record(challenged, transition_reason="failed replication")
    assert written is True
    assert rec["evidence_grade"] == EvidenceGrade.CHALLENGED.value
    assert [h["grade"] for h in rec["status_history"]] == [
        "PREPRINT_AVAILABLE",
        "CHALLENGED",
    ]


def test_accepted_recognized_requires_independent_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, res = _ledgers(tmp_path, monkeypatch)
    bad = GeneralResearchClaim(
        claim_id="EXP4-003",
        domain="astronomy",
        statement="New dwarf planet candidate.",
        source_id="src-1",
        source_url="https://example.org/claim",
        source_title="Claim",
        source_publisher="Video",
        evidence_grade=EvidenceGrade.ACCEPTED_RECOGNIZED.value,
        independent_review=[],
    )
    with pytest.raises(ClaimIntakeError, match="independent_review"):
        res.record(bad)


def test_poincare_4d_cannot_collapse_into_clay_3d(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mmi, mill, res = _ledgers(tmp_path, monkeypatch)
    bad_register = {
        "source": {
            "video_id": "TEST",
            "url": "https://example.org/video",
            "title": "Test Video",
            "creator": "Test",
            "published_date": "2027-01-01",
            "transcript_status": "TEST",
        },
        "primary_sources": [],
        "claims": [
            {
                "claim_id": "BAD-P4D",
                "timestamp": "10:00",
                "domain": "millennium_math",
                "registry_target": "millennium_claim_registry",
                "problem_id": "poincare_conjecture",
                "statement": "Claimed proof of the 4-dimensional smooth Poincare conjecture.",
                "theorem_scope": "4D smooth Poincare",
                "evidence_grade": "CLAIMED",
            }
        ],
    }
    reg_file = tmp_path / "bad_reg.json"
    reg_file.write_text(json.dumps(bad_register), encoding="utf-8")
    summary = ingest_video_register(
        reg_file,
        mmi_ledger=mmi,
        millennium_ledger=mill,
        research_ledger=res,
    )
    assert summary["millennium_written"] == 0
    assert len(summary["rejected"]) == 1
    assert "4D smooth" in summary["rejected"][0]["error"]


def test_register_transcript_gap_and_caveats_are_explicit() -> None:
    data = json.loads(REGISTER_PATH.read_text(encoding="utf-8"))
    assert data["source"]["transcript_status"] == "UNAVAILABLE_METADATA_AND_CHAPTERS_ONLY"
    assert len(data["chapters"]) == 17
    assert any("5 of 8" in c for c in data["video_disclosures_and_caveats"])
    assert any("unconfirmed" in c.lower() for c in data["video_disclosures_and_caveats"])
