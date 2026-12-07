"""Flight recorder field helpers: legacy and stamped records."""

from __future__ import annotations

from barrot_agent.flight_recorder import UNSTAMPED_VERSION, mission_of, version_of


def test_legacy_record_uses_task_and_unstamped_version():
    record = {"task": "legacy mission", "round": 1}

    assert mission_of(record) == "legacy mission"
    assert version_of(record) == UNSTAMPED_VERSION


def test_stamped_record_prefers_mission_id_and_skill_version():
    record = {
        "task": "some task",
        "mission_id": "mission-x",
        "skill_version": "v2",
        "round": 1,
    }

    assert mission_of(record) == "mission-x"
    assert version_of(record) == "v2"


def test_blank_stamps_fall_back_without_masking_legacy_records():
    record = {"task": "fallback task", "mission_id": "", "skill_version": ""}

    assert mission_of(record) == "fallback task"
    assert version_of(record) == UNSTAMPED_VERSION
