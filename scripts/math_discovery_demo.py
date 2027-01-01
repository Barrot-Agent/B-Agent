"""End-to-end demo: mine a cross-domain structural match and verify it.

Run with ``python3 scripts/math_discovery_demo.py``.
"""

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from barrot_agent.analysis.math_hypothesis_formalizer import HypothesisFormalizer
from barrot_agent.analysis.math_pattern_miner import MathNode, mine_patterns


def build_nodes() -> list[MathNode]:
    """Mock math definitions with one cross-domain structural twin."""
    return [
        MathNode("group_def", "algebra", "binary_op_associative", ["identity", "inverse"]),
        MathNode("ring_def", "topology", "binary_op_associative", ["identity", "inverse"]),
        MathNode("magma_def", "algebra", "binary_op", ["closure"]),
    ]


def run_demo(nodes: list[MathNode] | None = None) -> dict:
    """Mine, formalize, and execute the assertion for the first candidate link."""
    nodes = build_nodes() if nodes is None else nodes
    links = mine_patterns(nodes)
    if not links:
        return {
            "nodes": nodes,
            "links": [],
            "hypothesis": None,
            "verified": False,
            "formal_proof": False,
        }

    link = links[0]
    by_id = {node.node_id: node for node in nodes}
    hypothesis = HypothesisFormalizer().formalize(
        link, by_id[link["source_a"]], by_id[link["source_b"]]
    )
    assertion_passed = True
    try:
        exec(hypothesis["python_assertion"], {}, dict(by_id))  # noqa: S102 - generated demo assertion
    except Exception:  # noqa: BLE001 - demo reports failure instead of crashing
        assertion_passed = False
    return {
        "nodes": nodes,
        "links": links,
        "hypothesis": hypothesis,
        "verified": assertion_passed,
        "formal_proof": False,
    }


def main() -> int:
    result = run_demo()
    if not result["links"]:
        print("No structural match found.")
        return 0

    print("Found structural match!")
    print(result["hypothesis"]["lean_skeleton"])
    print(
        "Structural consistency PASSED (not a formal proof)"
        if result["verified"]
        else "Structural consistency FAILED"
    )
    return 0 if result["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
