"""Self-bundling, self-drop, recovery, and secret-protection tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from barrot_agent.orchestration.bundle_evidence import content_sha256
from barrot_agent.orchestration.bundle_lifecycle import BundleLifecycleStore
from barrot_agent.orchestration.self_bundle import (
    RecoveryResult,
    SelfBundleError,
    SelfBundler,
    checkpoint_fingerprint,
    redact_secrets,
)
from barrot_agent.orchestration.shared_runtime import DurableStateStore
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore
from barrot_agent.termux import TermuxBridge


class _Review:
    def to_dict(self):
        return {"valid": True, "quality_score": 100, "fingerprint": "sha256:test", "findings": []}


class _Plan:
    status = "READY_FOR_EXECUTION_REVIEW"
    bundle = {"bundle_id": "lifecycle-test"}
    review = _Review()
    attempts = [{"kind": "draft", "accepted": True}]


def test_self_drop_round_trip_restores_checkpoint_and_redacts_secrets(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    artifact = workspace / "artifact.txt"
    artifact.write_text("bundle artifact\n", encoding="utf-8")
    (workspace / ".env").write_text(
        "OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz123456\n",
        encoding="utf-8",
    )

    bundler = SelfBundler(workspace=workspace)
    bundle = bundler.create_bundle(
        mission_id="M-SELF-DROP",
        status="IN_PROGRESS",
        state={
            "phase": "build",
            "api_key": "sk-abcdefghijklmnopqrstuvwxyz123456",
            "nested": {"password": "do-not-leak"},
        },
        progress={"done": 3, "total": 5},
        artifacts=[artifact, ".env"],
        dependencies=["python:json", "skill:debian-verify"],
        tests=[
            {
                "command": "python -m pytest tests/test_probe.py -q",
                "passed": True,
                "exit_code": 0,
                "output": "1 passed",
                "duration_ms": 12,
            }
        ],
        unresolved_issues=["one probe still fails"],
        next_actions=["fix the probe", "rerun the mission"],
    )

    assert bundle.state["api_key"] == "[REDACTED]"
    assert bundle.state["nested"]["password"] == "[REDACTED]"
    assert bundle.checkpoint["fingerprint"] == checkpoint_fingerprint(bundle.checkpoint)
    assert bundle.manifest["artifact_count"] == 2
    assert bundle.manifest["embedded_artifact_count"] == 1
    assert bundle.manifest["redactions"] >= 2
    env_artifact = next(item for item in bundle.artifacts if item.path == ".env")
    assert env_artifact.embedded is False
    assert "sensitive path withheld" in env_artifact.withheld_reason

    serialized = bundle.serialized()
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in serialized
    assert "do-not-leak" not in serialized
    assert "OPENAI_API_KEY=sk-" not in serialized

    target = workspace / "drop" / "bundle.json"
    receipt = bundler.write_bundle(bundle, target)
    assert receipt.integrity_verified is True
    assert receipt.content_hash == receipt.delivered_hash == receipt.readback_hash
    assert target.is_file()
    assert "sk-" not in target.read_text(encoding="utf-8")

    store = DurableStateStore(workspace, "self_bundle_test")
    recovery = bundler.restore(target, state_store=store)
    assert recovery.restored is True
    assert recovery.continuation_confirmed is True
    assert recovery.next_actions == ("fix the probe", "rerun the mission")
    assert Path(recovery.checkpoint_path).is_file()
    assert Path(recovery.resume_checkpoint_path).is_file()
    saved = json.loads(Path(recovery.checkpoint_path).read_text(encoding="utf-8"))
    assert saved["fingerprint"] == bundle.checkpoint["fingerprint"]
    resume = json.loads(Path(recovery.resume_checkpoint_path).read_text(encoding="utf-8"))
    assert resume["payload"]["restored_from_bundle"] == bundle.bundle_id


def test_self_drop_convenience_combines_package_delivery_and_recovery(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    artifact = workspace / "progress.md"
    artifact.write_text("# progress\n", encoding="utf-8")

    bundler = SelfBundler(workspace=workspace)
    result = bundler.self_drop(
        target=workspace / "self_drop.json",
        mission_id="M-CONVENIENCE",
        state={"phase": "verify"},
        progress={"done": 1},
        artifacts=[artifact],
        next_actions=["continue"],
    )

    assert result.drop.integrity_verified is True
    assert result.recovery is not None
    assert result.recovery.restored is True
    assert result.recovery.continuation_confirmed is True
    assert result.learning_recorded is True

    lessons = VerifiedLearningStore(
        workspace / "data" / "evolution" / "verified_lessons.jsonl"
    ).read_all()
    assert len(lessons) == 1
    assert "M-CONVENIENCE" in lessons[0]["lesson"]
    assert "delivered, read back, and restored" in lessons[0]["lesson"]


def test_self_drop_does_not_record_unverified_recovery(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    bundler = SelfBundler(workspace=workspace)
    monkeypatch.setattr(
        bundler,
        "restore",
        lambda *args, **kwargs: RecoveryResult(
            bundle_id="M-UNVERIFIED",
            restored=False,
            continuation_confirmed=False,
            checkpoint_path="",
            resume_checkpoint_path="",
            checkpoint_fingerprint="",
            next_actions=(),
            reason="forced failure",
        ),
    )
    result = bundler.self_drop(
        target=workspace / "unverified.json",
        mission_id="M-UNVERIFIED",
        state={"phase": "verify"},
    )

    assert result.drop.integrity_verified is True
    assert result.recovery is not None
    assert result.recovery.continuation_confirmed is False
    assert result.learning_recorded is False
    assert not (
        workspace / "data" / "evolution" / "verified_lessons.jsonl"
    ).exists()


def test_tampering_is_detected_by_hash_chain(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "artifact.txt").write_text("original\n", encoding="utf-8")
    bundler = SelfBundler(workspace=workspace)
    bundle = bundler.create_bundle(
        mission_id="M-TAMPER",
        artifacts=["artifact.txt"],
        state={"phase": "build"},
    )
    target = workspace / "bundle.json"
    assert bundler.write_bundle(bundle, target).integrity_verified is True

    data = json.loads(target.read_text(encoding="utf-8"))
    data["state"]["phase"] = "tampered"
    target.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    result = bundler.verify_bundle_file(target)
    assert result.verified is False
    assert "bundle_hash" in result.reason

    data = json.loads(target.read_text(encoding="utf-8"))
    data["state"]["phase"] = "build"
    data["artifacts"][0]["content"] = "tampered\n"
    body = dict(data)
    body.pop("bundle_hash", None)
    data["bundle_hash"] = content_sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    )
    target.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    result = bundler.verify_bundle_file(target)
    assert result.verified is False
    assert "embedded artifact hash mismatch" in result.reason


def test_restore_rejects_corrupt_checkpoint(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    bundler = SelfBundler(workspace=workspace)
    bundle = bundler.create_bundle(mission_id="M-CORRUPT", state={"phase": "build"})
    data = bundle.to_dict()
    data["checkpoint"]["payload"]["state"]["phase"] = "corrupted"
    body = dict(data)
    body.pop("bundle_hash", None)
    data["bundle_hash"] = content_sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    )

    recovery = bundler.restore(data)
    assert recovery.restored is False
    assert recovery.continuation_confirmed is False
    assert "fingerprint" in recovery.reason


def test_json_artifact_secret_values_are_redacted(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "config.json").write_text(
        '{"service": "probe", "api_key": "sk-abcdefghijklmnopqrstuvwxyz123456", '
        '"nested": {"token": "plain-token-value"}}\n',
        encoding="utf-8",
    )
    bundler = SelfBundler(workspace=workspace)
    bundle = bundler.create_bundle(mission_id="M-JSON-SECRET", artifacts=["config.json"])
    artifact = bundle.artifacts[0]
    assert artifact.embedded is True
    assert artifact.redacted is True
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in artifact.content
    assert "plain-token-value" not in artifact.content
    assert "[REDACTED" in artifact.content


def test_deliver_bundle_action_is_reused_for_python_artifacts(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    bundler = SelfBundler(workspace=workspace)
    target = workspace / "generated.py"
    result = bundler.drop_python_artifact(
        path=target,
        content='def probe():\n    return "OK"\n',
    )
    assert result.success is True
    assert target.is_file()
    assert "sha256:" in result.output

    invalid = bundler.drop_python_artifact(
        path=workspace / "invalid.py",
        content="def broken(:\n",
    )
    assert invalid.success is False
    assert not (workspace / "invalid.py").exists()


def test_artifact_path_escape_is_rejected(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n", encoding="utf-8")
    bundler = SelfBundler(workspace=workspace)
    with pytest.raises(SelfBundleError, match="escapes workspace"):
        bundler.collect_artifact(outside)


def test_symlink_escape_is_rejected(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n", encoding="utf-8")
    link = workspace / "link.txt"
    link.symlink_to(outside)
    bundler = SelfBundler(workspace=workspace)
    with pytest.raises(SelfBundleError, match="escapes workspace"):
        bundler.collect_artifact(link)


def test_termux_read_text_enforces_workspace_boundary(tmp_path):
    bridge = TermuxBridge(allowed_roots=(str(tmp_path),))
    inside = tmp_path / "inside.txt"
    inside.write_text("inside\n", encoding="utf-8")
    read = bridge.read_text(path=str(inside))
    assert read.success is True
    assert read.content == "inside\n"

    outside = tmp_path.parent / "outside.txt"
    outside.write_text("outside\n", encoding="utf-8")
    denied = bridge.read_text(path=str(outside))
    assert denied.success is False
    assert "outside approved" in denied.reason.lower()


def test_redact_secrets_handles_nested_keys_and_values():
    payload = {
        "api_key": "plain",
        "nested": {"password": "pw", "safe": "visible"},
        "header": "Authorization: Bearer abcdefghijklmnop",
    }
    redacted, count = redact_secrets(payload)
    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["nested"]["password"] == "[REDACTED]"
    assert redacted["nested"]["safe"] == "visible"
    assert "abcdefghijklmnop" not in redacted["header"]
    assert count >= 3


def test_lifecycle_state_is_reused_in_bundle(tmp_path):
    store = BundleLifecycleStore(tmp_path)
    work_id = "issue-42:test"
    store.save_plan(work_id, _Plan())
    store.record_execution(work_id, {"status": "BLOCKED", "cycle_id": "cycle-1"})
    store.record_task_execution(
        work_id,
        "T1",
        {
            "status": "complete",
            "queue_advanced": True,
            "local_validation_passed": True,
            "remote_verified": True,
            "resolution_verified": True,
        },
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    bundler = SelfBundler(workspace=workspace)
    state = bundler.lifecycle_state(store, work_id)
    bundle = bundler.create_bundle(
        mission_id="M-LIFECYCLE",
        state=state,
        unresolved_issues=["awaiting next task"],
    )
    assert bundle.state["work_id"] == work_id
    assert "T1" in bundle.state["task_states"]
    assert bundle.state["task_states"]["T1"]["status"] == "complete"
