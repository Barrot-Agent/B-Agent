"""Tests for the math hypothesis formalizer."""

from dataclasses import dataclass

import pytest

from barrot_agent.analysis.math_hypothesis_formalizer import HypothesisFormalizer
from barrot_agent.analysis.math_pattern_miner import MathNode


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
    assert "locals()['Group'].type_signature" in assertion
    assert "locals()['Ring'].type_signature" in assertion


def test_assertion_checks_shared_structure_for_qualified_ids() -> None:
    link = {
        "source_a": "Mathlib.Algebra.Group.Defs",
        "source_b": "Mathlib.Topology.Basic",
        "shared_structure": "deps:Mathlib.Logic.Basic|tokens:Type,->",
        "wl_hash": "deadbeef",
    }
    node_a = MathNode(
        "Mathlib.Algebra.Group.Defs",
        "Algebra",
        "def f (x : Type u) -> Type v",
        ["Mathlib.Logic.Basic"],
    )
    node_b = MathNode(
        "Mathlib.Topology.Basic",
        "Topology",
        "def g (y : Type u) -> Type v",
        ["Mathlib.Logic.Basic"],
    )
    hypothesis = HypothesisFormalizer().formalize(link, node_a, node_b)
    namespace = {node_a.node_id: node_a, node_b.node_id: node_b}

    exec(hypothesis["python_assertion"], {}, namespace)

    # The assertion must fail when the recorded shared structure is absent,
    # proving it is not a tautology.
    node_b.dependencies = []
    with pytest.raises(AssertionError):
        exec(hypothesis["python_assertion"], {}, namespace)


def test_unicode_arrow_token_is_executable() -> None:
    link = {
        "source_a": "Alpha",
        "source_b": "Beta",
        "shared_structure": "deps:Common|tokens:->,Type",
        "wl_hash": "deadbeef",
    }
    node_a = MathNode("Alpha", "Algebra", "def f (x : Type u) → Type v", ["Common"])
    node_b = MathNode("Beta", "Topology", "def g (y : Type u) → Type v", ["Common"])
    hypothesis = HypothesisFormalizer().formalize(link, node_a, node_b)
    namespace = {node_a.node_id: node_a, node_b.node_id: node_b}

    exec(hypothesis["python_assertion"], {}, namespace)


def test_word_token_respects_word_boundaries() -> None:
    link = {
        "source_a": "Alpha",
        "source_b": "Beta",
        "shared_structure": "deps:Common|tokens:Type",
        "wl_hash": "deadbeef",
    }
    node_a = MathNode("Alpha", "Algebra", "Prototype TypeScript", ["Common"])
    node_b = MathNode("Beta", "Topology", "def g (y : Type u)", ["Common"])
    hypothesis = HypothesisFormalizer().formalize(link, node_a, node_b)
    namespace = {node_a.node_id: node_a, node_b.node_id: node_b}

    # "Type" is only a substring of "TypeScript" in node_a, which the miner
    # would not count as the structural token Type.
    with pytest.raises(AssertionError):
        exec(hypothesis["python_assertion"], {}, namespace)


def test_shared_token_removal_fails_assertion() -> None:
    link = {
        "source_a": "Alpha",
        "source_b": "Beta",
        "shared_structure": "deps:Common|tokens:->,Type",
        "wl_hash": "deadbeef",
    }
    node_a = MathNode("Alpha", "Algebra", "def f (x : Type u) -> Type v", ["Common"])
    node_b = MathNode("Beta", "Topology", "def g (y : Type u) -> Type v", ["Common"])
    hypothesis = HypothesisFormalizer().formalize(link, node_a, node_b)
    namespace = {node_a.node_id: node_a, node_b.node_id: node_b}

    node_b.type_signature = ""
    with pytest.raises(AssertionError):
        exec(hypothesis["python_assertion"], {}, namespace)
