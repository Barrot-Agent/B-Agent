"""Tests for the math hypothesis formalizer."""

from dataclasses import dataclass

from barrot_agent.analysis.math_hypothesis_formalizer import HypothesisFormalizer


@dataclass
class MockNode:
    node_id: str
    domain: str
    type_signature: str


def _candidate_link() -> dict:
    return {
        "source_a": "Group",
        "source_b": "Ring",
        "shared_structure": "abc123",
        "wl_hash": "abc123",
    }


def _formalize() -> dict:
    return HypothesisFormalizer().formalize(
        _candidate_link(),
        MockNode("Group", "algebra", "binary_op_associative"),
        MockNode("Ring", "geometry", "binary_op_associative"),
    )


def test_formalize_output() -> None:
    result = _formalize()

    assert set(result) == {
        "hypothesis_id",
        "lean_skeleton",
        "python_assertion",
        "status",
    }
    assert result["status"] == "unverified"
    assert len(result["hypothesis_id"]) == 64


def test_lean_skeleton_format() -> None:
    lean = _formalize()["lean_skeleton"]

    assert "theorem analogy_" in lean
    assert ":= by sorry" in lean
    assert "Group" in lean and "Ring" in lean


def test_python_assertion_format() -> None:
    assertion = _formalize()["python_assertion"]

    assert assertion.startswith("assert ")
    assert "Group.type_signature" in assertion
    assert "Ring.type_signature" in assertion
