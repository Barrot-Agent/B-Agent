"""Targeted tests for the explicit five-mission cursor store."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from barrot_agent.orchestration.autonomous_state import AutonomousTaskStore
from barrot_agent.orchestration.cursor_store import (
    CURSOR_SCHEMA,
    CursorStateError,
    MissionPortfolioCursorStore,
)
from barrot_agent.orchestration.learning_curriculum import LearningCurriculum
from barrot_agent.orchestration.mission_registry import MissionRegistry, MissionRegistryError
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore

ROOT = Path(__file__).resolve().parents[1]
ROOT_MANIFEST = ROOT / "data" / "missions" / "primary_mission.json"
PACKAGE_MANIFEST = ROOT / "barrot_agent" / "data" / "missions" / "primary_mission.json"
CURSOR_TASK_ID = "mission_portfolio"

EXPECTED_MISSIONS = [
    "xrp_intelligence_prediction_engine",
    "professional_audio_production",
    "long_horizon_continuity_capability_development",
    "recursive_self_improvement",
    "transmutation_skill_synthesis",
]
EXPECTED_TOPICS = [
    "xrp_source_provenance",
    "audio_capability_inventory",
    "continuity_versioned_state_model",
    "rsi_capability_inventory",
    "transmutation_capability_inventory",
]

PRIMARY_MISSIONS = EXPECTED_MISSIONS[:3]
PRIMARY_TOPICS = EXPECTED_TOPICS[:3]


def _rot(items, count):
    return [items[i % len(items)] for i in range(count)]


def _next_position(state):
    return (
        EXPECTED_MISSIONS.index(state["last_selected_mission_id"]) + 1
    ) % len(EXPECTED_MISSIONS)

_SELECT_GOAL = """
import os
from pathlib import Path

from barrot_agent.orchestration.learning_curriculum import LearningCurriculum
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore

workspace = Path(os.environ["BARROT_TEST_WORKSPACE"])
store = VerifiedLearningStore(workspace / "verified_lessons.jsonl")
print(LearningCurriculum(workspace=workspace, learning_store=store).next_goal())
"""

_SELECT_TWICE = """
import os
from pathlib import Path

from barrot_agent.orchestration.learning_curriculum import LearningCurriculum
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore

workspace = Path(os.environ["BARROT_TEST_WORKSPACE"])
store = VerifiedLearningStore(workspace / "verified_lessons.jsonl")
curriculum = LearningCurriculum(workspace=workspace, learning_store=store)
for _ in range(2):
    print(curriculum.next_goal())
"""


def _manifest() -> dict:
    return json.loads(PACKAGE_MANIFEST.read_text(encoding="utf-8"))


def _write_manifest(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "primary_mission.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _curriculum(workspace: Path) -> LearningCurriculum:
    return LearningCurriculum(
        workspace=workspace,
        learning_store=VerifiedLearningStore(workspace / "verified_lessons.jsonl"),
    )


def _cursor(workspace: Path) -> MissionPortfolioCursorStore:
    registry = MissionRegistry()
    return MissionPortfolioCursorStore(
        workspace,
        config=registry.portfolio_cursor_config,
        mission_ids=[mission["mission_id"] for mission in registry.portfolio_missions],
    )


def _topic_id(goal: str) -> str:
    match = re.search(r"MISSION_TOPIC_ID:\s*([A-Za-z0-9_]+)", goal)
    assert match is not None, goal
    return match.group(1)


def _subprocess_env(workspace: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["BARROT_TEST_WORKSPACE"] = str(workspace)
    env["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT), env.get("PYTHONPATH", "")) if value
    )
    return env


def _run_script(
    script: str, workspace: Path, timeout: int = 60
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=_subprocess_env(workspace),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )


def test_manifest_declares_the_cursor_store_and_both_copies_match() -> None:
    assert ROOT_MANIFEST.read_bytes() == PACKAGE_MANIFEST.read_bytes()
    portfolio = _manifest()["mission_portfolio"]
    config = portfolio["cursor_store"]

    assert config["schema_version"] == "barrot.cursor-store.v1"
    assert config["backend"] == "AutonomousTaskStore"
    assert config["task_id"] == CURSOR_TASK_ID
    assert config["path"] == ".barrot/autonomous_tasks/mission_portfolio.json"
    assert config["owner"] == "LearningCurriculum"
    assert config["validation"] == "fail_closed_on_load_and_save"
    assert config["recovery"] == "quarantine_and_rebuild"
    assert config["migration"] == "autonomous_task_store_v1"
    assert config["max_save_retries"] >= 1

    registry = MissionRegistry()
    assert registry.portfolio_cursor_config == config
    assert [mission["mission_id"] for mission in registry.portfolio_missions] == EXPECTED_MISSIONS


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda config: config.pop("schema_version"), "cursor store"),
        (lambda config: config.update({"backend": "sqlite"}), "AutonomousTaskStore"),
        (lambda config: config.update({"task_id": "../escape"}), "task id"),
        (lambda config: config.update({"task_id": "mission_portfolio_v2"}), "identity"),
        (lambda config: config.update({"path": "../escape.json"}), "path"),
        (lambda config: config.update({"owner": "someone_else"}), "LearningCurriculum"),
        (lambda config: config.update({"validation": "best_effort"}), "validation"),
        (lambda config: config.update({"recovery": "ignore"}), "recovery"),
        (lambda config: config.update({"migration": "reset"}), "migration"),
        (lambda config: config.update({"max_save_retries": 0}), "retry"),
    ],
)
def test_registry_rejects_invalid_cursor_store_configuration(
    tmp_path: Path, mutate, message: str
) -> None:
    manifest = _manifest()
    mutate(manifest["mission_portfolio"]["cursor_store"])
    with pytest.raises(MissionRegistryError, match=message):
        MissionRegistry(_write_manifest(tmp_path, manifest))


def test_cursor_store_rejects_a_declared_path_that_is_not_its_ledger(
    tmp_path: Path,
) -> None:
    registry = MissionRegistry()
    config = dict(registry.portfolio_cursor_config)
    config["path"] = ".barrot/autonomous_tasks/other_cursor.json"
    with pytest.raises(ValueError, match="path must match"):
        MissionPortfolioCursorStore(
            tmp_path,
            config=config,
            mission_ids=EXPECTED_MISSIONS,
        )


def test_five_mission_rotation_persists_cursor_position_and_integrity(
    tmp_path: Path,
) -> None:
    curriculum = _curriculum(tmp_path)
    goals = [curriculum.next_goal() for _ in range(10)]

    assert [_topic_id(goal) for goal in goals] == _rot(PRIMARY_TOPICS, 10)
    state = _cursor(tmp_path).load()
    assert state is not None
    assert state["cursor_schema"] == CURSOR_SCHEMA
    assert state["selection_count"] == 10
    assert state["history_archived_count"] == 0
    assert [item["mission_id"] for item in state["history"]] == _rot(PRIMARY_MISSIONS, 10)
    assert [item["selection"] for item in state["history"]] == list(range(1, 11))
    assert state["last_selected_mission_id"] == _rot(PRIMARY_MISSIONS, 10)[-1]
    assert state["cursor_position"] == _next_position(state)
    assert state["integrity"]["algorithm"] == "sha256"
    assert len(state["integrity"]["history_digest"]) == 64


def test_persistence_across_fresh_process_restarts(tmp_path: Path) -> None:
    selected = [
        _topic_id(_run_script(_SELECT_GOAL, tmp_path).stdout.strip())
        for _ in range(6)
    ]
    assert selected == _rot(PRIMARY_TOPICS, 6)

    state = _cursor(tmp_path).load()
    assert state is not None
    assert state["selection_count"] == 6
    assert state["last_selected_mission_id"] == _rot(PRIMARY_MISSIONS, 6)[-1]
    assert state["cursor_position"] == _next_position(state)
    assert [item["mission_id"] for item in state["history"]] == _rot(PRIMARY_MISSIONS, 6)


def test_concurrent_scheduler_workers_preserve_history_and_rotation(tmp_path: Path) -> None:
    # Pre-sync the project ledger so the workers contend only on the cursor.
    curriculum = _curriculum(tmp_path)
    curriculum.mission_registry.sync_project_state(curriculum.project_state_ledger)

    processes = [
        subprocess.Popen(
            [sys.executable, "-c", _SELECT_TWICE],
            cwd=ROOT,
            env=_subprocess_env(tmp_path),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(5)
    ]
    outputs = []
    for process in processes:
        stdout, stderr = process.communicate(timeout=120)
        assert process.returncode == 0, stderr
        outputs.append(stdout)

    assert sum(output.count("MISSION_TOPIC_ID:") for output in outputs) == 10
    state = _cursor(tmp_path).load()
    assert state is not None
    assert state["selection_count"] == 10
    assert [item["selection"] for item in state["history"]] == list(range(1, 11))
    assert [item["mission_id"] for item in state["history"]] == _rot(PRIMARY_MISSIONS, 10)


def test_missing_cursor_starts_empty_and_advances_on_next_selection(
    tmp_path: Path,
) -> None:
    cursor = _cursor(tmp_path)
    state = cursor.load_or_recover()
    assert state["selection_count"] == 0
    assert cursor.last_report["status"] == "missing"

    goal = _curriculum(tmp_path).next_goal()
    assert _topic_id(goal) == EXPECTED_TOPICS[0]
    state = cursor.load()
    assert state is not None
    assert state["selection_count"] == 1
    assert state["last_selected_mission_id"] == EXPECTED_MISSIONS[0]


def test_unreadable_cursor_is_quarantined_without_deleting_its_bytes(
    tmp_path: Path,
) -> None:
    store = AutonomousTaskStore(tmp_path)
    path = store.save(CURSOR_TASK_ID, {"history": [], "selection_count": 0})
    path.write_text("{not json", encoding="utf-8")

    cursor = _cursor(tmp_path)
    state = cursor.load_or_recover()

    assert state["selection_count"] == 0
    assert cursor.last_report["status"] == "quarantined"
    quarantined = Path(cursor.last_report["quarantined_path"])
    assert quarantined.exists()
    assert quarantined.read_text(encoding="utf-8") == "{not json"
    recovery = store.load(f"{CURSOR_TASK_ID}.recovery")
    assert recovery is not None
    assert recovery["recovery"]["reason"] == "unreadable"


def test_integrity_only_damage_is_repaired_without_losing_history(
    tmp_path: Path,
) -> None:
    curriculum = _curriculum(tmp_path)
    for _ in range(3):
        curriculum.next_goal()

    store = AutonomousTaskStore(tmp_path)
    state = store.load(CURSOR_TASK_ID)
    assert state is not None
    original_history = [dict(item) for item in state["history"]]
    state["integrity"]["history_digest"] = "0" * 64
    store.save(CURSOR_TASK_ID, state)

    cursor = _cursor(tmp_path)
    repaired = cursor.load_or_recover()

    assert cursor.last_report["status"] == "repaired"
    assert repaired["history"] == original_history
    assert repaired["selection_count"] == 3
    assert Path(cursor.last_report["quarantined_path"]).exists()

    goal = _curriculum(tmp_path).next_goal()
    assert _topic_id(goal) == EXPECTED_TOPICS[0]
    state = cursor.load()
    assert state is not None
    assert state["selection_count"] == 4
    assert state["history"][:3] == original_history


def test_semantically_inconsistent_cursor_fails_closed_without_overwriting(
    tmp_path: Path,
) -> None:
    store = AutonomousTaskStore(tmp_path)
    path = store.save(
        CURSOR_TASK_ID,
        {
            "history": [{"mission_id": EXPECTED_MISSIONS[0], "selection": 1}],
            "last_selected_mission_id": EXPECTED_MISSIONS[0],
            "selection_count": 2,
        },
    )
    original = path.read_bytes()

    with pytest.raises(CursorStateError, match="selection count does not match"):
        _cursor(tmp_path).load_or_recover()

    assert path.read_bytes() == original
    assert not list(path.parent.glob(f"{CURSOR_TASK_ID}.corrupt-*"))


def test_legacy_cursor_migrates_without_resetting_rotation_or_history(
    tmp_path: Path,
) -> None:
    legacy_history = [
        {"mission_id": mission_id, "selection": selection}
        for selection, mission_id in enumerate(EXPECTED_MISSIONS[:3], start=1)
    ]
    store = AutonomousTaskStore(tmp_path)
    store.save(
        CURSOR_TASK_ID,
        {
            "history": legacy_history,
            "last_selected_mission_id": EXPECTED_MISSIONS[2],
            "selection_count": 3,
        },
    )

    cursor = _cursor(tmp_path)
    migrated = cursor.migrate()

    assert migrated is not None
    assert cursor.last_report["status"] == "migrated"
    assert migrated["cursor_schema"] == CURSOR_SCHEMA
    assert migrated["history"] == legacy_history
    assert migrated["selection_count"] == 3
    assert migrated["last_selected_mission_id"] == EXPECTED_MISSIONS[2]
    assert migrated["cursor_position"] == 3
    assert migrated["integrity"]["algorithm"] == "sha256"

    goal = _curriculum(tmp_path).next_goal()
    assert _topic_id(goal) == EXPECTED_TOPICS[0]
    state = cursor.load()
    assert state is not None
    assert state["selection_count"] == 4
    assert state["history"][:3] == legacy_history


def test_migration_derives_missing_selection_numbers_without_history_loss(
    tmp_path: Path,
) -> None:
    store = AutonomousTaskStore(tmp_path)
    store.save(
        CURSOR_TASK_ID,
        {
            "history": [
                {"mission_id": EXPECTED_MISSIONS[0]},
                {"mission_id": EXPECTED_MISSIONS[1]},
            ],
        },
    )

    state = _cursor(tmp_path).migrate()

    assert state is not None
    assert [item["selection"] for item in state["history"]] == [1, 2]
    assert state["selection_count"] == 2
    assert state["last_selected_mission_id"] == EXPECTED_MISSIONS[1]
    assert state["cursor_position"] == 2


def test_status_reports_the_declared_location_and_cursor_position(
    tmp_path: Path,
) -> None:
    _curriculum(tmp_path).next_goal()
    status = _cursor(tmp_path).status()

    assert status["state"] == "ok"
    assert status["path"] == ".barrot/autonomous_tasks/mission_portfolio.json"
    assert (tmp_path / status["path"]).exists()
    assert status["selection_count"] == 1
    assert status["last_selected_mission_id"] == EXPECTED_MISSIONS[0]
    assert status["cursor_position"] == 1
    assert status["backend"] == "AutonomousTaskStore"
    assert status["owner"] == "LearningCurriculum"
