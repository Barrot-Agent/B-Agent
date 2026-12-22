"""Contract tests for the five co-equal mission portfolio."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from barrot_agent.orchestration.mission_registry import MissionRegistry, MissionRegistryError

ROOT = Path(__file__).resolve().parents[1]
ROOT_MANIFEST = ROOT / "data" / "missions" / "primary_mission.json"
PACKAGE_MANIFEST = ROOT / "barrot_agent" / "data" / "missions" / "primary_mission.json"

EXPECTED_ORDER = [
    "xrp_intelligence_prediction_engine",
    "professional_audio_production",
    "long_horizon_continuity_capability_development",
    "recursive_self_improvement",
    "transmutation_skill_synthesis",
]


def _manifest() -> dict:
    return json.loads(PACKAGE_MANIFEST.read_text(encoding="utf-8"))


def _write(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "primary_mission.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_root_and_package_manifests_are_byte_identical() -> None:
    assert ROOT_MANIFEST.read_bytes() == PACKAGE_MANIFEST.read_bytes()


def test_portfolio_declares_five_coequal_primary_missions() -> None:
    registry = MissionRegistry(PACKAGE_MANIFEST)
    missions = registry.portfolio_missions
    assert [item["mission_id"] for item in missions] == EXPECTED_ORDER
    assert [item["priority"] for item in missions] == [1, 1, 1, 1, 1]
    assert all(item["status"] == "active" for item in missions)
    assert [item["mission_id"] for item in registry.primary_missions] == EXPECTED_ORDER
    assert [item["mission_id"] for item in registry.supporting_missions] == []
    manifest = _manifest()
    assert "five co-equal" in manifest["objective"]
    assert "None may be deferred behind the others" in manifest["objective"]
    assert "All five missions remain active at priority 1" in manifest["mission_portfolio"]["priority_rule"]
    assert "all five" in manifest["mission_portfolio"]["priority_rule"].lower()


@pytest.mark.parametrize("removed", EXPECTED_ORDER)
def test_registry_rejects_portfolio_missing_any_mission(tmp_path: Path, removed: str) -> None:
    manifest = _manifest()
    portfolio = manifest["mission_portfolio"]
    portfolio["missions"] = [m for m in portfolio["missions"] if m["mission_id"] != removed]
    with pytest.raises(MissionRegistryError, match="five co-equal"):
        MissionRegistry(_write(tmp_path, manifest))


def test_registry_rejects_substituted_mission_id(tmp_path: Path) -> None:
    manifest = _manifest()
    manifest["mission_portfolio"]["missions"][4]["mission_id"] = "unreviewed_new_mission"
    with pytest.raises(MissionRegistryError, match="transmutation"):
        MissionRegistry(_write(tmp_path, manifest))


def test_registry_rejects_redefined_primary_mission_id_even_if_portfolio_matches(tmp_path: Path) -> None:
    manifest = _manifest()
    manifest["mission_id"] = "unreviewed_primary_mission"
    xrp = next(
        item
        for item in manifest["mission_portfolio"]["missions"]
        if item["mission_id"] == "xrp_intelligence_prediction_engine"
    )
    xrp["mission_id"] = "unreviewed_primary_mission"

    with pytest.raises(
        MissionRegistryError,
        match="primary mission id must be xrp_intelligence_prediction_engine",
    ):
        MissionRegistry(_write(tmp_path, manifest))


def test_registry_rejects_sixth_mission(tmp_path: Path) -> None:
    manifest = _manifest()
    extra = copy.deepcopy(manifest["mission_portfolio"]["missions"][4])
    extra["mission_id"] = "us_cohosting_revenue"
    manifest["mission_portfolio"]["missions"].append(extra)
    with pytest.raises(MissionRegistryError, match="five co-equal"):
        MissionRegistry(_write(tmp_path, manifest))


@pytest.mark.parametrize(
    ("mission_id", "topic_id", "required_phrases"),
    [
        (
            "recursive_self_improvement",
            "rsi_capability_inventory",
            ["never self-approve", "AGI-level capability as a research direction", "barrot_agent/rsi/evidence.py"],
        ),
        (
            "transmutation_skill_synthesis",
            "transmutation_capability_inventory",
            ["never create a parallel skill system", "barrot_agent/inbound/transmutation.py", "B-ACES"],
        ),
    ],
)
def test_new_mission_goals_carry_their_guardrails(
    mission_id: str, topic_id: str, required_phrases: list[str]
) -> None:
    goal = MissionRegistry(PACKAGE_MANIFEST).goal_for_mission(mission_id)
    assert goal is not None
    assert f"MISSION_TOPIC_ID: {topic_id}" in goal
    assert "MISSION_PRIORITY: 1 (co-equal; durable round-robin among all five primary missions)" in goal
    assert "CO-EQUAL PRIMARY MISSION" in goal
    assert "Barrot V3" in goal
    for phrase in required_phrases:
        assert phrase in goal


def test_referenced_existing_paths_exist() -> None:
    for relative in [
        "barrot_agent/rsi/evidence.py",
        "barrot_agent/recursive_feedback.py",
        "docs/RSI_HARNESS_WEIGHT_SPACE_FOUNDATION.md",
        "barrot_agent/inbound/transmutation.py",
        "barrot_agent/skills/SKILL-INDEX.md",
        "runs/B-ACES_v1.0_SPEC.md",
        "runs/B-ACES_TRANSMUTED_v1.1.md",
    ]:
        assert (ROOT / relative).exists(), relative


def test_registry_rejects_recursive_self_improvement_substituting_for_canonical_xrp_root(tmp_path: Path) -> None:
    """A co-equal mission must not redefine the canonical XRP root mission."""
    manifest = _manifest()
    manifest["mission_id"] = "recursive_self_improvement"
    missions = manifest["mission_portfolio"]["missions"]
    manifest["mission_portfolio"]["missions"] = [
        item for item in missions
        if item["mission_id"] != "xrp_intelligence_prediction_engine"
    ]
    recursive = next(
        item for item in manifest["mission_portfolio"]["missions"]
        if item["mission_id"] == "recursive_self_improvement"
    )
    recursive["workstream_source"] = "primary_mission"

    with pytest.raises(
        MissionRegistryError,
        match="primary mission id must be xrp_intelligence_prediction_engine",
    ):
        MissionRegistry(_write(tmp_path, manifest))
