import json

import pytest

from barrot_agent.knowledge.knowledge_store import KnowledgeStore
from barrot_agent.orchestration.autonomous_actions import BarrotActionLoop
from barrot_agent.orchestration.learning_filter import LearningRecord
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore


class CapturingBrain:
    def __init__(self):
        self.prompt = ""

    def think(self, prompt):
        self.prompt = prompt
        return json.dumps({"analysis": "inspect", "actions": [{"type": "LIST_FILES", "args": {}}]})


def test_verified_learning_retrieval_returns_only_structurally_verified_records(tmp_path):
    store = VerifiedLearningStore(tmp_path / "verified.jsonl")
    lesson = (
        "Goal: inspect sandbox resolver\n"
        "Verified findings:\n"
        "- READ_FILE: Termux interpreter sibling lookup is required."
    )
    assert store.append(LearningRecord(True, lesson, "Deep inspection actions and verification succeeded."))
    assert store.retrieve_relevant("Termux interpreter resolution", limit=3)[0]["lesson"] == lesson

    with store.path.open("a", encoding="utf-8") as handle:
        handle.write('{"schema_version":"legacy","lesson":"Termux interpreter"}\n')
    assert len(store.retrieve_relevant("Termux interpreter")) == 1
    assert store.retrieve_relevant("unrelated database query") == []


def test_knowledge_search_preserves_provenance_and_rejects_tampered_records(tmp_path):
    store = KnowledgeStore(tmp_path / "knowledge.jsonl")
    assert store.add(
        kind="verified_lesson",
        subject="Termux interpreter resolution",
        content="Resolve allowlisted executable siblings beside sys.executable.",
        source="test.evidence",
        confidence=0.9,
        metadata={"test": "unit"},
    )
    result = store.search("Termux executable resolution")[0]
    assert result["source"] == "test.evidence"
    assert result["metadata"] == {"test": "unit"}

    record = store.read_all()[0]
    record["content"] = "tampered content"
    store.path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    assert store.search("Termux executable resolution") == []


def test_action_loop_injects_relevant_persisted_memory_into_brain_prompt(tmp_path):
    learning_store = VerifiedLearningStore(tmp_path / "data/evolution/verified_lessons.jsonl")
    lesson = (
        "Goal: inspect Python sandbox\n"
        "Verified findings:\n"
        "- READ_FILE: Termux executable resolution uses interpreter sibling lookup."
    )
    assert learning_store.append(LearningRecord(True, lesson, "Deep inspection actions and verification succeeded."))
    KnowledgeStore(tmp_path / "data/knowledge/knowledge.jsonl").add(
        kind="verified_lesson",
        subject="Termux sandbox",
        content="Interpreter sibling lookup avoids trusting arbitrary PATH entries; token=memory-secret.",
        source="test.verified",
        confidence=1.0,
    )
    brain = CapturingBrain()
    loop = BarrotActionLoop(brain, workspace=str(tmp_path), max_attempts=1)
    loop.verifier.verify_python = lambda: type("Verification", (), {"success": False, "checks": []})()
    loop.run("Inspect Termux executable resolution")

    assert "RELEVANT PERSISTED MEMORY" in brain.prompt
    assert "Termux executable resolution" in brain.prompt
    assert "source=test.verified" in brain.prompt
    assert "memory-secret" not in brain.prompt
    assert "[REDACTED]" in brain.prompt
    assert "re-check facts against the current workspace" in brain.prompt


def test_memory_retrieval_rejects_invalid_limits(tmp_path):
    with pytest.raises(ValueError):
        VerifiedLearningStore(tmp_path / "verified.jsonl").retrieve_relevant("test", limit=0)
    with pytest.raises(ValueError):
        KnowledgeStore(tmp_path / "knowledge.jsonl").search("test", limit=0)
