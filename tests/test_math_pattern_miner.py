"""Tests for the approximate structural math pattern miner."""

import pytest

from barrot_agent.analysis.math_pattern_miner import (
    SIMILARITY_THRESHOLD,
    MathNode,
    mine_patterns,
    structural_similarity,
    wl_hash,
)


def _graph(*nodes: MathNode) -> dict[str, MathNode]:
    return {node.node_id: node for node in nodes}


def _foundation() -> list[MathNode]:
    return [
        MathNode("identity", "foundation", "identity_element", []),
        MathNode("binary_op", "foundation", "binary_operation", []),
    ]


def test_wl_hash_determinism() -> None:
    group = MathNode("Group", "algebra", "binary_op_associative", ["identity", "binary_op"])
    graph = _graph(group, *_foundation())

    first = wl_hash(group, graph)
    second = wl_hash(group, graph)

    assert first == second
    assert len(first) == 64


def test_wl_hash_isolation() -> None:
    left = MathNode("left", "algebra", "binary_op_associative", ["identity", "binary_op"])
    right = MathNode("right", "algebra", "binary_op_associative", ["binary_op"])
    graph = _graph(left, right, *_foundation())

    assert wl_hash(left, graph) != wl_hash(right, graph)


def test_mine_patterns_approximate_match() -> None:
    left = MathNode("A", "algebra", "Nat -> Nat", ["x", "y"])
    right = MathNode("B", "geometry", "Int -> Int", ["x", "y"])
    dependencies = [
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
    ]
    nodes = [left, right, *dependencies]

    links = mine_patterns(nodes)

    assert len(links) == 1
    link = links[0]
    assert {link["source_a"], link["source_b"]} == {"A", "B"}
    assert link["similarity_score"] >= SIMILARITY_THRESHOLD
    assert link["similarity_score"] == pytest.approx(1.0)


def test_mine_patterns_disjoint_dependencies_do_not_match() -> None:
    left = MathNode("C", "algebra", "Nat -> Nat", ["p", "q"])
    right = MathNode("D", "geometry", "Int -> Int", ["r", "s"])
    dependencies = [
        MathNode("p", "foundation", "leaf_p", []),
        MathNode("q", "foundation", "leaf_q", []),
        MathNode("r", "foundation", "leaf_r", []),
        MathNode("s", "foundation", "leaf_s", []),
    ]
    nodes = [left, right, *dependencies]
    graph = _graph(*nodes)

    score = structural_similarity(left, right, graph)

    # No dependency evidence, so the 0.50 type term is halved to 0.25 and
    # shared `->` shape alone cannot reach the 0.40 threshold.
    assert score == pytest.approx(0.25)
    assert score < SIMILARITY_THRESHOLD
    assert mine_patterns(nodes) == []


def test_empty_dependencies_are_penalised() -> None:
    left = MathNode("E", "algebra", "Nat -> Nat", [])
    right = MathNode("F", "geometry", "Int -> Int", [])
    graph = _graph(left, right)

    score = structural_similarity(left, right, graph)

    # Identical shape, but no dependency evidence: 0.50 * 0.50 = 0.25.
    assert score == pytest.approx(0.25)
    assert score < SIMILARITY_THRESHOLD
    assert mine_patterns([left, right]) == []


def test_penalty_lifts_once_dependency_evidence_exists() -> None:
    left = MathNode("K", "algebra", "Nat -> Nat", ["x"])
    right = MathNode("L", "geometry", "Int -> Int", ["x"])
    dependencies = [MathNode("x", "foundation", "leaf_x", [])]
    graph = _graph(left, right, *dependencies)

    score = structural_similarity(left, right, graph)

    # Shared dependency id restores the unpenalised type term:
    # 0.20*1.0 + 0.30*1.0 + 0.50*1.0 = 1.0.
    assert score == pytest.approx(1.0)


def test_token_candidates_skip_same_domain() -> None:
    left = MathNode("G", "algebra", "Nat -> Nat", [])
    right = MathNode("H", "algebra", "Int -> Int", [])

    assert mine_patterns([left, right]) == []


def test_pair_scored_once_when_both_indices_agree() -> None:
    left = MathNode("I", "algebra", "Nat -> Nat", ["x", "y"])
    right = MathNode("J", "geometry", "Int -> Int", ["x", "y"])
    dependencies = [
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
    ]

    links = mine_patterns([left, right, *dependencies])

    # Reachable via both indices; must be emitted exactly once.
    assert len(links) == 1
    assert (links[0]["source_a"], links[0]["source_b"]) == ("I", "J")


def test_partial_dependency_overlap_below_threshold() -> None:
    left = MathNode("A", "algebra", "Prop", ["x", "y", "z"])
    right = MathNode("B", "geometry", "Type", ["x", "y", "w"])
    dependencies = [
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
        MathNode("z", "foundation", "leaf_z", []),
        MathNode("w", "foundation", "leaf_w", []),
    ]
    nodes = [left, right, *dependencies]
    graph = _graph(*nodes)

    score = structural_similarity(left, right, graph)

    assert score < SIMILARITY_THRESHOLD
    assert score == pytest.approx(0.25)
    assert mine_patterns(nodes) == []


def test_similarity_symmetry_and_range() -> None:
    left = MathNode("A", "algebra", "Nat -> Nat", ["x", "y"])
    right = MathNode("B", "geometry", "Int -> Int", ["x", "y"])
    dependencies = [
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
    ]
    graph = _graph(left, right, *dependencies)

    forward = structural_similarity(left, right, graph)
    backward = structural_similarity(right, left, graph)

    assert forward == backward
    assert 0.0 <= forward <= 1.0
    assert 0.0 <= backward <= 1.0


def test_missing_dependency_id_is_skipped() -> None:
    left = MathNode("A", "algebra", "Nat -> Nat", ["x", "missing_a"])
    right = MathNode("B", "geometry", "Int -> Int", ["x", "missing_b"])
    graph = _graph(left, right, MathNode("x", "foundation", "leaf_x", []))

    score = structural_similarity(left, right, graph)

    # dep_jaccard = 1/3, dependency-hash overlap = 1.0, type shape = 1.0.
    assert score == pytest.approx(13 / 15)
    assert 0.0 <= score <= 1.0


def test_output_schema_and_wl_hash_semantics() -> None:
    left = MathNode("A", "algebra", "Nat -> Nat", ["x", "y"])
    right = MathNode("B", "geometry", "Int -> Int", ["x", "y"])
    dependencies = [
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
    ]
    graph = _graph(left, right, *dependencies)

    links = mine_patterns([left, right, *dependencies])

    assert len(links) == 1
    link = links[0]
    assert set(link) == {
        "source_a",
        "source_b",
        "shared_structure",
        "wl_hash",
        "similarity_score",
    }
    assert link["source_a"] == "A"
    assert link["source_b"] == "B"
    assert link["wl_hash"] == wl_hash(left, graph)
    assert link["shared_structure"] == "deps:x,y|tokens:->"
    assert isinstance(link["similarity_score"], float)
    assert link["similarity_score"] == round(link["similarity_score"], 4)
    assert 0.0 <= link["similarity_score"] <= 1.0


def test_mine_patterns_deterministic_ordered_output() -> None:
    nodes = [
        MathNode("A", "algebra", "Nat -> Nat", ["x", "y"]),
        MathNode("B", "geometry", "Int -> Int", ["x", "y"]),
        MathNode("C", "analysis", "Real -> Real", ["x", "y"]),
        MathNode("D", "topology", "Bool -> Bool", ["x", "y"]),
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
    ]

    first = mine_patterns(nodes)
    second = mine_patterns(nodes)
    reversed_input = mine_patterns(list(reversed(nodes)))

    assert first == second == reversed_input
    assert len(first) == 6
    pairs = [(link["source_a"], link["source_b"]) for link in first]
    assert pairs == sorted(pairs)


def test_mine_patterns_exact_match_regression() -> None:
    group = MathNode("Group", "algebra", "binary_op_associative", ["identity", "binary_op"])
    ring = MathNode("Ring", "geometry", "binary_op_associative", ["identity", "binary_op"])
    nodes = [group, ring, *_foundation()]
    graph = _graph(*nodes)

    links = mine_patterns(nodes)

    assert len(links) == 1
    link = links[0]
    assert {link["source_a"], link["source_b"]} == {"Group", "Ring"}
    assert link["similarity_score"] >= SIMILARITY_THRESHOLD
    assert link["wl_hash"] == wl_hash(group, graph) == wl_hash(ring, graph)


def test_mine_patterns_no_same_domain() -> None:
    group = MathNode("Group", "algebra", "binary_op_associative", ["identity", "binary_op"])
    monoid = MathNode("Monoid", "algebra", "binary_op_associative", ["identity", "binary_op"])
    nodes = [group, monoid, *_foundation()]

    assert mine_patterns(nodes) == []


def test_mine_patterns_threshold_parameter() -> None:
    left = MathNode("A", "algebra", "Prop", ["x", "y", "z"])
    right = MathNode("B", "geometry", "Type", ["x", "y", "w"])
    dependencies = [
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
        MathNode("z", "foundation", "leaf_z", []),
        MathNode("w", "foundation", "leaf_w", []),
    ]
    nodes = [left, right, *dependencies]

    # This pair scores 0.25: 0.20*0.5 + 0.30*0.5 + 0.50*0.0.
    assert mine_patterns(nodes, threshold=0.2) != []
    assert mine_patterns(nodes, threshold=0.3) == []


def test_sparse_score_above_threshold_matches() -> None:
    left = MathNode("A", "algebra", "Nat -> Nat × ∀", ["x", "y", "z"])
    right = MathNode("B", "geometry", "Int -> Int × ∃ =", ["x", "y", "w"])
    dependencies = [
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
        MathNode("z", "foundation", "leaf_z", []),
        MathNode("w", "foundation", "leaf_w", []),
    ]
    nodes = [left, right, *dependencies]
    graph = _graph(*nodes)

    score = structural_similarity(left, right, graph)

    # dep 0.5, neighbourhood 0.5, type-shape 2/5 -> 0.10 + 0.15 + 0.20 = 0.45.
    assert score == pytest.approx(0.45)
    assert score >= SIMILARITY_THRESHOLD
    links = mine_patterns(nodes)
    assert len(links) == 1
    assert links[0]["similarity_score"] == pytest.approx(0.45)


def test_sparse_score_below_threshold_does_not_match() -> None:
    left = MathNode("A", "algebra", "Nat -> Nat", ["x", "y"])
    right = MathNode("B", "geometry", "Prop × Type", ["x", "z"])
    dependencies = [
        MathNode("x", "foundation", "leaf_x", []),
        MathNode("y", "foundation", "leaf_y", []),
        MathNode("z", "foundation", "leaf_z", []),
    ]
    nodes = [left, right, *dependencies]
    graph = _graph(*nodes)

    score = structural_similarity(left, right, graph)

    # dep 1/3, neighbourhood 1/3, no shared type tokens -> 1/6, the low band.
    assert score == pytest.approx(1 / 6)
    assert score < SIMILARITY_THRESHOLD
    assert mine_patterns(nodes) == []
