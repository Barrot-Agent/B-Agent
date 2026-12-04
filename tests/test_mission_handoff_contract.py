from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_current_mission_handoff_is_concise_and_has_required_state_sections():
    path = ROOT / "BARROT_MISSION_HANDOFF_CURRENT.md"
    content = path.read_text(encoding="utf-8")
    assert len(content) <= 12000
    for section in (
        "Mission priorities",
        "Repository and integration state",
        "XRP intelligence and prediction",
        "Professional audio production",
        "Long-horizon continuity",
        "Nine-platform coordination",
        "Commercial priority",
        "Next bounded actions",
    ):
        assert section in content
    for label in ("DESIGNED", "EXECUTED", "VERIFIED", "NOT VERIFIED"):
        assert label in content


def test_previous_handoff_history_is_preserved():
    archive = ROOT / "research/operations/archive/BARROT_MISSION_HANDOFF_HISTORY_20261202.md"
    assert archive.is_file()
    assert archive.stat().st_size > 900_000
