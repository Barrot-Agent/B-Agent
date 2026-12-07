"""End-to-end proof: CCS -> self-bundle -> self-drop -> verified learning."""

from __future__ import annotations

from pathlib import Path

from barrot_agent.capability_synthesis import (
    CapabilityCatalog,
    CapabilityRecipe,
    CapabilityRequirement,
    CapabilitySynthesizer,
    SynthesisLearningLedger,
    TestCommand,
)
from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.orchestration.self_bundle import SelfBundler
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore
from tests.sandbox_support import StrictSandboxDouble


def test_ccs_result_survives_self_drop_and_feeds_verified_learning(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    skills = workspace / "skills"
    skills.mkdir()
    lessons = workspace / "verified_lessons.jsonl"
    mmi_path = workspace / "mmi_ledger.jsonl"

    engine = CapabilitySynthesizer(
        catalog=CapabilityCatalog(
            workspace=workspace,
            skills_root=skills,
            audit_path=workspace / "missing_audit.json",
        ),
        workspace=workspace,
        skills_root=skills,
        learning=SynthesisLearningLedger(workspace / "learning.jsonl"),
        verified_learning=VerifiedLearningStore(lessons),
        mmi_ledger_path=mmi_path,
        command_timeout=30,
        sandbox=StrictSandboxDouble(),
    )
    recipe = CapabilityRecipe(
        files={"probe.py": 'def probe():\n    return "OK"\n'},
        test_files={
            "tests/test_probe.py": (
                "import sys\n"
                "from pathlib import Path\n"
                "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
                "from probe import probe\n"
                'assert probe() == "OK"\n'
                'print("PASS")\n'
            )
        },
        test=TestCommand("python3", ("tests/test_probe.py",)),
        procedure=("Run the deterministic probe test.",),
    )
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="integration_probe",
            description="integration probe capability",
            recipe=recipe,
        )
    )
    assert report.verified is True
    assert MMILedger(mmi_path).verify() is True

    report_path = workspace / "ccs_report.json"
    report_path.write_text(report.content_hash(), encoding="utf-8")
    bundler = SelfBundler(
        workspace=workspace,
        learning_store=VerifiedLearningStore(lessons),
    )
    result = bundler.self_drop(
        target=workspace / "drop" / "v3.json",
        mission_id="M-V3-INTEGRATION",
        status="CHECKPOINTED",
        state={
            "capability": report.root_capability,
            "capability_status": report.status.value,
            "mmi_content_hash": report.mmi_result["content_hash"],
        },
        progress={"resolved": 1, "remaining_actions": len(report.next_actions)},
        artifacts=[report_path],
        dependencies=["skill:integration_probe"],
        tests=[
            {
                "command": recipe.test.display(),
                "passed": True,
                "exit_code": 0,
                "output": "PASS",
            }
        ],
        unresolved_issues=report.next_actions,
        next_actions=["continue with the verified capability"],
    )

    assert result.drop.integrity_verified is True
    assert result.recovery is not None
    assert result.recovery.continuation_confirmed is True
    assert result.learning_recorded is True
    assert Path(result.recovery.resume_checkpoint_path).is_file()

    stored = VerifiedLearningStore(lessons).read_all()
    assert len(stored) == 2
    joined = "\n".join(item["lesson"] for item in stored)
    assert "Capability integration_probe resolved" in joined
    assert "Self-bundle" in joined and "M-V3-INTEGRATION" in joined
