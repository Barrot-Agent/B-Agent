"""Documentation-only mission mapping.

The live source of truth is data/missions/primary_mission.json and
barrot_agent/orchestration/mission_registry.py. This file is not a runtime
registry and makes no implementation or test-completion claim.
"""
REFERENCE_ONLY = True

REGISTRY = [
    {"id": "M1", "kind": "mission", "objective": "XRP intelligence and prediction-engine mastery", "priority": 1, "status": "REFERENCE_ONLY"},
    {"id": "M2", "kind": "mission", "objective": "Professional audio production", "priority": 1, "status": "REFERENCE_ONLY"},
    {"id": "M3", "kind": "mission", "objective": "Long-horizon continuity and capability development", "priority": 1, "status": "REFERENCE_ONLY"},
    {"id": "M4", "kind": "supporting_program", "objective": "Recursive self-improvement", "priority": 2, "status": "GATED_REFERENCE"},
    {"id": "M5", "kind": "supporting_program", "objective": "Authorized transmutation/value capture", "priority": 2, "status": "GATED_REFERENCE"},
]

MMI_STAGES_REFERENCE = [
    "source", "provenance", "macro", "micro", "nano", "atomic",
    "cross-corroboration", "gap-detection",
]
