"""Extended Rung G.2 composition mutation coverage (~20 mutations)."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from barrot_agent.rsi.real_proposals import REAL_PROPOSALS

REPO = Path(__file__).resolve().parents[1]
# Tracked real brief. Generated tracks/builds/* artifacts are gitignored.
BRIEF_PATH = REPO / "examples" / "briefs" / "darkchild_fm_95.json"
ALLOWED = {"bpm", "key", "seed", "duration_bars", "parts", "sections"}


def _brief() -> dict:
    return json.loads(BRIEF_PATH.read_text(encoding="utf-8"))


def _apply(name: str):
    brief = _brief()
    original = copy.deepcopy(brief)
    prop = REAL_PROPOSALS[name]
    assert callable(prop["mutation_fn"])
    result = prop["mutation_fn"](brief)
    assert isinstance(result, dict)
    assert result
    assert set(result) <= ALLOWED
    assert brief == original, "mutation_fn must not mutate its input brief"
    return original, result


def _assert_part_swap(original: dict, result: dict, kind: str,
                      filename: str) -> None:
    assert set(result) == {"parts"}
    parts = result["parts"]
    assert len(parts) == len(original["parts"])
    assert [p["name"] for p in parts] == [
        p["name"] for p in original["parts"]]
    for new_part, old_part in zip(parts, original["parts"]):
        assert new_part["kind"] == old_part["kind"]
        if old_part["kind"] == kind:
            assert Path(new_part["sample"]).name == filename
            assert new_part["sample"] != old_part["sample"]
            assert Path(new_part["sample"]).is_file()
        else:
            assert new_part == old_part


def test_section_extend():
    original, result = _apply("section_extend")
    assert set(result) == {"sections", "duration_bars"}
    sections = result["sections"]
    assert len(sections) == len(original["sections"])
    assert [s["name"] for s in sections] == [
        s["name"] for s in original["sections"]]
    assert sections[1]["bars"] == original["sections"][1]["bars"] + 4
    assert result["duration_bars"] == sum(s["bars"] for s in sections)
    assert result["duration_bars"] == original["duration_bars"] + 4


def test_section_swap():
    original, result = _apply("section_swap")
    assert set(result) == {"sections"}
    sections = result["sections"]
    assert len(sections) == len(original["sections"])
    assert [s["name"] for s in sections] == [
        original["sections"][0]["name"],
        original["sections"][-2]["name"],
        *[s["name"] for s in original["sections"][2:-2]],
        original["sections"][1]["name"],
        original["sections"][-1]["name"],
    ]
    assert sections[1]["name"] != original["sections"][1]["name"]
    assert sum(s["bars"] for s in sections) == original["duration_bars"]


def test_duration_plus_8():
    original, result = _apply("duration_plus_8")
    assert set(result) == {"sections", "duration_bars"}
    sections = result["sections"]
    assert len(sections) == len(original["sections"])
    assert [s["name"] for s in sections] == [
        s["name"] for s in original["sections"]]
    assert result["duration_bars"] == original["duration_bars"] + 8
    assert sum(s["bars"] for s in sections) == result["duration_bars"]


def test_duration_minus_8():
    original, result = _apply("duration_minus_8")
    assert set(result) == {"sections", "duration_bars"}
    sections = result["sections"]
    assert len(sections) == len(original["sections"])
    assert [s["name"] for s in sections] == [
        s["name"] for s in original["sections"]]
    assert result["duration_bars"] == original["duration_bars"] - 8
    assert sum(s["bars"] for s in sections) == result["duration_bars"]
    assert all(s["bars"] >= 1 for s in sections)


def test_drums_to_conga():
    original, result = _apply("drums_to_conga")
    _assert_part_swap(original, result, "drums", "conga_hi_808.wav")


def test_bass_to_logdrum():
    original, result = _apply("bass_to_logdrum")
    _assert_part_swap(original, result, "bass", "logdrum_G.wav")


def test_keys_to_steelpan():
    original, result = _apply("keys_to_steelpan")
    _assert_part_swap(original, result, "keys", "steelpan_C5.wav")


def test_lead_to_harp():
    original, result = _apply("lead_to_harp")
    _assert_part_swap(original, result, "lead", "harp_F4.wav")


def test_fx_to_maraca():
    original, result = _apply("fx_to_maraca")
    _assert_part_swap(original, result, "fx", "maraca_808.wav")


def test_key_up_second():
    original, result = _apply("key_up_second")
    assert set(result) == {"key"}
    assert result["key"] != original["key"]
    assert result["key"] == "G minor"


def test_key_down_fifth():
    original, result = _apply("key_down_fifth")
    assert set(result) == {"key"}
    assert result["key"] != original["key"]
    assert result["key"] == "A# minor"


def test_existing_key_up_fifth_handles_mode_suffix():
    original, result = _apply("key_up_fifth")
    assert set(result) == {"key"}
    assert result["key"] == "C minor"


@pytest.mark.parametrize("name,factor", [
    ("bpm_plus_5pct", 1.05),
    ("bpm_minus_5pct", 0.95),
    ("bpm_plus_20pct", 1.20),
    ("bpm_minus_20pct", 0.80),
    ("bpm_plus_1pct", 1.01),
    ("bpm_minus_1pct", 0.99),
])
def test_bpm_percentage_mutations(name, factor):
    original, result = _apply(name)
    assert set(result) == {"bpm"}
    assert result["bpm"] == pytest.approx(original["bpm"] * factor)
    assert 40.0 <= result["bpm"] <= 220.0


def test_registry_expanded_and_generator_sees_all():
    mutations = {
        name for name, prop in REAL_PROPOSALS.items()
        if isinstance(prop, dict) and "mutation_fn" in prop
    }
    assert len(mutations) >= 20
    from barrot_agent.science.hypothesis_generator import (
        generate_from_composition_mutations,
    )
    generated = generate_from_composition_mutations()
    assert {h.suggested_iv["name"] for h in generated} == mutations


def test_all_mutation_outputs_pass_brief_schema(tmp_path):
    from barrot_agent.creative.production_brief import load_brief

    names = sorted(
        name for name, prop in REAL_PROPOSALS.items()
        if isinstance(prop, dict) and "mutation_fn" in prop
    )
    for name in names:
        original, result = _apply(name)
        merged = dict(original)
        merged.update(result)
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(merged), encoding="utf-8")
        loaded = load_brief(path)
        assert loaded["duration_bars"] == sum(
            s["bars"] for s in loaded["sections"])
