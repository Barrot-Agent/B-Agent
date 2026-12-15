"""Reusable metadata extraction for pinned Hugging Face component snapshots.

This module is a *facade*, not a pipeline. It exposes the smallest useful
surface of :mod:`barrot_agent.research.hf_math_components` under a
domain-neutral name so that capability callers do not have to know that the
implementation began life as a mathematics benchmark bridge.

What this capability does
-------------------------
Reads a snapshot that was already pulled and hash-verified, and returns its
declared metadata: config facts, tokenizer facts, model-card front matter, and
any claims the card makes about the model. Nothing is downloaded, executed, or
trusted.

What this capability does not do
--------------------------------
* No network access and no ``huggingface_hub`` import; the module works on a
  Termux/offline deployment and on base installs without the integrations
  extra.
* No weights are loaded and no model is executed. ``capability_evidence`` is
  always ``UNMEASURED``.
* A publisher's model card is a claim, never a measurement. Extracted claims
  remain ``HYPOTHESIS`` until something independent reproduces them.

Integrity is not optional: :func:`extract_component_metadata` verifies the
manifest sidecar and every recorded file hash, and raises
:class:`ComponentIntegrityError` on any mismatch rather than returning partial
facts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable

from barrot_agent.research.hf_math_components import (
    DEFAULT_COMPONENT_ROOT,
    DEFAULT_LICENSE_ALLOWLIST,
    BundleProfile,
    ComponentIntegrityError,
    ComponentSnapshot,
    build_research_bundle,
    load_snapshot,
    load_snapshots,
    rank_track_candidates,
)

ProseParser = Callable[[str, str], tuple[list[dict[str, Any]], list[str]]]

__all__ = [
    "CAPABILITY_ID",
    "DEFAULT_COMPONENT_ROOT",
    "DEFAULT_LICENSE_ALLOWLIST",
    "BundleProfile",
    "ComponentIntegrityError",
    "ComponentSnapshot",
    "build_research_bundle",
    "extract_component_metadata",
    "extract_many",
    "load_snapshot",
    "load_snapshots",
    "rank_track_candidates",
    "summarize",
]

#: Capability identifier used by the skill index and the capability catalogue.
CAPABILITY_ID = "hf-component-metadata"


def extract_component_metadata(
    component_dir: str | Path,
    *,
    prose_parser: ProseParser | None = None,
) -> dict[str, Any]:
    """Return the verified metadata of one pulled snapshot as a plain dict.

    Raises :class:`ComponentIntegrityError` when the manifest sidecar does not
    match, when a recorded file hash or size differs, or when a recorded path
    escapes the snapshot directory. A failed verification returns nothing
    rather than a partially trusted result.
    """
    snapshot = load_snapshot(component_dir, prose_parser=prose_parser)
    return _snapshot_payload(snapshot)


def extract_many(
    component_dirs: Iterable[str | Path],
    *,
    prose_parser: ProseParser | None = None,
) -> list[dict[str, Any]]:
    """Extract metadata for several snapshots, preserving input order."""
    return [
        extract_component_metadata(directory, prose_parser=prose_parser)
        for directory in component_dirs
    ]


def summarize(payload: dict[str, Any]) -> str:
    """One-line, human-readable summary of an extraction payload."""
    verified = payload.get("files_verified") or 0
    total = payload.get("files_recorded") or 0
    claims = payload.get("claim_count") or 0
    context = (payload.get("config_facts") or {}).get("context_window_tokens")
    context_text = f"{context} ctx" if context else "ctx unknown"
    return (
        f"{payload.get('repo_id', '?')}@{str(payload.get('revision', ''))[:12]} "
        f"[{payload.get('license') or 'license unknown'}] "
        f"{verified}/{total} files verified, {context_text}, "
        f"{claims} card claim(s), capability {payload.get('capability_evidence', 'UNMEASURED')}"
    )


def _snapshot_payload(snapshot: ComponentSnapshot) -> dict[str, Any]:
    files = list(snapshot.files)
    return {
        "repo_id": snapshot.repo_id,
        "revision": snapshot.revision,
        "license": snapshot.license,
        "manifest_sha256": snapshot.manifest_sha256,
        "retrieved_at": snapshot.retrieved_at,
        "source_id": snapshot.source_id,
        "files_recorded": len(files),
        "files_verified": sum(1 for item in files if item.get("verified")),
        "config_facts": dict(snapshot.config_facts),
        "tokenizer_facts": dict(snapshot.tokenizer_facts),
        "card_facts": dict(snapshot.card_facts),
        "claim_count": len(snapshot.card_claims),
        "claims": [dict(claim) for claim in snapshot.card_claims],
        "warnings": list(snapshot.warnings),
        # Fixed by construction: extraction never measures a capability.
        "capability_evidence": snapshot.capability_evidence,
        "model_executed": False,
        "network_used": False,
    }
