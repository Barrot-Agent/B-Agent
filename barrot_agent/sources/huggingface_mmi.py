"""Hugging Face model-metadata ingestion through Barrot's canonical MMI engine.

This adapter records Hub metadata as a source artifact. It does not download model
weights, execute model code, certify model behavior, or mark MMI knowledge complete.
"""
from __future__ import annotations

from hashlib import sha256
import json
from typing import Any
from urllib.parse import quote

from barrot_agent.ingestion.mmi_execution import (
    MMIExecutionEngine,
    MMIExecutionInput,
)
from barrot_agent.sources.mmi_adapter import MMIIngestionRequest


def _canonical_json(value: dict[str, Any]) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def ingest_huggingface_model_info(
    info: Any,
    *,
    need_id: str,
    ledger_path: str = ".barrot/mmi/execution_ledger.jsonl",
):
    """Send existing HuggingFaceMCP.model_info output through canonical MMI.

    The returned MMIResult remains incomplete until downstream decomposition,
    independent corroboration, gap analysis, reconciliation, and verification
    are actually supplied. Metadata is treated as an observation from one source.
    """
    model_id = getattr(info, "model_id", None)
    author = getattr(info, "author", None)
    tags = getattr(info, "tags", None)
    pipeline_tag = getattr(info, "pipeline_tag", None)
    downloads = getattr(info, "downloads", None)
    likes = getattr(info, "likes", None)

    if not isinstance(model_id, str) or not model_id.strip() or any(c.isspace() for c in model_id):
        raise ValueError("Hugging Face model_id must be a non-empty Hub identifier")
    if not isinstance(need_id, str) or not need_id.strip():
        raise ValueError("need_id is required to link the source to an acquisition need")
    if author is not None and not isinstance(author, str):
        raise ValueError("author must be a string or None")
    if tags is None:
        tags = []
    if not isinstance(tags, (list, tuple)) or any(not isinstance(tag, str) for tag in tags):
        raise ValueError("tags must be a sequence of strings")
    if pipeline_tag is not None and not isinstance(pipeline_tag, str):
        raise ValueError("pipeline_tag must be a string or None")
    for label, value in (("downloads", downloads), ("likes", likes)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{label} must be a non-negative integer")

    metadata = {
        "schema": "barrot.huggingface.model-metadata.v1",
        "model_id": model_id,
        "author": author or "",
        "tags": sorted(set(tags)),
        "pipeline_tag": pipeline_tag,
        "downloads": downloads,
        "likes": likes,
    }
    content = _canonical_json(metadata)
    digest = sha256(content).hexdigest()
    source_uri = "https://huggingface.co/" + quote(model_id, safe="/")
    request = MMIIngestionRequest(
        target_id=f"hf-model-{digest[:24]}",
        need_id=need_id,
        source_uri=source_uri,
        source_type="huggingface_model_metadata",
        name=model_id,
        purpose="Research and assess Hugging Face model metadata",
        requested_version="metadata-v1",
        publisher=author or "Hugging Face Hub",
        mmi_required=True,
        independent_corroboration_required=True,
        max_component_depth=4,
        max_provenance_depth=4,
        provenance_requirements=[
            "Hugging Face model identifier",
            "canonical metadata content hash",
            "retrieval timestamp",
            "publisher/author when supplied",
        ],
        verification_requirements=[
            "metadata schema validation",
            "independent source corroboration before factual promotion",
        ],
    )
    execution_input = MMIExecutionInput(
        request=request,
        content=content,
        content_type="application/vnd.barrot.huggingface-model-metadata+json",
        source_version="metadata-v1",
        retrieval_uri=source_uri,
    )
    return MMIExecutionEngine(ledger_path).execute(execution_input)
