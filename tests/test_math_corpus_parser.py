"""Tests for the JSON math corpus parser."""

import json
from pathlib import Path

import pytest

from barrot_agent.analysis.math_corpus_parser import MathCorpusError, load_math_nodes
from barrot_agent.analysis.math_pattern_miner import MathNode, mine_patterns

SAMPLE_PATH = Path(__file__).resolve().parents[1] / "data" / "math_corpus_sample.json"


def test_load_valid_corpus(tmp_path) -> None:
    path = tmp_path / "corpus.json"
    path.write_text(
        json.dumps(
            [
                {
                    "id": "group_def",
                    "domain": "algebra",
                    "signature": "binary_op_associative",
                    "deps": ["identity", "inverse"],
                },
                {
                    "id": "space_def",
                    "domain": "topology",
                    "signature": "open_sets",
                    "deps": ["union", "intersection"],
                },
            ]
        ),
        encoding="utf-8",
    )

    nodes = load_math_nodes(str(path))

    assert len(nodes) == 2
    assert all(isinstance(node, MathNode) for node in nodes)
    assert nodes[0].node_id == "group_def"
    assert nodes[0].domain == "algebra"
    assert nodes[0].type_signature == "binary_op_associative"
    assert nodes[0].dependencies == ["identity", "inverse"]
    assert nodes[1].node_id == "space_def"


def test_load_missing_file(tmp_path) -> None:
    with pytest.raises(MathCorpusError, match="not found"):
        load_math_nodes(str(tmp_path / "missing.json"))


def test_load_malformed_json(tmp_path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("[{not valid json", encoding="utf-8")

    with pytest.raises(MathCorpusError, match="invalid JSON"):
        load_math_nodes(str(path))


def test_end_to_end_mining() -> None:
    nodes = load_math_nodes(str(SAMPLE_PATH))

    links = mine_patterns(nodes)

    assert len(nodes) >= 6
    assert len(links) == 1
    by_id = {node.node_id: node for node in nodes}
    link = links[0]
    assert {by_id[link["source_a"]].domain, by_id[link["source_b"]].domain} == {
        "algebra",
        "topology",
    }
    assert {link["source_a"], link["source_b"]} == {"group_def", "topological_group"}
