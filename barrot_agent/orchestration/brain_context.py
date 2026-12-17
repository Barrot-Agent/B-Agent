"""Bounded, provenance-preserving retrieval from Barrot's existing brain corpus."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from barrot_agent.structural_analysis.core import StructuralAnalyzer, StructuralInput

_MAX_FILES = 48
_MAX_RECORDS = 4
_MAX_CONTEXT_CHARS = 2950
_TOKEN = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = frozenset({
    "about", "after", "again", "also", "and", "are", "because", "been",
    "before", "being", "between", "but", "can", "could", "does", "for",
    "from", "have", "into", "its", "just", "more", "most", "not", "of",
    "our", "should", "that", "the", "their", "them", "there", "these",
    "this", "those", "through", "under", "use", "using", "was", "were",
    "what", "when", "where", "which", "while", "with", "would", "your",
})
_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}


def _load_records(corpus: Path) -> list[tuple[Path, dict[str, Any]]]:
    records = []
    for path in sorted(corpus.glob("*.json"))[:_MAX_FILES]:
        if path.name == "dump.json":
            continue
        try:
            stamp = path.stat().st_mtime_ns
            cached = _CACHE.get(str(path))
            if cached and cached[0] == stamp:
                data = cached[1]
            else:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    continue
                _CACHE[str(path)] = (stamp, data)
            if isinstance(data.get("domain"), str):
                records.append((path, data))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
    return records


def build_brain_context(task: str, repo_root: Path) -> str:
    """Return concise relevant corpus context; failures never block inference."""
    corpus = Path(repo_root) / "brain_corpus"
    if not corpus.is_dir() or not task.strip():
        return ""
    query = set(_TOKEN.findall(task.lower())) - _STOPWORDS
    if not query:
        return ""
    ranked = []
    for path, record in _load_records(corpus):
        fields = [
            record.get("domain", ""),
            record.get("subdomain", ""),
            record.get("description", ""),
            *(record.get("key_concepts", []) if isinstance(record.get("key_concepts"), list) else []),
            *(record.get("frameworks", []) if isinstance(record.get("frameworks"), list) else []),
        ]
        text = " ".join(str(value) for value in fields)
        tokens = set(_TOKEN.findall(text.lower())) - _STOPWORDS
        overlap = len(query & tokens)
        if overlap:
            ranked.append((overlap / max(len(query), 1), overlap, path.name, record))
    ranked.sort(key=lambda item: (-item[0], -item[1], item[2]))
    analyzer = StructuralAnalyzer()
    chunks = []
    used = 0
    for _, _, filename, record in ranked[:_MAX_RECORDS]:
        concepts = record.get("key_concepts", [])
        if not isinstance(concepts, list):
            concepts = []
        representation = {
            "domain": record.get("domain"),
            "subdomain": record.get("subdomain"),
            "description": record.get("description"),
            "key_concepts": [str(item) for item in concepts[:12]],
        }
        signature = analyzer.analyze(StructuralInput(
            representation=representation,
            representation_type="brain_corpus_knowledge_record",
            provenance={
                "source_file": f"brain_corpus/{filename}",
                "ingested_at": record.get("ingested_at"),
                "source_kind": "repository_corpus_record",
            },
        ))
        chunk = (
            f"DOMAIN: {representation['domain']} / {representation['subdomain']}\n"
            f"DESCRIPTION: {representation['description']}\n"
            f"CONCEPTS: {'; '.join(representation['key_concepts'])}\n"
            f"PROVENANCE: brain_corpus/{filename}; structural_signature={signature.identity_hash}; "
            f"constraint_status={signature.valid_region} (descriptor only; source claims not verified)"
        )
        if used + len(chunk) > _MAX_CONTEXT_CHARS:
            remaining = _MAX_CONTEXT_CHARS - used
            if remaining > 200:
                chunks.append(chunk[:remaining])
            break
        chunks.append(chunk)
        used += len(chunk)
    if not chunks:
        return ""
    return (
        "EMPIRICAL GROUNDING RULE: Cite ONLY exact numbers, percentages, deltas, confidence intervals, and file paths explicitly present in this context. Do NOT extrapolate, estimate, or invent percentages or performance gains. Label any unverified hypothesis clearly as an untested projection.\n\n"
        "RELEVANT BARROT KNOWLEDGE CORPUS (retrieved by lexical relevance; "
        "repository records are context, not independently verified facts):\n"
        + "\n\n".join(chunks)
    )


__all__ = ["build_brain_context"]
