"""Reusable Hugging Face component metadata extraction.

Every test here builds a synthetic snapshot on disk. Nothing touches the
network, nothing loads weights, and nothing executes a model: the capability
under test is extraction with integrity verification, and the boundary that
matters is that a tampered snapshot yields no result at all.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from barrot_agent.research.hf_component_metadata import (
    ComponentIntegrityError,
    extract_component_metadata,
    extract_many,
    summarize,
)

REPO_ID = "owner/Model-Name"

CARD = """---
license: mit
---

# Model-Name

Model-Name is a language model.

## Results

| Model | MMLU |
|---|---|---|
| Model-Name | 41.2 |
| Someone-Else | 77.7 |
"""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_snapshot(
    root: Path,
    *,
    repo_id: str = REPO_ID,
    files: dict[str, str] | None = None,
    license: str = "mit",
) -> Path:
    """Write a manifest-consistent snapshot directory and return it."""
    directory = root / repo_id.replace("/", "__")
    directory.mkdir(parents=True)
    payload = files or {
        "config.json": json.dumps(
            {
                "model_type": "llama",
                "architectures": ["LlamaForCausalLM"],
                "max_position_embeddings": 4096,
                "vocab_size": 32000,
            }
        ),
        "tokenizer_config.json": json.dumps(
            {"tokenizer_class": "LlamaTokenizer", "model_max_length": 4096}
        ),
        "README.md": CARD,
    }
    records = []
    for name, text in payload.items():
        target = directory / name
        target.write_text(text, encoding="utf-8")
        records.append(
            {
                "path": name,
                "local_path": str(target),
                "local_sha256": _sha(target),
                "size_bytes": target.stat().st_size,
                "status": "present",
                "blob_id": "0" * 40,
                "error": None,
            }
        )
    manifest = {
        "manifest_version": "barrot-hf-component-manifest/1",
        "repo_id": repo_id,
        "resolved_revision": "a" * 40,
        "license": license,
        "retrieved_at": "2026-12-15T00:00:00+00:00",
        "retrieved_by": "test-fixture",
        "local_dir": str(directory),
        "total_bytes": sum(record["size_bytes"] for record in records),
        "files": records,
        "notes": [],
        "errors": [],
    }
    manifest_path = directory / "barrot_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (directory / "barrot_manifest.sha256").write_text(
        _sha(manifest_path) + "  barrot_manifest.json\n", encoding="utf-8"
    )
    return directory


def test_extraction_returns_declared_facts_and_claims(tmp_path: Path) -> None:
    snapshot = _make_snapshot(tmp_path)
    payload = extract_component_metadata(snapshot)

    assert payload["repo_id"] == REPO_ID
    assert payload["revision"] == "a" * 40
    assert payload["license"] == "mit"
    assert payload["files_recorded"] == payload["files_verified"] == 3
    assert payload["config_facts"]["context_window_tokens"] == 4096
    assert payload["config_facts"]["architecture_family"] == "llamaforcausallm"
    assert payload["tokenizer_facts"]["tokenizer_class"] == "LlamaTokenizer"
    assert payload["card_facts"]["license"] == "mit"

    # Only the row naming this model is extracted; the competitor row is not.
    values = {claim["value"] for claim in payload["claims"]}
    assert "41.2" in values
    assert "77.7" not in values
    assert payload["claim_count"] == len(payload["claims"])


def test_extraction_never_measures_a_capability(tmp_path: Path) -> None:
    payload = extract_component_metadata(_make_snapshot(tmp_path))
    assert payload["capability_evidence"] == "UNMEASURED"
    assert payload["model_executed"] is False
    assert payload["network_used"] is False
    for claim in payload["claims"]:
        assert claim["benchmark"]
        assert claim["quote"]


def test_tampered_file_fails_closed(tmp_path: Path) -> None:
    snapshot = _make_snapshot(tmp_path)
    readme = snapshot / "README.md"
    # Same byte length, different content: this must fail the hash check, not
    # the cheaper size check.
    readme.write_text(
        readme.read_text(encoding="utf-8").replace("41.2", "41.3"), encoding="utf-8"
    )

    with pytest.raises(ComponentIntegrityError) as excinfo:
        extract_component_metadata(snapshot)
    assert "SHA-256" in str(excinfo.value)


def test_size_change_fails_closed_before_hashing(tmp_path: Path) -> None:
    snapshot = _make_snapshot(tmp_path)
    readme = snapshot / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8") + "\nextra\n", encoding="utf-8")

    with pytest.raises(ComponentIntegrityError) as excinfo:
        extract_component_metadata(snapshot)
    assert "size" in str(excinfo.value)


def test_tampered_manifest_fails_closed(tmp_path: Path) -> None:
    snapshot = _make_snapshot(tmp_path)
    manifest = snapshot / "barrot_manifest.json"
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["license"] = "apache-2.0"
    manifest.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    with pytest.raises(ComponentIntegrityError) as excinfo:
        extract_component_metadata(snapshot)
    assert "barrot_manifest.sha256" in str(excinfo.value)


def test_recorded_path_escaping_the_snapshot_fails_closed(tmp_path: Path) -> None:
    snapshot = _make_snapshot(tmp_path)
    manifest = snapshot / "barrot_manifest.json"
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    payload["files"][0]["local_path"] = str(outside)
    payload["files"][0]["local_sha256"] = _sha(outside)
    payload["files"][0]["size_bytes"] = outside.stat().st_size
    manifest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (snapshot / "barrot_manifest.sha256").write_text(
        _sha(manifest) + "  barrot_manifest.json\n", encoding="utf-8"
    )

    with pytest.raises(ComponentIntegrityError) as excinfo:
        extract_component_metadata(snapshot)
    assert "escapes" in str(excinfo.value)


def test_a_domain_parser_can_be_supplied(tmp_path: Path) -> None:
    """The capability is domain-neutral: callers bring their own prose parser."""
    snapshot = _make_snapshot(
        tmp_path,
        files={
            "README.md": "# Model-Name\n\nModel-Name is fine.\n",
        },
    )
    seen: list[str] = []

    def parser(text: str, repo_id: str):
        seen.append(repo_id)
        return (
            [
                {
                    "kind": "capability",
                    "benchmark": "whatever the caller defines",
                    "value": "claimed",
                    "annotation": None,
                    "variant": repo_id.split("/")[-1],
                    "quote": "Model-Name is fine.",
                    "header_quote": "",
                    "line": 3,
                    "method": "test_parser",
                }
            ],
            [],
        )

    payload = extract_component_metadata(snapshot, prose_parser=parser)
    assert seen == [REPO_ID]
    assert [claim["method"] for claim in payload["claims"]] == ["test_parser"]
    assert payload["capability_evidence"] == "UNMEASURED"


def test_extract_many_preserves_order(tmp_path: Path) -> None:
    first = _make_snapshot(tmp_path / "a", repo_id="owner/Alpha")
    second = _make_snapshot(tmp_path / "b", repo_id="owner/Beta")
    payloads = extract_many([first, second])
    assert [item["repo_id"] for item in payloads] == ["owner/Alpha", "owner/Beta"]
    assert all(item["capability_evidence"] == "UNMEASURED" for item in payloads)


def test_summary_names_verification_and_boundary(tmp_path: Path) -> None:
    line = summarize(extract_component_metadata(_make_snapshot(tmp_path)))
    assert REPO_ID in line
    assert "3/3 files verified" in line
    assert "4096 ctx" in line
    assert "capability UNMEASURED" in line


def test_extraction_imports_without_huggingface_hub() -> None:
    """Offline/Termux deployments must not need the optional integrations extra."""
    code = (
        "import sys;"
        "import barrot_agent.research.hf_component_metadata as m;"
        "assert m.CAPABILITY_ID == 'hf-component-metadata';"
        "print('huggingface_hub' in sys.modules)"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(Path(__file__).resolve().parents[1]),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "False"
