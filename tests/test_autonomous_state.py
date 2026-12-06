"""Fresh-process recovery proof for AutonomousTaskStore.

The mission claim is that a checkpoint written by one process is recovered by a
separate process from disk. The subprocess test is the load-bearing proof; the
remaining tests pin the failure paths that make recovery trustworthy.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from barrot_agent.orchestration.autonomous_state import AutonomousTaskStore

REPO_ROOT = Path(__file__).resolve().parents[1]


def _state():
    return {
        "goal": "prove fresh-process recovery",
        "status": "paused",
        "attempts_completed": 2,
        "history": [
            {"attempt": 1, "status": "failed"},
            {"attempt": 2, "status": "paused"},
        ],
        "cursor": {"mission_index": 3},
    }


def test_save_then_new_instance_loads(tmp_path):
    first = AutonomousTaskStore(tmp_path)
    state = _state()
    path = first.save("persisted-task", state)
    assert path.exists()

    second = AutonomousTaskStore(tmp_path)
    loaded = second.load("persisted-task")
    assert loaded == state
    assert loaded["goal"] == state["goal"]
    assert loaded["history"] == state["history"]


def test_fresh_subprocess_recovers_state(tmp_path):
    store = AutonomousTaskStore(tmp_path)
    state = _state()
    store.save("cross-process-task", state)

    script = """
import json
import sys

from barrot_agent.orchestration.autonomous_state import AutonomousTaskStore

store = AutonomousTaskStore(sys.argv[1])
state = store.load(sys.argv[2])
print(json.dumps(state, sort_keys=True))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), "cross-process-task"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    recovered = json.loads(result.stdout)
    assert recovered == state
    assert recovered["schema_version"] == AutonomousTaskStore.SCHEMA_VERSION
    assert recovered["task_id"] == "cross-process-task"


def test_corrupted_checkpoint_raises(tmp_path):
    store = AutonomousTaskStore(tmp_path)
    path = store.save("corrupt-task", _state())
    path.write_text("not json", encoding="utf-8")

    with pytest.raises(ValueError, match="unreadable"):
        store.load("corrupt-task")


def test_schema_mismatch_raises(tmp_path):
    store = AutonomousTaskStore(tmp_path)
    path = store.save("schema-task", _state())
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schema_version"] = 999
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="schema"):
        store.load("schema-task")


def test_missing_checkpoint_returns_none(tmp_path):
    store = AutonomousTaskStore(tmp_path)
    assert store.load("nope") is None


def test_path_escape_rejected(tmp_path):
    store = AutonomousTaskStore(tmp_path)
    with pytest.raises(ValueError):
        store.save("../escape", _state())
    with pytest.raises(ValueError):
        store.path_for("../escape")
