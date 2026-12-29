from __future__ import annotations

import json
from pathlib import Path

import pytest

from barrot_agent.inbound.skill_factory import (
    PromotionEvidence,
    SkillDraft,
    SkillFactoryError,
    check_promotion_eligibility,
    stage_candidate,
    validate_candidate,
)


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "barrot_agent" / "skills").mkdir(parents=True)
    (tmp_path / "barrot_agent" / "skills" / "SKILL-INDEX.md").write_text(
        "# SKILL-INDEX\n\n| skill name | version | status | test result | hash |\n"
        "|---|---|---|---|---|\n"
        "| debian-verify | 1.0.0 | draft | pending | abc |\n",
        encoding="utf-8",
    )
    (tmp_path / "runs" / "B-ACES").mkdir(parents=True)
    return tmp_path


def _draft(name: str = "sample-audit", version: str = "1.0.0", **overrides) -> SkillDraft:
    values = dict(
        name=name,
        version=version,
        description="Verify a file path and record a reproducible digest.",
        activation_conditions=("The user requests file existence or integrity verification.",),
        exclusion_conditions=("Do not use for file modification, deletion, or repair.",),
        required_inputs=("A repository-relative or absolute file path.",),
        procedure=("Check the path without changing it.", "Hash the file only after confirming it exists."),
        decision_rules=("Missing path -> MISSING; stop.", "Existing path and digest -> EXISTS_AND_HASHED."),
        expected_outputs=("Path, verdict, and SHA-256 digest when available.",),
        failure_recovery=("Permission or I/O errors -> UNVERIFIED; do not report MISSING.",),
        tool_dependencies=("Python standard library.",),
        security_requirements=("Read-only; never follow an untrusted path outside the requested scope.",),
        positive_examples=("Verify an existing source file.", "Verify an existing build artifact."),
        negative_examples=("Do not use when asked to edit or delete a file.",),
        test_references=("tests/test_baces_skill_factory.py",),
        replaced_task="Manual file existence and digest checks.",
        frequency_per_week=4,
        estimated_hours_saved_per_week=0.25,
        expected_failure_modes=("Missing path", "Permission denied", "Unreadable file"),
        source_refs=("B-ACES v1.0 sections 3, 5, 9, 10, and 13",),
    )
    values.update(overrides)
    return SkillDraft(**values)


def test_stage_candidate_isolated_and_does_not_modify_active_index(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    index = root / "barrot_agent" / "skills" / "SKILL-INDEX.md"
    before = index.read_bytes()
    receipt = stage_candidate(_draft(), root)
    candidate = root / receipt.path

    assert receipt.status == "CANDIDATE_NOT_ACTIVE"
    assert candidate.is_dir()
    assert (candidate / "SKILL.md").is_file()
    assert (candidate / "metadata.json").is_file()
    assert (candidate / "CHANGELOG.md").is_file()
    assert (candidate / "tests" / "test_01.md").is_file()
    assert index.read_bytes() == before
    metadata = json.loads((candidate / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["active"] is False
    assert metadata["status"] == "candidate"
    assert metadata["activation_test_status"] == "NOT_RUN"
    assert validate_candidate(candidate, root).valid


def test_active_skill_update_requires_matching_base_and_higher_version(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    with pytest.raises(SkillFactoryError, match="base_version must match"):
        stage_candidate(_draft("debian-verify", "1.1.0"), root)
    receipt = stage_candidate(_draft("debian-verify", "1.1.0", base_version="1.0.0"), root)
    assert (root / receipt.path).is_dir()


def test_stage_rejects_path_traversal_and_duplicate_candidates(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    with pytest.raises(SkillFactoryError, match="lowercase hyphenated slug"):
        stage_candidate(_draft("../escape"), root)
    stage_candidate(_draft(), root)
    with pytest.raises(SkillFactoryError, match="candidate already exists"):
        stage_candidate(_draft(), root)
    assert not (tmp_path / "escape").exists()


def test_validation_detects_candidate_tampering(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    receipt = stage_candidate(_draft(), root)
    candidate = root / receipt.path
    (candidate / "SKILL.md").write_text("tampered", encoding="utf-8")
    result = validate_candidate(candidate, root)
    assert not result.valid
    assert any("hash mismatch" in error or "SHA-256 mismatch" in error for error in result.errors)


def test_promotion_gate_requires_all_tests_review_and_explicit_approval(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    receipt = stage_candidate(_draft(), root)
    candidate = root / receipt.path
    incomplete = PromotionEvidence(
        test_status="PASS",
        activation_status="PASS",
        exclusion_status="PASS",
        real_case_status="PASS",
        regression_status="PASS",
        approved_by=None,
        approval_ref=None,
        independent_review_ref=None,
        candidate_sha256=receipt.candidate_sha256,
    )
    decision = check_promotion_eligibility(candidate, root, incomplete)
    assert not decision.eligible
    assert any("approval_ref is required" in blocker for blocker in decision.blockers)
    assert any("independent_review_ref is required" in blocker for blocker in decision.blockers)

    complete = PromotionEvidence(
        test_status="PASS",
        activation_status="PASS",
        exclusion_status="PASS",
        real_case_status="PASS",
        regression_status="PASS",
        approved_by="owner",
        approval_ref="approval-123",
        independent_review_ref="review-456",
        candidate_sha256=receipt.candidate_sha256,
    )
    eligible = check_promotion_eligibility(candidate, root, complete)
    assert eligible.eligible
    index = (root / "barrot_agent" / "skills" / "SKILL-INDEX.md").read_text(encoding="utf-8")
    assert "sample-audit" not in index


def test_draft_requires_two_positive_and_one_negative_example(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    with pytest.raises(SkillFactoryError, match="positive_examples requires at least 2"):
        stage_candidate(_draft(positive_examples=("Only one positive example",)), root)


def test_promotion_gate_rejects_evidence_for_a_different_candidate_hash(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    receipt = stage_candidate(_draft(), root)
    evidence = PromotionEvidence(
        test_status="PASS",
        activation_status="PASS",
        exclusion_status="PASS",
        real_case_status="PASS",
        regression_status="PASS",
        approved_by="owner",
        approval_ref="approval-123",
        independent_review_ref="review-456",
        candidate_sha256="0" * 64,
    )
    decision = check_promotion_eligibility(root / receipt.path, root, evidence)
    assert not decision.eligible
    assert "approval evidence is not bound to the current candidate hash" in decision.blockers


def test_validation_rejects_candidate_path_outside_candidate_root(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    outside = tmp_path / "outside-candidate"
    outside.mkdir()
    result = validate_candidate(outside, root)
    assert not result.valid
    assert "candidate path is outside B-ACES candidate root" in result.errors
