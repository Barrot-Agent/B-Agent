from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.sources.huggingface_mmi import ingest_huggingface_model_info


@dataclass
class ModelInfo:
    model_id: str = "org/example-model"
    author: str = "org"
    tags: list[str] | None = None
    pipeline_tag: str | None = "text-generation"
    downloads: int = 120
    likes: int = 7


def test_huggingface_metadata_enters_canonical_mmi(tmp_path):
    ledger_path = tmp_path / "mmi.jsonl"
    result = ingest_huggingface_model_info(
        ModelInfo(tags=["transformers", "text-generation"]),
        need_id="need-hf-review",
        ledger_path=str(ledger_path),
    )

    assert result.source.source_type == "huggingface_model_metadata"
    assert result.source.uri == "https://huggingface.co/org/example-model"
    assert result.source.provenance["publisher"] == "org"
    assert result.source.content_hash
    assert result.protocol_complete is False
    assert result.knowledge_complete is False
    assert result.evidence == []
    assert MMILedger(ledger_path).verify()

    records = [json.loads(line) for line in ledger_path.read_text().splitlines()]
    assert [item["event"] for item in records] == [
        "MMI_EXECUTION_RECEIVED",
        "MMI_EXECUTION_RESULT",
    ]
    assert records[0]["payload"]["source_type"] == "huggingface_model_metadata"


def test_huggingface_metadata_hash_is_stable_for_same_observation(tmp_path):
    first = ingest_huggingface_model_info(
        ModelInfo(tags=["b", "a", "a"]),
        need_id="need-hf-review",
        ledger_path=str(tmp_path / "first.jsonl"),
    )
    second = ingest_huggingface_model_info(
        ModelInfo(tags=["a", "b"]),
        need_id="need-hf-review",
        ledger_path=str(tmp_path / "second.jsonl"),
    )

    assert first.source.content_hash == second.source.content_hash
    assert first.source.source_id == second.source.source_id


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"model_id": ""}, "model_id"),
        ({"model_id": "org/model with spaces"}, "model_id"),
        ({"downloads": -1}, "downloads"),
        ({"likes": True}, "likes"),
        ({"tags": ["ok", 3]}, "tags"),
    ],
)
def test_invalid_huggingface_metadata_is_rejected(tmp_path, changes, message):
    values = ModelInfo().__dict__ | changes
    info = ModelInfo(**values)
    with pytest.raises(ValueError, match=message):
        ingest_huggingface_model_info(
            info,
            need_id="need-hf-review",
            ledger_path=str(tmp_path / "mmi.jsonl"),
        )


def test_missing_need_id_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="need_id"):
        ingest_huggingface_model_info(
            ModelInfo(),
            need_id=" ",
            ledger_path=str(tmp_path / "mmi.jsonl"),
        )
