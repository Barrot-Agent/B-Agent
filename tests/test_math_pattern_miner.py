"""Tests for the WL-hash structural math pattern miner."""

from barrot_agent.analysis.math_pattern_miner import MathNode, mine_patterns, wl_hash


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


def test_mine_patterns_success() -> None:
    # Group and Ring share structure but live in different domains.
    group = MathNode("Group", "algebra", "binary_op_associative", ["identity", "binary_op"])
    ring = MathNode("Ring", "geometry", "binary_op_associative", ["identity", "binary_op"])
    nodes = [group, ring, *_foundation()]

    links = mine_patterns(nodes)

    assert len(links) == 1
    link = links[0]
    assert {link["source_a"], link["source_b"]} == {"Group", "Ring"}
    assert link["shared_structure"] == link["wl_hash"]
    assert len(link["wl_hash"]) == 64


def test_mine_patterns_no_same_domain() -> None:
    group = MathNode("Group", "algebra", "binary_op_associative", ["identity", "binary_op"])
    monoid = MathNode("Monoid", "algebra", "binary_op_associative", ["identity", "binary_op"])
    nodes = [group, monoid, *_foundation()]

    assert mine_patterns(nodes) == []
