"""Reverse-engineering domain profile tests.

These tests use synthetic model cards and snapshots. They never touch the
network and never execute a model: the point is that metadata alone cannot
become measured capability.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from barrot_agent.research.hf_math_components import ComponentSnapshot
from barrot_agent.research.hf_reverse_engineering import (
    RE_CLAIM_TYPE,
    RE_DOMAIN,
    RE_PROFILE,
    _is_quantised,
    parse_re_claims,
    parse_re_html_table_claims,
)
from barrot_agent.research.scientific_discovery import (
    ScientificDiscoveryController,
    StaticResearchProblemAdapter,
)

REPO = "ylfeng/ReF-Decompile"

HTML_CARD = """
<table>
  <tr class="header"><th rowspan="2">Model/Metrics</th>
    <th colspan="2">Re-executability Rate (%)</th>
    <th colspan="2">Readability (#)</th></tr>
  <tr class="header"><td>O0</td><td>AVG</td><td>O0</td><td>AVG</td></tr>
  <tr><td colspan="5"><strong>Rule Based Decompiler</strong></td></tr>
  <tr><td>ghidra</td><td>34.76</td><td>20.12</td><td>2.98</td><td>2.57</td></tr>
  <tr><td colspan="5"><strong>End-to-End Method</strong></td></tr>
  <tr><td><a href="https://example.invalid">ReF Decompile</a></td>
      <td>85.37</td><td>61.43</td><td>4.13</td><td>3.69</td></tr>
  <tr><td>ReF Decompile+SCC</td><td>99.99</td><td>99.99</td><td>9.99</td><td>9.99</td></tr>
</table>
"""


def test_html_table_metrics_carry_grouped_headers_and_skip_ablations() -> None:
    claims = parse_re_html_table_claims(HTML_CARD, REPO)
    values = sorted(claim["value"] for claim in claims)
    assert values == sorted(["85.37", "61.43", "4.13", "3.69"])
    benchmarks = {claim["benchmark"] for claim in claims}
    assert "End-to-End Method · Re-executability Rate (%) · O0" in benchmarks
    assert "End-to-End Method · Readability (#) · AVG" in benchmarks
    # The ablation row is a different checkpoint and must not be attributed.
    assert "99.99" not in values
    # The competing decompiler is not this model either.
    assert "34.76" not in values


def test_prose_capability_and_metric_attribution() -> None:
    card = (
        "ReF-Decompile decompiles x86-64 binaries into compilable C.\n"
        "It achieves 52.1% re-executability on the held-out set.\n"
        "Some other tool decompiles binaries well and reaches 99.0%.\n"
    )
    claims, unparsed = parse_re_claims(card, REPO)
    kinds = {(claim["kind"], claim["benchmark"]) for claim in claims}
    assert ("capability", "decompilation") in kinds
    assert ("metric", "re-executability") in kinds
    assert any("99.0" in sentence for sentence in unparsed)


def test_model_name_containing_task_word_is_not_a_capability_claim() -> None:
    """'ReF-Decompile' contains 'Decompile'; the name alone proves nothing."""
    card = "<table><tr><th>Model</th><th>Score</th></tr>" \
           "<tr><td>ReF Decompile</td><td>10.0</td></tr></table>"
    claims, _ = parse_re_claims(card, REPO)
    assert all(claim["kind"] != "capability" for claim in claims)


@pytest.mark.parametrize(
    "repo_id",
    [
        "mradermacher/Qwen2.5-Coder-7B-Instruct-Ghidra-v2-GGUF",
        "someone/decompiler-awq",
        "someone/model-GPTQ",
        "ylfeng/ReF-Decompile-Q4_K_M",
    ],
)
def test_quantised_derivatives_are_rejected(repo_id: str) -> None:
    assert _is_quantised(repo_id) is True


@pytest.mark.parametrize(
    "repo_id",
    [
        "ylfeng/ReF-Decompile",
        "Divij/Qwen3.5-4B-SFT-decompiler-O0-full",
        "SecCoderX/SecCoderX_Reasoning_Vulnerability_Detection_Reward_Model",
    ],
)
def test_first_class_repositories_are_not_filtered(repo_id: str) -> None:
    assert _is_quantised(repo_id) is False


def _snapshot() -> ComponentSnapshot:
    return ComponentSnapshot(
        repo_id=REPO,
        revision="a" * 40,
        license="mit",
        manifest_sha256="b" * 64,
        local_dir="/tmp/does-not-exist",
        retrieved_at="2026-12-15T00:00:00Z",
        files=[{"path": "README.md", "verified": True, "sha256": "c" * 64}],
        config_facts={"context_window_tokens": 8192},
        tokenizer_facts={"tokenizer_class": "Qwen2Tokenizer"},
        card_facts={"license": "mit"},
        card_claims=[
            {
                "kind": "capability",
                "benchmark": "decompilation",
                "value": "claimed",
                "annotation": None,
                "variant": "ReF-Decompile",
                "quote": "ReF-Decompile decompiles x86-64 binaries into C.",
                "header_quote": "",
                "line": 1,
                "method": "prose_capability",
            }
        ],
        warnings=[],
    )


def test_bundle_keeps_claims_hypothetical_and_gate_closed() -> None:
    from barrot_agent.research.hf_math_components import build_research_bundle

    bundle = build_research_bundle([_snapshot()], profile=RE_PROFILE)
    assert bundle["bundle_version"] == "barrot-hf-re-research-bundle/1"
    assert bundle["problem"]["problem_id"] == "hf_reverse_engineering_capability"
    assert bundle["problem"]["domain"] == RE_DOMAIN
    assert bundle["claims"][0]["claim_type"] == RE_CLAIM_TYPE
    assert bundle["claims"][0]["derivation_status"] == "HYPOTHESIS"
    assert bundle["evidence"][0]["status"] == "UNASSESSED"
    assert bundle["formal_verification"] == []
    assert "capable of decompilation" in bundle["claims"][0]["statement"]

    with tempfile.TemporaryDirectory() as tmp:
        bundle_path = Path(tmp) / "bundle.json"
        bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
        adapter = StaticResearchProblemAdapter(bundle_path)
        problem, sources, claims, evidence, tracks, reviews, formal, questions = adapter.ingest()
        assert problem.problem_id == "hf_reverse_engineering_capability"
        assert formal == []
        controller = ScientificDiscoveryController(workspace=Path(tmp) / "ws")
        cycle = controller.run(adapter)
        assert cycle.status == "no_solution_claim"
        assert cycle.acceptance_gate_passed is False


def test_math_default_profile_is_unchanged() -> None:
    """The shared builder must still default to the mathematics wording."""
    from barrot_agent.research.hf_math_components import build_research_bundle

    bundle = build_research_bundle([_snapshot()])
    assert bundle["bundle_version"] == "barrot-hf-math-research-bundle/1"
    assert bundle["problem"]["problem_id"] == "hf_math_model_capability"
    assert bundle["problem"]["domain"] == "mathematics.model_capability"
