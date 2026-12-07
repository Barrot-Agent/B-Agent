import json

from barrot_agent.orchestration.brain_context import build_brain_context


def test_brain_context_retrieves_relevant_corpus_with_provenance(tmp_path):
    corpus = tmp_path / "brain_corpus"
    corpus.mkdir()
    (corpus / "physics.json").write_text(json.dumps({
        "domain": "Physics",
        "subdomain": "Classical Mechanics",
        "description": "Motion, forces, and energy",
        "key_concepts": ["Newton laws", "Lagrangian mechanics"],
        "ingested_at": "2026-12-01T00:00:00Z",
    }), encoding="utf-8")
    (corpus / "music.json").write_text(json.dumps({
        "domain": "Music",
        "subdomain": "Audio production",
        "description": "Recording and mixing",
        "key_concepts": ["equalization", "compression"],
    }), encoding="utf-8")

    context = build_brain_context("Explain Newton laws and mechanics", tmp_path)

    assert "Physics / Classical Mechanics" in context
    assert "brain_corpus/physics.json" in context
    assert "structural_signature=" in context
    assert "constraint_status=unresolved" in context
    assert "not verified" in context
    assert "Audio production" not in context


def test_brain_context_is_empty_for_missing_or_unmatched_corpus(tmp_path):
    assert build_brain_context("physics", tmp_path) == ""
    corpus = tmp_path / "brain_corpus"
    corpus.mkdir()
    (corpus / "broken.json").write_text("{not json", encoding="utf-8")
    assert build_brain_context("physics", tmp_path) == ""


def test_brain_context_respects_hard_character_budget(tmp_path):
    corpus = tmp_path / "brain_corpus"
    corpus.mkdir()
    for index in range(12):
        (corpus / f"domain_{index}.json").write_text(json.dumps({
            "domain": f"Physics {index}",
            "subdomain": "Physics",
            "description": "physics " * 500,
            "key_concepts": ["physics"] * 12,
        }), encoding="utf-8")
    context = build_brain_context("physics", tmp_path)
    assert len(context) <= 3400
