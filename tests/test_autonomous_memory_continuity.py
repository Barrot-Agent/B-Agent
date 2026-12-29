import json
from datetime import datetime, timedelta, timezone

from barrot_agent.orchestration import BarrotAutonomousLoop, ProjectStateLedger


class CapturingBrain:
    def __init__(self, responses=None):
        self.responses = iter(responses or ["not json"])
        self.prompts = []

    def think(self, prompt):
        self.prompts.append(prompt)
        return next(self.responses)


def _record(kind, key, value, *, observed=None, stale_after=None, source="test"):
    observed = observed or datetime.now(timezone.utc).isoformat()
    return {
        "record_type": kind,
        "key": key,
        "value": value,
        "status": "active",
        "observed_at_utc": observed,
        "confidence": 0.95,
        "provenance": {"source_type": "test", "source_ref": source},
        "stale_after_seconds": stale_after,
    }


def test_autonomous_loop_recalls_current_project_memory_but_excludes_stale_and_conflicted_values(tmp_path):
    ledger = ProjectStateLedger(tmp_path)
    ledger.add_record(_record(
        "decision",
        "xrp_prediction_strategy",
        {"strategy": "point-in-time features", "cutoff": "verified", "credential": "api_key=continuity-secret"},
        source="verified-research-note",
    ))
    old = datetime.now(timezone.utc) - timedelta(days=30)
    ledger.add_record(_record(
        "evidence",
        "xrp_old_market_snapshot",
        {"price": "stale-price"},
        observed=old.isoformat(),
        stale_after=60,
        source="expired-market-feed",
    ))
    ledger.add_record(_record(
        "decision",
        "xrp_model_selection",
        {"model": "candidate-alpha"},
        source="workspace-a",
    ))
    ledger.add_record(_record(
        "decision",
        "xrp_model_selection",
        {"model": "candidate-beta"},
        source="workspace-b",
    ))

    brain = CapturingBrain()
    loop = BarrotAutonomousLoop(brain, workspace=tmp_path, max_attempts=1)
    result = loop.run("Improve XRP prediction model strategy", task_id="memory-context")

    assert result.status == "paused"
    prompt = brain.prompts[0]
    assert "point-in-time features" in prompt
    assert "verified-research-note" in prompt
    assert "UNRESOLVED PROJECT CONFLICT" in prompt
    assert "xrp_model_selection" in prompt
    assert "candidate-alpha" not in prompt
    assert "candidate-beta" not in prompt
    assert "stale-price" not in prompt
    assert "continuity-secret" not in prompt
    assert "[REDACTED]" in prompt
    assert "stale and superseded records excluded" in prompt


def test_resumed_task_prompt_restores_prior_checkpoint_history_and_status(tmp_path):
    goal = "Continue the XRP research task from its checkpoint."
    first_brain = CapturingBrain(["not json"])
    first = BarrotAutonomousLoop(first_brain, workspace=tmp_path, max_attempts=1)
    paused = first.run(goal, task_id="continuity-resume")
    assert paused.status == "paused"

    second_brain = CapturingBrain(["not json"])
    second = BarrotAutonomousLoop(second_brain, workspace=tmp_path, max_attempts=1)
    resumed = second.run(goal, task_id="continuity-resume")

    assert resumed.status == "paused"
    prompt = second_brain.prompts[0]
    assert "task_id: continuity-resume" in prompt
    assert "status before this attempt: paused" in prompt
    assert "attempts completed before this attempt: 1" in prompt
    assert "RECENT CHECKPOINT HISTORY" in prompt
    assert "No JSON object found" in prompt
    assert "CURRENT PROJECT MEMORY" in prompt

def test_autonomous_loop_uses_native_script_brain_when_none_is_injected(tmp_path, monkeypatch):
    from scripts import barrot_agent as runtime

    class NativeBrainProbe:
        def __init__(self, *, repo_root, enable_tools):
            self.repo_root = repo_root
            self.enable_tools = enable_tools

    monkeypatch.setattr(runtime, "ScriptBrain", NativeBrainProbe)
    loop = BarrotAutonomousLoop(workspace=tmp_path, max_attempts=1)

    assert isinstance(loop.brain, NativeBrainProbe)
    assert loop.brain.repo_root == tmp_path.resolve()
    assert loop.brain.enable_tools is True
