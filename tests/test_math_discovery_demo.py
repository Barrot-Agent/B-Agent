"""Tests for the end-to-end math discovery demo."""

from scripts.math_discovery_demo import run_demo


def test_pipeline_finds_match() -> None:
    result = run_demo()

    assert len(result["links"]) == 1
    link = result["links"][0]
    assert {link["source_a"], link["source_b"]} == {"group_def", "ring_def"}
    assert "magma_def" not in {link["source_a"], link["source_b"]}


def test_empty_result_keeps_consistent_shape() -> None:
    result = run_demo([])

    assert result["links"] == []
    assert result["hypothesis"] is None
    assert result["verified"] is False
    assert result["formal_proof"] is False


def test_pipeline_verification() -> None:
    result = run_demo()

    assertion = result["hypothesis"]["python_assertion"]
    assert assertion.startswith("assert ")
    namespace = {node.node_id: node for node in result["nodes"]}
    exec(assertion, {}, namespace)
    assert result["verified"] is True
    assert result["formal_proof"] is False
