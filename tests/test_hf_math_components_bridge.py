"""Tests for the Hugging Face component -> research engine bridge.

Every fixture is local: no network and no ``huggingface_hub`` call. The tests
focus on hash verification, evidence separation, bundle compatibility with the
existing research engine, and fail-closed behavior.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.research import (
    ClaimStatus,
    ComponentIntegrityError,
    HandoffError,
    ResearchState,
    ScientificDiscoveryController,
    StaticResearchProblemAdapter,
    build_research_bundle,
    hf_math_handoff,
    load_snapshot,
    load_snapshots,
    rank_track_candidates,
)

REVISION = "a" * 40
MODEL = "org/Math-7B"


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_snapshot(
    root: Path,
    *,
    repo_id: str = MODEL,
    revision: str = REVISION,
    license_value: str = "apache-2.0",
    readme: str | None = None,
) -> Path:
    repo_dir = root / repo_id.replace("/", "__")
    repo_dir.mkdir(parents=True)
    config = {
        "model_type": "qwen2",
        "architectures": ["Qwen2ForCausalLM"],
        "max_position_embeddings": 32768,
        "vocab_size": 152064,
        "hidden_size": 3584,
        "num_hidden_layers": 28,
        "torch_dtype": "bfloat16",
    }
    tokenizer_config = {
        "tokenizer_class": "Qwen2Tokenizer",
        "model_max_length": 131072,
        "chat_template": "{{ messages }}",
    }
    index = {
        "metadata": {"total_size": 15_000_000_000},
        "weight_map": {
            "model.embed_tokens.weight": "model-00001-of-00002.safetensors",
            "model.layers.0.mlp.weight": "model-00002-of-00002.safetensors",
        },
    }
    if readme is None:
        readme = f"""---
license: {license_value}
base_model:
- org/Base-7B
datasets:
- org/MathData
library_name: transformers
tags:
- math
---

# Math-7B

| Model | AIME24 | MATH |
|---|---|---|
| Math-7B | 50.0 | 80.0 |
| Math-7B CoT | 55.0 (60.0) | 85.0 |
| Math-7B-Instruct | 99.0 | 99.0 |
| Other-Model | 10.0 | 20.0 |

Math-7B scores 92.5 on the GSM8K benchmark.

Math-7B, Math-7B CoT, and Math-7B-Instruct score 1.0, 2.0, and 3.0 on the MATH benchmark.
"""
    files = {
        "config.json": json.dumps(config, indent=2),
        "tokenizer_config.json": json.dumps(tokenizer_config, indent=2),
        "model.safetensors.index.json": json.dumps(index, indent=2),
        "README.md": readme,
    }
    records = []
    for name, content in files.items():
        target = repo_dir / name
        target.write_text(content, encoding="utf-8")
        records.append(
            {
                "path": name,
                "size_bytes": target.stat().st_size,
                "blob_id": f"blob-{name}",
                "local_path": str(target),
                "local_sha256": _sha(target),
                "status": "present",
                "error": None,
            }
        )
    manifest = {
        "manifest_version": "barrot-hf-component-manifest/1",
        "repo_id": repo_id,
        "resolved_revision": revision,
        "license": license_value,
        "license_url": f"https://huggingface.co/{repo_id}",
        "gated": False,
        "private": False,
        "retrieved_at": "2026-12-14T15:16:40+00:00",
        "retrieved_by": "test",
        "library_version": "0.23.5",
        "api_endpoint": "https://huggingface.co",
        "score_kind": "not_a_capability_measure",
        "notes": [],
        "local_dir": str(repo_dir),
        "total_bytes": sum(record["size_bytes"] for record in records),
        "files": records,
        "errors": [],
    }
    manifest_path = repo_dir / "barrot_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    (repo_dir / "barrot_manifest.sha256").write_text(
        f"{_sha(manifest_path)}  barrot_manifest.json\n", encoding="utf-8"
    )
    return repo_dir


def test_snapshot_verifies_hashes_and_extracts_observed_facts(tmp_path: Path) -> None:
    _write_snapshot(tmp_path)

    snapshot = load_snapshot(tmp_path / "org__Math-7B")

    assert snapshot.repo_id == MODEL
    assert snapshot.revision == REVISION
    assert snapshot.config_facts["model_type"] == "qwen2"
    assert snapshot.config_facts["context_window_tokens"] == 32768
    assert snapshot.config_facts["weight_shard_count"] == 2
    assert snapshot.tokenizer_facts["chat_template_present"] is True
    assert snapshot.card_facts["license"] == "apache-2.0"
    assert snapshot.card_facts["base_model"] == ["org/Base-7B"]
    assert all(item["verified"] for item in snapshot.files)
    assert any("context disagreement" in warning for warning in snapshot.warnings)

    variants = {claim["variant"] for claim in snapshot.card_claims}
    assert "Math-7B" in variants
    assert "Math-7B CoT" in variants
    # A different checkpoint in the same table is not a claim about this model.
    assert "Math-7B-Instruct" not in variants
    assert "Other-Model" not in variants
    assert {claim["benchmark"] for claim in snapshot.card_claims} == {"AIME24", "MATH", "GSM8K"}
    annotation = [claim for claim in snapshot.card_claims if claim["variant"] == "Math-7B CoT"]
    assert any(claim["annotation"] == "60.0" for claim in annotation)
    prose = [claim for claim in snapshot.card_claims if claim["method"] == "prose_pattern"]
    assert len(prose) == 1
    assert prose[0]["benchmark"] == "GSM8K"
    assert prose[0]["value"] == "92.5"
    # The slash-list sentence is ambiguous and must be preserved, never guessed.
    assert snapshot.card_facts["unparsed_benchmark_sentences"]
    assert any(
        "expected one score" in item["reason"]
        for item in snapshot.card_facts["unparsed_benchmark_sentences"]
    )


def test_tampered_file_fails_closed(tmp_path: Path) -> None:
    repo_dir = _write_snapshot(tmp_path)
    target = repo_dir / "config.json"
    # Same byte length, different content: only the digest can catch this.
    target.write_text(
        target.read_text(encoding="utf-8").replace("qwen2", "qwen3"), encoding="utf-8"
    )

    with pytest.raises(ComponentIntegrityError, match="SHA-256 mismatch"):
        load_snapshot(repo_dir)


def test_missing_manifest_sidecar_fails_closed(tmp_path: Path) -> None:
    repo_dir = _write_snapshot(tmp_path)
    (repo_dir / "barrot_manifest.sha256").unlink()

    with pytest.raises(ComponentIntegrityError, match="barrot_manifest.sha256"):
        load_snapshot(repo_dir)


def test_bundle_keeps_model_card_claims_unverified(tmp_path: Path) -> None:
    _write_snapshot(tmp_path)
    snapshots = load_snapshots(tmp_path)

    bundle = build_research_bundle(snapshots)

    assert bundle["problem"]["primary_claims"]
    assert len(bundle["claims"]) == 5
    assert all(claim["claim_type"] == "model_capability_claim" for claim in bundle["claims"])
    assert all(
        claim["derivation_status"] == ClaimStatus.HYPOTHESIS.value for claim in bundle["claims"]
    )
    assert all(claim["confidence"] == 0.0 for claim in bundle["claims"])
    assert all(
        evidence["status"] == ClaimStatus.UNASSESSED.value for evidence in bundle["evidence"]
    )
    assert all(
        evidence["independence"] == "same_model_confirmation" for evidence in bundle["evidence"]
    )
    assert bundle["formal_verification"] == []
    assert bundle["provenance"]["capability_evidence"] == "UNMEASURED"


def test_bundle_is_ingestable_by_the_existing_research_engine(tmp_path: Path) -> None:
    _write_snapshot(tmp_path)
    bundle = build_research_bundle(load_snapshots(tmp_path))
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")

    adapter = StaticResearchProblemAdapter(bundle_path)
    problem, sources, claims, evidence, tracks, reviews, formal_specs, questions = adapter.ingest()

    assert problem.problem_id == "hf_math_model_capability"
    assert len(sources) == 1
    assert len(claims) == len(evidence) == len(reviews) == 5
    assert len(tracks) == 1
    assert formal_specs == []
    assert questions

    controller = ScientificDiscoveryController(workspace=tmp_path / "workspace")
    planned = controller.run(adapter, stop_after_state=ResearchState.TRACK_PLANNING)
    assert planned.status == "checkpointed"
    assert planned.current_state == ResearchState.TRACK_PLANNING.value
    assert planned.tracks_planned is True

    cycle = controller.run(adapter)
    # Metadata alone can never satisfy the acceptance gate.
    assert cycle.status == "no_solution_claim"
    assert cycle.acceptance_gate_passed is False


def test_candidate_ranking_is_feasibility_only(tmp_path: Path) -> None:
    _write_snapshot(tmp_path, license_value="apache-2.0")
    _write_snapshot(
        tmp_path,
        repo_id="org/Restricted-7B",
        revision="b" * 40,
        license_value="llama3",
    )
    snapshots = load_snapshots(tmp_path)

    eligible = [
        item
        for item in rank_track_candidates(snapshots, required_context_tokens=8192)
        if item["eligible"]
    ]
    assert [item["repo_id"] for item in eligible] == [MODEL]
    assert eligible[0]["eligible"] is True

    all_candidates = rank_track_candidates(snapshots, required_context_tokens=131072)
    assert all(item["eligible"] is False for item in all_candidates)
    assert all(item["capability_evidence"] == "UNMEASURED" for item in all_candidates)
    assert all(item["score_kind"] == "evaluation_feasibility_only" for item in all_candidates)


def test_handoff_writes_artifacts_and_mmi_trace(tmp_path: Path) -> None:
    _write_snapshot(tmp_path / "components")
    ledger_path = tmp_path / "ledger.jsonl"

    result = hf_math_handoff(
        component_root=tmp_path / "components",
        output_dir=tmp_path / "out",
        mmi_ledger=ledger_path,
    )

    assert Path(result["artifacts"]["registry"]).exists()
    assert Path(result["artifacts"]["bundle"]).exists()
    assert Path(result["artifacts"]["report"]).exists()
    assert result["claim_count"] == 5
    assert result["capability_evidence"] == "UNMEASURED"

    ledger = MMILedger(ledger_path)
    assert ledger.verify() is True
    record = ledger._records()[0]
    assert record["event"] == "hf_math_research_handoff"
    assert record["result_hash"] == result["hashes"]["bundle"]
    assert record["source_id"] == MODEL


def test_handoff_refuses_unrelated_repo_filter(tmp_path: Path) -> None:
    _write_snapshot(tmp_path / "components")

    with pytest.raises(HandoffError, match="no snapshots match"):
        hf_math_handoff(
            component_root=tmp_path / "components",
            output_dir=tmp_path / "out",
            repo_ids=["other/model"],
            record_mmi=False,
        )
