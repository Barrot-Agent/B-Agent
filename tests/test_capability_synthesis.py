"""CCS tests: construction, reuse, recursion, acquisition, and learning."""

from __future__ import annotations

from pathlib import Path

from barrot_agent.capability_synthesis import (
    AcquisitionResult,
    CapabilityCatalog,
    CapabilityRecipe,
    CapabilityRequirement,
    CapabilitySynthesizer,
    ResolutionStrategy,
    SynthesisLearningLedger,
    SynthesisStatus,
    TestCommand,
)
from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore
from tests.sandbox_support import StrictSandboxDouble


def _recipe(
    module: str = "probe",
    expected: str = "OK",
    test_expected: str | None = None,
) -> CapabilityRecipe:
    test_expected = expected if test_expected is None else test_expected
    test_file = (
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
        f"from {module} import probe\n"
        f"assert probe() == {test_expected!r}\n"
        'print("PASS")\n'
    )
    return CapabilityRecipe(
        files={f"{module}.py": f'def probe():\n    return {expected!r}\n'},
        test_files={"tests/test_probe.py": test_file},
        test=TestCommand("python3", ("tests/test_probe.py",)),
        procedure=("Run the deterministic probe test.",),
    )


def _engine(tmp_path: Path, **kwargs) -> CapabilitySynthesizer:
    skills = tmp_path / "skills"
    skills.mkdir(exist_ok=True)
    catalog = CapabilityCatalog(
        workspace=tmp_path,
        skills_root=skills,
        audit_path=tmp_path / "missing_audit.json",
    )
    return CapabilitySynthesizer(
        catalog=catalog,
        workspace=tmp_path,
        skills_root=skills,
        learning=SynthesisLearningLedger(tmp_path / "learning.jsonl"),
        verified_learning=VerifiedLearningStore(tmp_path / "verified_lessons.jsonl"),
        mmi_ledger_path=tmp_path / "mmi_ledger.jsonl",
        command_timeout=30,
        sandbox=kwargs.pop("sandbox", StrictSandboxDouble()),
        **kwargs,
    )


def test_construct_capability_writes_verified_skill_and_mmi_evidence(tmp_path):
    engine = _engine(tmp_path)
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="probe_cap",
            description="probe capability",
            recipe=_recipe(),
        )
    )

    assert report.status is SynthesisStatus.RESOLVED
    assert report.verified is True
    assert report.resolutions[-1].strategy is ResolutionStrategy.CONSTRUCT

    skill = tmp_path / "skills" / "probe_cap"
    assert (skill / "SKILL.md").is_file()
    assert (skill / "EVIDENCE.json").is_file()
    assert (skill / "tests" / "test_probe.py").is_file()
    metadata = (skill / "metadata.json").read_text(encoding="utf-8")
    assert '"status": "verified"' in metadata
    assert "PASS" in (tmp_path / "skills" / "SKILL-INDEX.md").read_text(encoding="utf-8")

    assert len(report.mmi_result["content_hash"]) == 64
    assert MMILedger(tmp_path / "mmi_ledger.jsonl").verify() is True
    assert report.ledger_record_hash
    assert report.learning_entry_id.startswith("sha256:")

    lessons = (tmp_path / "verified_lessons.jsonl").read_text(encoding="utf-8")
    assert "probe_cap" in lessons
    history = engine.learning.history("probe_cap")
    assert history[-1]["status"] == "RESOLVED"
    assert history[-1]["verified"] is True
    assert engine.learning.preferred_strategy(
        "probe_cap",
        [ResolutionStrategy.REUSE, ResolutionStrategy.CONSTRUCT],
    ) is ResolutionStrategy.CONSTRUCT


def test_failed_test_leaves_draft_and_records_failure(tmp_path):
    engine = _engine(tmp_path)
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="broken_cap",
            description="broken capability",
            recipe=_recipe(expected="OK", test_expected="WRONG"),
        )
    )

    assert report.status is SynthesisStatus.BLOCKED
    assert report.verified is False
    skill = tmp_path / "skills" / "broken_cap"
    metadata = (skill / "metadata.json").read_text(encoding="utf-8")
    assert '"status": "draft"' in metadata
    assert "FAIL" in (tmp_path / "skills" / "SKILL-INDEX.md").read_text(encoding="utf-8")

    history = engine.learning.history("broken_cap")
    assert history[-1]["status"] == "BLOCKED"
    assert history[-1]["verified"] is False
    assert history[-1]["tests"][0]["passed"] is False
    assert not (tmp_path / "verified_lessons.jsonl").exists()
    assert engine.learning.preferred_strategy(
        "broken_cap",
        [ResolutionStrategy.REUSE, ResolutionStrategy.CONSTRUCT],
    ) is ResolutionStrategy.REUSE

    rerun = engine.synthesize(
        CapabilityRequirement(
            capability_id="broken_cap",
            description="broken capability",
            recipe=_recipe(expected="OK", test_expected="WRONG"),
        )
    )
    assert rerun.status is SynthesisStatus.BLOCKED
    assert "not verified" in rerun.resolutions[-1].reason
    assert (tmp_path / "skills" / "broken_cap" / "EVIDENCE.json").is_file()


def test_existing_verified_skill_is_reused_without_writing(tmp_path):
    engine = _engine(tmp_path)
    skill = tmp_path / "skills" / "known_cap"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# SKILL: known_cap\n", encoding="utf-8")
    (skill / "metadata.json").write_text(
        '{"name": "known_cap", "version": "1.0.0", "status": "verified"}\n',
        encoding="utf-8",
    )

    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="known_cap",
            description="known capability",
            acceptance_tests=(TestCommand("python3", ("-c", "print('KNOWN_OK')")),),
        )
    )

    assert report.status is SynthesisStatus.RESOLVED
    assert report.verified is True
    assert report.resolutions[-1].strategy is ResolutionStrategy.REUSE
    assert report.resolutions[-1].skill_path == str(skill)
    assert not (tmp_path / "skills" / "SKILL-INDEX.md").exists()


def test_adapt_constructs_from_a_verified_base_capability(tmp_path):
    engine = _engine(tmp_path)
    engine.catalog.register(
        CapabilityRequirement(
            capability_id="base_cap",
            description="base capability",
            recipe=_recipe(module="base_probe"),
        )
    )
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="adapted_cap",
            description="adapted capability",
            strategy=ResolutionStrategy.ADAPT,
            recipe=_recipe(module="adapted_probe"),
            metadata={"adapt_from": "base_cap"},
        )
    )

    assert report.status is SynthesisStatus.RESOLVED
    assert report.verified is True
    assert [item.capability_id for item in report.resolutions] == [
        "base_cap",
        "adapted_cap",
    ]
    adapted = report.resolutions[-1]
    assert adapted.strategy is ResolutionStrategy.ADAPT
    assert "capability:base_cap" in [item.dependency_id for item in adapted.dependencies]
    assert adapted.evidence["strategy_evidence"] == "ADAPT"
    evidence = (tmp_path / "skills" / "adapted_cap" / "EVIDENCE.json").read_text(
        encoding="utf-8"
    )
    assert '"strategy": "ADAPT"' in evidence
    assert '"capability:base_cap"' in evidence


def test_adapt_without_base_capability_is_blocked(tmp_path):
    engine = _engine(tmp_path)
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="orphan_adapt",
            description="adapt with no base",
            strategy=ResolutionStrategy.ADAPT,
            recipe=_recipe(module="orphan_probe"),
            metadata={"adapt_from": "missing_base"},
        )
    )

    assert report.status is SynthesisStatus.BLOCKED
    assert report.resolutions[-1].strategy is ResolutionStrategy.ADAPT
    assert "missing_base" in report.resolutions[-1].reason


def test_recursive_dependency_is_constructed_before_parent(tmp_path):
    engine = _engine(tmp_path)
    engine.catalog.register(
        CapabilityRequirement(
            capability_id="dep_cap",
            description="dependency capability",
            recipe=_recipe(module="dep_probe"),
        )
    )
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="root_cap",
            description="root capability",
            dependencies=("capability:dep_cap",),
            recipe=_recipe(module="root_probe"),
        )
    )

    assert report.status is SynthesisStatus.RESOLVED
    assert report.verified is True
    assert [item.capability_id for item in report.resolutions] == ["dep_cap", "root_cap"]
    assert report.resolutions[-1].dependencies[0].satisfied is True
    assert (tmp_path / "skills" / "dep_cap" / "SKILL.md").is_file()
    assert (tmp_path / "skills" / "root_cap" / "SKILL.md").is_file()


def test_missing_dependency_blocks_parent_and_reports_target(tmp_path):
    engine = _engine(tmp_path)
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="blocked_cap",
            description="blocked capability",
            dependencies=("python:definitely_missing_barrot_package_xyz",),
            recipe=_recipe(),
        )
    )

    assert report.status is SynthesisStatus.BLOCKED
    assert report.verified is False
    resolution = report.resolutions[-1]
    assert resolution.dependencies[0].satisfied is False
    assert resolution.next_actions
    assert report.mmi_result["gaps"]
    assert report.mmi_result["acquisition_targets"]
    assert not (tmp_path / "skills" / "blocked_cap").exists()


def test_acquisition_requires_explicit_provider_and_allow_flag(tmp_path):
    engine = _engine(tmp_path)
    requirement = CapabilityRequirement(
        capability_id="acquired_cap",
        description="acquired capability",
        acceptance_tests=(TestCommand("python3", ("-c", "print('ACQUIRED_OK')")),),
        strategy=ResolutionStrategy.ACQUIRE,
    )
    blocked = engine.synthesize(requirement)
    assert blocked.status is SynthesisStatus.BLOCKED

    calls = []

    def acquirer(request):
        calls.append(request.capability_id)
        return AcquisitionResult(
            acquired=True,
            detail="local test provider",
            module="json",
            verified=True,
        )

    engine = _engine(tmp_path, acquirer=acquirer, allow_acquisition=True)
    report = engine.synthesize(requirement)
    assert report.status is SynthesisStatus.RESOLVED
    assert report.verified is True
    assert report.resolutions[-1].strategy is ResolutionStrategy.ACQUIRE
    assert calls == ["acquired_cap"]


def test_dependency_cycle_is_blocked_without_recursion_error(tmp_path):
    engine = _engine(tmp_path)
    engine.catalog.register(
        CapabilityRequirement(
            capability_id="cycle_a",
            description="cycle a",
            dependencies=("capability:cycle_b",),
            recipe=_recipe(module="cycle_a_probe"),
        )
    )
    engine.catalog.register(
        CapabilityRequirement(
            capability_id="cycle_b",
            description="cycle b",
            dependencies=("capability:cycle_a",),
            recipe=_recipe(module="cycle_b_probe"),
        )
    )

    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="cycle_a",
            description="cycle a",
            dependencies=("capability:cycle_b",),
            recipe=_recipe(module="cycle_a_probe"),
        )
    )

    assert report.status is SynthesisStatus.BLOCKED
    assert any("cycle" in item.reason for item in report.resolutions)
    assert not (tmp_path / "skills" / "cycle_a").exists()


def test_mmi_evidence_never_claims_independent_corroboration(tmp_path):
    engine = _engine(tmp_path)
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="evidence_cap",
            description="evidence capability",
            recipe=_recipe(),
        )
    )
    mmi = report.mmi_result
    assert mmi["evidence"]
    assert all(item["generated_by_barrot"] is True for item in mmi["evidence"])
    assert all(item["independent_sources"] == [] for item in mmi["evidence"])
    assert mmi["protocol_complete"] is False
    assert mmi["knowledge_complete"] is False
