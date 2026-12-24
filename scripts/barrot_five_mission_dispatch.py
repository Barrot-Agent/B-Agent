#!/usr/bin/env python3
"""Emit a validated, read-only dispatch packet for all five Barrot missions."""

from __future__ import annotations

import json
from pathlib import Path

from barrot_agent.orchestration.mission_registry import MissionRegistry


EXPECTED_MISSIONS = {
    "xrp_intelligence_prediction_engine",
    "professional_audio_production",
    "long_horizon_continuity_capability_development",
    "recursive_self_improvement",
    "transmutation_skill_synthesis",
}


def build_dispatch_packet() -> dict:
    registry = MissionRegistry()
    if registry.manifest.get("status") != "active":
        raise RuntimeError("The primary mission portfolio is not active.")

    missions = registry.primary_missions
    actual_ids = {item["mission_id"] for item in missions}
    if len(missions) != 5 or actual_ids != EXPECTED_MISSIONS:
        raise RuntimeError(
            "Mission portfolio mismatch: expected exactly the five co-equal primary missions."
        )

    entries = []
    for mission in missions:
        goal = registry.goal_for_mission(mission["mission_id"])
        if not isinstance(goal, str) or not goal.strip():
            raise RuntimeError(f"No executable goal is defined for {mission['mission_id']}.")
        entries.append(
            {
                "mission_id": mission["mission_id"],
                "title": mission["title"],
                "priority": mission["priority"],
                "status": mission["status"],
                "objective": mission["objective"],
                "dispatch_goal": goal,
                "acceptance_criteria": mission.get(
                    "acceptance_criteria",
                    registry.manifest.get("acceptance_criteria", []),
                ),
            }
        )

    return {
        "schema_version": "barrot.five-mission-readonly-dispatch.v1",
        "status": "READY_FOR_AGENT_EXECUTION_REVIEW",
        "repository": "Barrot-Agent/B-Agent",
        "mission_count": len(entries),
        "missions": entries,
        "shared_foundation": registry.manifest["foundation"],
        "guardrails": registry.manifest["guardrails"],
        "execution_boundary": {
            "provider_calls": False,
            "repository_mutation": False,
            "branch_or_pull_request_creation": False,
            "deployment_or_publication": False,
            "financial_actions": False,
            "secrets_accessed": False,
            "meaning": (
                "This packet validates and prepares all five mission objectives. "
                "It does not claim that an autonomous worker has executed them."
            ),
        },
    }


if __name__ == "__main__":
    print(json.dumps(build_dispatch_packet(), indent=2, sort_keys=True))
