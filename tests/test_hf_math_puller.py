"""Tests for the Hugging Face math-component puller.

All Hub calls are injected fakes: these tests never touch the network. They
focus on the safety gates (license, size, explicit selection), provenance
(pinned revision, per-file hashes, manifest), and the MMI trace.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_hf_math_puller import (
    BarrotHFMathPuller,
    HFMathPullerError,
    LicenseNotAllowed,
    MMIAppendFailed,
    SizeLimitExceeded,
)

SHA = "b7eeebb07482085ca137c5c9111efb2bc277e5df"


def _info(license_value: str = "cc-by-4.0", sha: str = SHA) -> SimpleNamespace:
    files = [
        ("config.json", 10),
        ("generation_config.json", 5),
        ("tokenizer.json", 100),
        ("README.md", 20),
        ("BIAS.md", 5),
        ("adapter_config.json", 30),
        ("adapter_model.safetensors", 200),
        ("results.png", 40),
        ("model-00001-of-00003.safetensors", 1000),
    ]
    siblings = [
        SimpleNamespace(rfilename=name, size=size, blob_id=f"blob-{index}")
        for index, (name, size) in enumerate(files)
    ]
    return SimpleNamespace(
        sha=sha,
        cardData={"license": license_value},
        gated=False,
        private=False,
        siblings=siblings,
    )


class FakeApi:
    def __init__(self, info: SimpleNamespace, models: list[SimpleNamespace] | None = None):
        self.info = info
        self.models = models or []
        self.info_calls: list[tuple[str, bool]] = []
        self.queries: list[str] = []

    def model_info(self, repo_id: str, **kwargs):
        self.info_calls.append((repo_id, bool(kwargs.get("files_metadata"))))
        return self.info

    def list_models(self, **kwargs):
        self.queries.append(kwargs.get("search"))
        if kwargs.get("search") == "AIME":
            raise RuntimeError("rate limited")
        return list(self.models)


def _fake_download_writer(calls: list[dict]):
    def download(**kwargs):
        calls.append(dict(kwargs))
        target = Path(kwargs["local_dir"]) / kwargs["filename"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"content:{kwargs['filename']}".encode())
        return str(target)

    return download


def _puller(api: FakeApi, tmp_path: Path, token: str | None = None) -> BarrotHFMathPuller:
    return BarrotHFMathPuller(
        token=token,
        cache_dir=tmp_path / "cache",
        api=api,
        download_fn=_fake_download_writer([]),
        repo_file_lister=lambda **kwargs: [],
    )


def test_plan_selects_lightweight_components_and_excludes_shards(tmp_path: Path) -> None:
    api = FakeApi(_info())
    puller = _puller(api, tmp_path)

    plan = puller.plan_components("nvidia/OpenMath-Nemotron-14B", max_total_bytes=10_000)

    paths = {item["path"] for item in plan["files"]}
    assert "config.json" in paths
    assert "tokenizer.json" in paths
    assert "README.md" in paths
    assert "adapter_config.json" in paths
    assert "model-00001-of-00003.safetensors" not in paths
    assert "results.png" not in paths
    assert plan["revision"] == SHA
    assert plan["license"] == "cc-by-4.0"
    assert plan["total_bytes"] == 370
    assert api.info_calls == [("nvidia/OpenMath-Nemotron-14B", True)]


def test_plan_refuses_unreviewed_license(tmp_path: Path) -> None:
    puller = _puller(FakeApi(_info(license_value="llama3")), tmp_path)

    with pytest.raises(LicenseNotAllowed, match="llama3"):
        puller.plan_components("meta/Llama-Test")


def test_plan_accepts_explicitly_reviewed_license(tmp_path: Path) -> None:
    puller = _puller(FakeApi(_info(license_value="llama3")), tmp_path)

    plan = puller.plan_components("meta/Llama-Test", allow_license=["llama3"])

    assert plan["license"] == "llama3"


def test_plan_refuses_selection_above_byte_cap(tmp_path: Path) -> None:
    puller = _puller(FakeApi(_info()), tmp_path)

    with pytest.raises(SizeLimitExceeded, match="above the 100-byte cap"):
        puller.plan_components("nvidia/OpenMath-Nemotron-14B", max_total_bytes=100)


def test_explicit_weight_component_is_allowed_only_within_cap(tmp_path: Path) -> None:
    puller = _puller(FakeApi(_info()), tmp_path)
    shard = "model-00001-of-00003.safetensors"

    plan = puller.plan_components(
        "nvidia/OpenMath-Nemotron-14B",
        components=[shard],
        max_total_bytes=2_000,
    )
    assert [item["path"] for item in plan["files"]] == [shard]

    with pytest.raises(SizeLimitExceeded):
        puller.plan_components(
            "nvidia/OpenMath-Nemotron-14B",
            components=[shard],
            max_total_bytes=500,
        )


def test_unknown_explicit_component_is_refused(tmp_path: Path) -> None:
    puller = _puller(FakeApi(_info()), tmp_path)

    with pytest.raises(HFMathPullerError, match="does not contain"):
        puller.plan_components("nvidia/OpenMath-Nemotron-14B", components=["nope.bin"])


def test_invalid_repo_id_is_refused_before_api_call(tmp_path: Path) -> None:
    api = FakeApi(_info())
    puller = _puller(api, tmp_path)

    with pytest.raises(HFMathPullerError, match="invalid repository id"):
        puller.plan_components("../escape")

    assert api.info_calls == []


def test_pull_writes_hashed_manifest_and_mmi_record(tmp_path: Path) -> None:
    api = FakeApi(_info())
    calls: list[dict] = []
    puller = BarrotHFMathPuller(
        token="hf_secret_value",
        cache_dir=tmp_path / "cache",
        api=api,
        download_fn=_fake_download_writer(calls),
        repo_file_lister=lambda **kwargs: [],
    )
    ledger_path = tmp_path / "ledger.jsonl"

    target = puller.pull_components(
        "nvidia/OpenMath-Nemotron-14B",
        mmi_ledger=ledger_path,
    )

    manifest_path = target / "barrot_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["resolved_revision"] == SHA
    assert manifest["license"] == "cc-by-4.0"
    assert manifest["local_dir"] == str(target)
    assert all(call["revision"] == SHA for call in calls)
    assert len(calls) == len(manifest["files"])
    assert all(record["status"] == "present" for record in manifest["files"])
    for record in manifest["files"]:
        assert record["local_sha256"] == hashlib.sha256(
            Path(record["local_path"]).read_bytes()
        ).hexdigest()

    assert "hf_secret_value" not in manifest_path.read_text(encoding="utf-8")

    ledger = MMILedger(ledger_path)
    assert ledger.verify() is True
    record = ledger._records()[0]
    assert record["event"] == "hf_math_component_pull"
    assert record["source_id"] == "nvidia/OpenMath-Nemotron-14B"
    assert record["result_hash"] == hashlib.sha256(manifest_path.read_bytes()).hexdigest()


def test_pull_without_mmi_still_writes_manifest(tmp_path: Path) -> None:
    puller = _puller(FakeApi(_info()), tmp_path)

    target = puller.pull_components(
        "nvidia/OpenMath-Nemotron-14B",
        record_mmi=False,
    )

    assert (target / "barrot_manifest.json").exists()


def test_mmi_failure_preserves_manifest_and_raises(tmp_path: Path) -> None:
    puller = _puller(FakeApi(_info()), tmp_path)
    ledger_directory = tmp_path / "ledger_is_a_directory"
    ledger_directory.mkdir()

    with pytest.raises(MMIAppendFailed) as caught:
        puller.pull_components(
            "nvidia/OpenMath-Nemotron-14B",
            mmi_ledger=ledger_directory,
        )

    assert caught.value.manifest_path.exists()


def test_discovery_deduplicates_bounds_probes_and_records_failures(tmp_path: Path) -> None:
    math_model = SimpleNamespace(
        id="org/math-model",
        downloads=10_000,
        likes=100,
        tags=["math", "safetensors", "text-generation"],
        pipeline_tag="text-generation",
        library_name="transformers",
        cardData={"license": "apache-2.0"},
        gated=False,
        private=False,
        sha="a" * 40,
    )
    generic_model = SimpleNamespace(
        id="org/generic-model",
        downloads=20_000,
        likes=50,
        tags=["text-generation"],
        pipeline_tag="text-generation",
        library_name="transformers",
        cardData={"license": "mit"},
        gated=False,
        private=False,
        sha="c" * 40,
    )
    low_likes = SimpleNamespace(
        id="org/low-likes",
        downloads=1,
        likes=1,
        tags=["math"],
        pipeline_tag="text-generation",
        library_name="transformers",
        cardData={"license": "mit"},
        gated=False,
        private=False,
        sha="d" * 40,
    )
    api = FakeApi(_info(), models=[math_model, generic_model, low_likes])
    puller = BarrotHFMathPuller(
        cache_dir=tmp_path / "cache",
        api=api,
        download_fn=_fake_download_writer([]),
        repo_file_lister=lambda **kwargs: [],
    )

    candidates = puller.discover(max_results=5, min_likes=20, probe_components=False)

    assert [candidate.repo_id for candidate in candidates] == [
        "org/math-model",
        "org/generic-model",
    ]
    assert candidates[0].converge_score >= candidates[1].converge_score
    assert len(api.queries) == len(puller.last_discovery["queries_attempted"])
    assert puller.last_discovery["queries_failed"][0]["query"] == "AIME"

    catalog_path = puller.save_catalog(candidates)
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert catalog["catalog_version"] == "barrot-hf-math-catalog/1"
    assert catalog["score_kind"] == "heuristic_keyword_score"
    assert [item["repo_id"] for item in catalog["candidates"]] == [
        "org/math-model",
        "org/generic-model",
    ]
