"""End-to-end proof of portable autonomous-task recovery across workspaces."""

from datetime import datetime, timezone

from barrot_agent.orchestration import (
    BarrotAutonomousLoop,
    ProjectStateLedger,
    generate_transfer_keypair,
)


class CapturingBrain:
    def __init__(self, response="not json"):
        self.response = response
        self.prompts = []

    def think(self, prompt):
        self.prompts.append(prompt)
        return self.response


def test_task_checkpoint_recovers_and_resumes_in_independent_workspace(tmp_path):
    source_workspace = tmp_path / "host_a"
    receiver_workspace = tmp_path / "host_b"
    goal = "Complete a multi-session continuity verification objective."
    task_id = "portable-continuity-e2e"

    first_brain = CapturingBrain()
    first_loop = BarrotAutonomousLoop(
        first_brain, workspace=source_workspace, max_attempts=1
    )
    first_result = first_loop.run(goal, task_id=task_id)

    assert first_result.status == "paused"
    assert first_result.attempts == 1
    assert "No JSON object found" in first_result.history[0]["planning_error"]

    keys = generate_transfer_keypair()
    source_ledger = ProjectStateLedger(source_workspace)
    issued_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    envelope = source_ledger.export_signed_bundle(
        keys["private_key_b64"], issued_at_utc=issued_at
    )

    receiver_ledger = ProjectStateLedger(receiver_workspace)
    imported = receiver_ledger.reconcile_signed_bundle(
        envelope,
        trusted_public_keys={keys["sender_id"]: keys["public_key_b64"]},
        now_utc=issued_at,
    )
    assert imported["transfer_receipt"]["sequence"] == 1

    # A new loop instance in a separate workspace has no local task checkpoint.
    # It must recover the imported, authenticated checkpoint from project state.
    second_brain = CapturingBrain()
    second_loop = BarrotAutonomousLoop(
        second_brain, workspace=receiver_workspace, max_attempts=1
    )
    second_result = second_loop.run(goal, task_id=task_id)

    assert second_result.status == "paused"
    prompt = second_brain.prompts[0]
    assert f"task_id: {task_id}" in prompt
    assert "status before this attempt: paused" in prompt
    assert "attempts completed before this attempt: 1" in prompt
    assert "RECENT CHECKPOINT HISTORY" in prompt
    assert "No JSON object found" in prompt
    assert second_result.attempts == 2


def test_imported_checkpoint_rejects_different_goal_for_same_task_id(tmp_path):
    source_workspace = tmp_path / "source"
    first = BarrotAutonomousLoop(
        CapturingBrain(), workspace=source_workspace, max_attempts=1
    )
    first.run("Original objective.", task_id="bound-task")

    keys = generate_transfer_keypair()
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    envelope = ProjectStateLedger(source_workspace).export_signed_bundle(
        keys["private_key_b64"], issued_at_utc=now
    )
    receiver = tmp_path / "receiver"
    ProjectStateLedger(receiver).reconcile_signed_bundle(
        envelope,
        trusted_public_keys={keys["sender_id"]: keys["public_key_b64"]},
        now_utc=now,
    )

    resumed = BarrotAutonomousLoop(
        CapturingBrain(), workspace=receiver, max_attempts=1
    )
    import pytest

    with pytest.raises(ValueError, match="different goal"):
        resumed.run("Changed objective.", task_id="bound-task")
