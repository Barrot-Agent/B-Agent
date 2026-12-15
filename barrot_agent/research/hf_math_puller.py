#!/usr/bin/env python3
"""Barrot -> Hugging Face math component puller (canonical package module).

Discovers models that advertise math/reasoning metadata and pulls only the
lightweight, reusable parts (configs, tokenizer files, model card, optional
adapter metadata) for local inspection. It never downloads full weight shards
unless they are explicitly requested and fit the size cap.

This is a catalog/acquisition helper. It is not a second math discovery
engine, and ``converge_score`` is a keyword heuristic, not a measurement of
mathematical capability or of convergence with
``barrot_agent.research.scientific_discovery``. Pulled snapshots are turned
into research-engine inputs by ``barrot_agent.research.hf_math_components``.

``huggingface_hub`` is an optional integration dependency; importing the
``barrot_agent.research`` package does not import this module. The repository
root ``barrot_hf_math_puller.py`` is a compatibility shim that re-exports this
module and its CLI.

Every pull records and pins the repository commit, license, selected files,
byte sizes, local SHA-256 hashes, and an append-only MMI ledger event.

Usage:
    python barrot_hf_math_puller.py --discover
    python barrot_hf_math_puller.py --inspect nvidia/OpenMath-Nemotron-14B
    python barrot_hf_math_puller.py --pull nvidia/OpenMath-Nemotron-14B

Authentication is read from ``HF_TOKEN`` / ``HUGGINGFACE_HUB_TOKEN``. There is
deliberately no ``--token`` flag: command-line tokens leak into shell history
and process listings.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

try:
    import huggingface_hub
    from huggingface_hub import HfApi, hf_hub_download, list_repo_files
    from huggingface_hub.utils import HfHubHTTPError
except ImportError as exc:  # pragma: no cover - exercised only on minimal installs
    raise SystemExit(
        "huggingface_hub is required (repo pin: >=0.23.0,<0.31). "
        "Install the repo integrations extra rather than an unpinned upgrade."
    ) from exc

from barrot_agent.ingestion.mmi_ledger import MMILedger

REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = Path(os.environ.get("BARROT_HF_CACHE", REPO_ROOT / ".barrot" / "hf_math_components"))
DEFAULT_MMI_LEDGER = REPO_ROOT / ".barrot" / "mmi" / "execution_ledger.jsonl"

__all__ = [
    "BarrotHFMathPuller",
    "HFMathPullerError",
    "LicenseNotAllowed",
    "MMIAppendFailed",
    "ModelCandidate",
    "PullFailed",
    "SizeLimitExceeded",
    "main",
]

CATALOG_VERSION = "barrot-hf-math-catalog/1"
MANIFEST_VERSION = "barrot-hf-component-manifest/1"
MMI_EVENT = "hf_math_component_pull"
SCORE_KIND = "heuristic_keyword_score"

# Search terms for models that claim math/reasoning capability.
MATH_QUERIES = [
    "math reasoning",
    "mathematical reasoning",
    "theorem proving",
    "symbolic math",
    "competition math",
    "AIME",
    "MATH benchmark",
    "OpenMath",
    "DeepSeekMath",
    "Qwen math",
    "Phi reasoning",
    "chain of thought math",
]

PREFERRED_TAGS = {
    "text-generation",
    "conversational",
    "math",
    "mathematics",
    "reasoning",
    "theorem-proving",
    "competition-math",
    "code",
    "pytorch",
    "safetensors",
    "peft",
    "lora",
}

PERMISSIVE_LICENSES = {
    "apache-2.0",
    "mit",
    "bsd-2-clause",
    "bsd-3-clause",
    "isc",
    "cc0-1.0",
    "cc-by-4.0",
}

# Lightweight files worth pulling by default. Full weight shards are excluded.
_COMPONENT_ORDER = {
    "config.json": 0,
    "generation_config.json": 1,
    "tokenizer_config.json": 2,
    "special_tokens_map.json": 3,
    "tokenizer.json": 4,
    "tokenizer.model": 5,
    "vocab.json": 6,
    "merges.txt": 7,
    "added_tokens.json": 8,
    "chat_template.jinja": 9,
    "preprocessor_config.json": 10,
    "adapter_config.json": 11,
    "adapter_model.safetensors": 12,
    "adapter_model.bin": 13,
    "README.md": 20,
    "model.safetensors.index.json": 30,
    "pytorch_model.bin.index.json": 31,
}

_REPO_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_CHUNK = 1024 * 1024


class HFMathPullerError(RuntimeError):
    """Base class for puller refusals and failures."""


class LicenseNotAllowed(HFMathPullerError):
    """The repository license is not on the allow-list and was not accepted."""


class SizeLimitExceeded(HFMathPullerError):
    """The selected components exceed the caller's byte cap."""


class PullFailed(HFMathPullerError):
    """No selected component could be retrieved."""


class MMIAppendFailed(HFMathPullerError):
    """The manifest was written but the execution trace was not."""

    def __init__(self, message: str, manifest_path: Path) -> None:
        super().__init__(message)
        self.manifest_path = manifest_path


@dataclass
class ModelCandidate:
    repo_id: str
    downloads: int
    likes: int
    tags: list[str] = field(default_factory=list)
    pipeline_tag: Optional[str] = None
    library_name: Optional[str] = None
    impact_score: float = 0.0
    converge_score: float = 0.0
    total_score: float = 0.0
    components_available: list[str] = field(default_factory=list)
    license: Optional[str] = None
    gated: Any = None
    private: bool = False
    sha: Optional[str] = None
    notes: str = ""
    score_kind: str = SCORE_KIND

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _display_path(path: Path) -> str:
    """Prefer a repo-relative path so manifests do not embed host layout."""
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _license_slug(value: Any) -> str:
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value or "").strip().lower()


class BarrotHFMathPuller:
    """Discover math-oriented models and pull their lightweight components."""

    def __init__(
        self,
        token: Optional[str] = None,
        cache_dir: Optional[Path] = None,
        *,
        api: Any = None,
        download_fn: Any = None,
        repo_file_lister: Any = None,
    ) -> None:
        self._token = token or os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
        self.api = api or HfApi(token=self._token)
        self.cache_dir = Path(cache_dir) if cache_dir else CACHE_DIR
        self._download = download_fn or hf_hub_download
        self._list_repo_files = repo_file_lister or list_repo_files
        self.last_discovery: dict[str, Any] = {
            "queries_attempted": [],
            "queries_failed": [],
            "generated_at": None,
        }

    # ------------------------------------------------------------------
    # Scoring and discovery
    # ------------------------------------------------------------------
    @staticmethod
    def _compute_scores(model: Any) -> tuple[float, float]:
        """Return (impact, heuristic convergeability) scores.

        Impact is log-scaled popularity. Convergeability is a documented tag
        heuristic only; it is not an evaluation of mathematical performance.
        """
        downloads = int(getattr(model, "downloads", 0) or 0)
        likes = int(getattr(model, "likes", 0) or 0)
        tags = set(getattr(model, "tags", []) or [])

        impact = (downloads ** 0.5) * 0.01 + likes * 2.0

        converge = 0.0
        if tags & {"math", "mathematics", "reasoning", "theorem-proving", "competition-math"}:
            converge += 40.0
        if "text-generation" in tags or getattr(model, "pipeline_tag", None) == "text-generation":
            converge += 15.0
        if tags & {"license:apache-2.0", "license:mit", "license:bsd-3-clause"}:
            converge += 15.0
        if "safetensors" in tags:
            converge += 10.0
        if tags & {"peft", "lora", "adapter"}:
            converge += 10.0
        return impact, converge

    def discover(
        self,
        max_results: int = 40,
        min_likes: int = 20,
        search_extra: Optional[str] = None,
        *,
        per_query_limit: int = 25,
        probe_components: bool = True,
        probe_limit: int = 15,
    ) -> list[ModelCandidate]:
        """Discover and rank candidates; component probing is bounded."""
        queries = list(MATH_QUERIES)
        if search_extra:
            queries.insert(0, search_extra)

        seen: set[str] = set()
        raw: list[Any] = []
        attempted: list[str] = []
        failures: list[dict[str, str]] = []

        for query in queries:
            attempted.append(query)
            try:
                models = self.api.list_models(
                    search=query,
                    sort="likes",
                    direction=-1,
                    limit=per_query_limit,
                    full=True,
                    cardData=True,
                )
                for model in models:
                    repo_id = str(getattr(model, "id", "") or getattr(model, "modelId", ""))
                    if not repo_id or repo_id in seen:
                        continue
                    if int(getattr(model, "likes", 0) or 0) < min_likes:
                        continue
                    seen.add(repo_id)
                    raw.append(model)
            except Exception as exc:  # noqa: BLE001 - recorded, never hidden
                failures.append({"query": query, "error": f"{type(exc).__name__}: {exc}"[:300]})

        scored: list[tuple[float, Any, float, float]] = []
        for model in raw:
            impact, converge = self._compute_scores(model)
            scored.append((impact * 0.4 + converge * 0.6, model, impact, converge))
        scored.sort(key=lambda item: item[0], reverse=True)

        candidates: list[ModelCandidate] = []
        for rank, (total, model, impact, converge) in enumerate(scored[:max_results]):
            repo_id = str(getattr(model, "id", "") or getattr(model, "modelId", ""))
            components: list[str] = []
            if probe_components and rank < probe_limit:
                try:
                    components = self._list_useful_components(repo_id)
                except Exception as exc:  # noqa: BLE001 - keep the candidate, record the gap
                    components = []
                    failures.append(
                        {
                            "query": f"components:{repo_id}",
                            "error": f"{type(exc).__name__}: {exc}"[:300],
                        }
                    )
            card = getattr(model, "cardData", None) or {}
            candidates.append(
                ModelCandidate(
                    repo_id=repo_id,
                    downloads=int(getattr(model, "downloads", 0) or 0),
                    likes=int(getattr(model, "likes", 0) or 0),
                    tags=list(getattr(model, "tags", []) or []),
                    pipeline_tag=getattr(model, "pipeline_tag", None),
                    library_name=getattr(model, "library_name", None),
                    impact_score=round(impact, 2),
                    converge_score=round(converge, 2),
                    total_score=round(total, 2),
                    components_available=components,
                    license=card.get("license") if isinstance(card, Mapping) else None,
                    gated=getattr(model, "gated", None),
                    private=bool(getattr(model, "private", False)),
                    sha=getattr(model, "sha", None),
                    notes=(
                        "High math-reasoning tag relevance (heuristic, not measured)"
                        if converge >= 40
                        else ""
                    ),
                )
            )

        self.last_discovery = {
            "generated_at": _utc_now(),
            "queries_attempted": attempted,
            "queries_failed": failures,
            "candidate_count": len(candidates),
        }
        return candidates

    def _list_useful_components(self, repo_id: str) -> list[str]:
        """Return lightweight component filenames present in a repository."""
        files = self._list_repo_files(
            repo_id=repo_id,
            repo_type="model",
            token=self._token,
        )
        selected = [name for name in files if self._is_component(name)]
        return sorted(set(selected), key=self._component_sort_key)

    @staticmethod
    def _is_component(name: str) -> bool:
        base = name.rsplit("/", 1)[-1]
        lower = name.lower()
        if base in _COMPONENT_ORDER:
            return True
        if base.endswith(".md"):
            return True
        if "adapter" in lower or "lora" in lower:
            return True
        return False

    @staticmethod
    def _component_sort_key(name: str) -> tuple[int, str]:
        base = name.rsplit("/", 1)[-1]
        return (_COMPONENT_ORDER.get(base, 100), name)

    # ------------------------------------------------------------------
    # Planning and pulling
    # ------------------------------------------------------------------
    @staticmethod
    def _validate_repo_id(repo_id: str) -> None:
        if not _REPO_ID_RE.fullmatch(str(repo_id)):
            raise HFMathPullerError(
                f"invalid repository id {repo_id!r}; expected 'owner/name'"
            )

    @staticmethod
    def _license_allowed(license_value: Any, allow_license: Iterable[str]) -> bool:
        slug = _license_slug(license_value)
        if slug and slug in PERMISSIVE_LICENSES:
            return True
        accepted = {str(item).strip().lower() for item in allow_license}
        return "*" in accepted or slug in accepted

    def plan_components(
        self,
        repo_id: str,
        components: Optional[Sequence[str]] = None,
        include_adapters: bool = True,
        *,
        max_total_bytes: int = 64 * 1024 * 1024,
        allow_license: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Resolve the exact files, license, revision, and size before download."""
        self._validate_repo_id(repo_id)
        info = self.api.model_info(repo_id, files_metadata=True)
        license_value = (getattr(info, "cardData", None) or {}).get("license")
        if not self._license_allowed(license_value, allow_license):
            raise LicenseNotAllowed(
                f"{repo_id} is licensed {license_value!r}; pass allow_license=[...] "
                "after reviewing the terms. Permissive default: "
                f"{', '.join(sorted(PERMISSIVE_LICENSES))}"
            )

        available: dict[str, int] = {}
        blobs: dict[str, Any] = {}
        for sibling in getattr(info, "siblings", None) or []:
            name = str(getattr(sibling, "rfilename", ""))
            if not name:
                continue
            available[name] = int(getattr(sibling, "size", 0) or 0)
            blobs[name] = getattr(sibling, "blob_id", None)

        if components is None:
            selected = [
                name
                for name in available
                if self._is_component(name) and (include_adapters or not self._is_adapter(name))
            ]
            selected.sort(key=self._component_sort_key)
        else:
            selected = list(dict.fromkeys(str(name) for name in components))
            missing = [name for name in selected if name not in available]
            if missing:
                raise HFMathPullerError(
                    f"{repo_id} does not contain requested component(s): {', '.join(missing)}"
                )

        if not selected:
            raise HFMathPullerError(f"{repo_id} has no selected lightweight components")

        files = [
            {
                "path": name,
                "size_bytes": available[name],
                "blob_id": blobs.get(name),
            }
            for name in selected
        ]
        total = sum(item["size_bytes"] for item in files)
        if total > max_total_bytes:
            largest = sorted(files, key=lambda item: item["size_bytes"], reverse=True)[:5]
            largest_desc = ", ".join(
                f"{item['path']} ({item['size_bytes']} B)" for item in largest
            )
            raise SizeLimitExceeded(
                f"{repo_id} selection is {total} bytes, above the {max_total_bytes}-byte cap. "
                f"Largest: {largest_desc}"
            )

        return {
            "repo_id": repo_id,
            "revision": getattr(info, "sha", None),
            "license": license_value,
            "gated": getattr(info, "gated", None),
            "private": bool(getattr(info, "private", False)),
            "score_kind": "not_a_capability_measure",
            "files": files,
            "total_bytes": total,
        }

    @staticmethod
    def _is_adapter(name: str) -> bool:
        lower = name.lower()
        return "adapter" in lower or "lora" in lower

    def pull_components(
        self,
        repo_id: str,
        target_dir: Optional[Path] = None,
        components: Optional[Sequence[str]] = None,
        include_adapters: bool = True,
        *,
        max_total_bytes: int = 64 * 1024 * 1024,
        allow_license: Iterable[str] = (),
        mmi_ledger: Optional[Path] = None,
        record_mmi: bool = True,
    ) -> Path:
        """Pull the planned components, write a manifest, and record MMI.

        Returns the local directory on success. Raises before writing anything
        if the license or size gate refuses. If the MMI append fails, the
        manifest is preserved and :class:`MMIAppendFailed` is raised.
        """
        plan = self.plan_components(
            repo_id,
            components=components,
            include_adapters=include_adapters,
            max_total_bytes=max_total_bytes,
            allow_license=allow_license,
        )
        target = Path(target_dir) if target_dir else self.cache_dir / repo_id.replace("/", "__")
        target.mkdir(parents=True, exist_ok=True)

        records: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        for item in plan["files"]:
            name = item["path"]
            record = {
                **item,
                "local_path": None,
                "local_sha256": None,
                "status": "pending",
                "error": None,
            }
            try:
                path = Path(
                    self._download(
                        repo_id=repo_id,
                        filename=name,
                        revision=plan["revision"],
                        local_dir=str(target),
                        token=self._token,
                    )
                )
                record["local_path"] = _display_path(path)
                record["local_sha256"] = _sha256_file(path)
                record["status"] = "present"
            except HfHubHTTPError as exc:
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
                if status_code == 404:
                    record["status"] = "missing"
                    record["error"] = "HTTP 404"
                else:
                    record["status"] = "error"
                    record["error"] = f"{type(exc).__name__}: {exc}"[:300]
                    errors.append({"path": name, "error": record["error"]})
            except Exception as exc:  # noqa: BLE001 - recorded in the manifest
                record["status"] = "error"
                record["error"] = f"{type(exc).__name__}: {exc}"[:300]
                errors.append({"path": name, "error": record["error"]})
            records.append(record)

        present = [record for record in records if record["status"] == "present"]
        if not present:
            raise PullFailed(
                f"no component could be pulled for {repo_id}; see errors: {errors[:3]}"
            )

        manifest = {
            "manifest_version": MANIFEST_VERSION,
            "repo_id": repo_id,
            "resolved_revision": plan["revision"],
            "license": plan["license"],
            "license_url": (
                f"https://huggingface.co/{repo_id}/blob/{plan['revision']}/README.md"
                if plan["revision"]
                else f"https://huggingface.co/{repo_id}"
            ),
            "gated": plan["gated"],
            "private": plan["private"],
            "retrieved_at": _utc_now(),
            "retrieved_by": "BarrotHFMathPuller",
            "library_version": huggingface_hub.__version__,
            "api_endpoint": "https://huggingface.co",
            "score_kind": "not_a_capability_measure",
            "notes": [
                "Only lightweight components are selected; weight shards require explicit components=.",
                "License obligations apply to use and redistribution; this manifest records, but does not grant, rights.",
            ],
            "local_dir": _display_path(target),
            "total_bytes": sum(record["size_bytes"] for record in records),
            "files": records,
            "errors": errors,
        }
        manifest_path = target / "barrot_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
        manifest_sha = _sha256_file(manifest_path)
        (target / "barrot_manifest.sha256").write_text(
            f"{manifest_sha}  barrot_manifest.json\n", encoding="utf-8"
        )

        if record_mmi:
            if MMILedger is None:
                raise MMIAppendFailed(
                    "MMILedger is unavailable; manifest written without an execution trace",
                    manifest_path,
                )
            ledger_path = Path(mmi_ledger) if mmi_ledger else DEFAULT_MMI_LEDGER
            payload = {
                "repo_id": repo_id,
                "resolved_revision": plan["revision"],
                "license": plan["license"],
                "manifest": _display_path(manifest_path),
                "manifest_sha256": manifest_sha,
                "file_count": len(records),
                "present_count": len(present),
                "total_bytes": manifest["total_bytes"],
                "files": [
                    {
                        "path": record["path"],
                        "size_bytes": record["size_bytes"],
                        "sha256": record["local_sha256"],
                    }
                    for record in present
                ],
            }
            try:
                ledger = MMILedger(ledger_path)
                ledger.append(
                    MMI_EVENT,
                    payload,
                    source_id=repo_id,
                    result_hash=manifest_sha,
                )
            except Exception as exc:  # noqa: BLE001 - fail closed, keep the files
                raise MMIAppendFailed(
                    f"MMI append failed: {type(exc).__name__}: {exc}",
                    manifest_path,
                ) from exc

        return target

    # ------------------------------------------------------------------
    # Catalog
    # ------------------------------------------------------------------
    def save_catalog(
        self,
        candidates: Sequence[ModelCandidate],
        path: Optional[Path] = None,
    ) -> Path:
        catalog_path = Path(path) if path else self.cache_dir / "math_discovery_catalog.json"
        catalog_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "catalog_version": CATALOG_VERSION,
            "generated_at": _utc_now(),
            "score_kind": SCORE_KIND,
            "score_warning": "Keyword heuristic; not a measured capability or convergence result.",
            "license_note": (
                "A null candidate license means the list endpoint did not return it; "
                "resolve with plan_components before pulling."
            ),
            "token_present": bool(self._token),
            "library_version": huggingface_hub.__version__,
            "discovery": self.last_discovery,
            "candidates": [candidate.to_dict() for candidate in candidates],
        }
        catalog_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        return catalog_path


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--discover", action="store_true", help="Discover and rank candidates")
    parser.add_argument("--inspect", metavar="REPO_ID", help="Show the planned pull without downloading")
    parser.add_argument("--pull", metavar="REPO_ID", help="Pull lightweight components")
    parser.add_argument("--max", type=int, default=25, help="Maximum candidates to return")
    parser.add_argument("--min-likes", type=int, default=30)
    parser.add_argument("--query", type=str, help="Extra search term")
    parser.add_argument("--components", nargs="*", help="Explicit component filenames")
    parser.add_argument("--max-bytes", type=int, default=64 * 1024 * 1024)
    parser.add_argument(
        "--allow-license",
        action="append",
        default=[],
        help="Accept an additional license slug after review (repeatable)",
    )
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--mmi-ledger", type=Path, default=DEFAULT_MMI_LEDGER)
    parser.add_argument("--no-mmi", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    puller = BarrotHFMathPuller(cache_dir=args.cache_dir)

    if not (args.discover or args.inspect or args.pull):
        _build_parser().print_help()
        return 0

    if args.discover:
        candidates = puller.discover(
            max_results=args.max,
            min_likes=args.min_likes,
            search_extra=args.query,
        )
        catalog_path = puller.save_catalog(candidates)
        print(f"catalog: {catalog_path}")
        print(f"token: {'present' if puller._token else 'absent'}")
        for index, candidate in enumerate(candidates[:15], 1):
            print(
                f"{index:2d}. {candidate.repo_id}  score={candidate.total_score:.1f} "
                f"likes={candidate.likes} downloads={candidate.downloads} "
                f"license={candidate.license}"
            )
            if candidate.components_available:
                shown = ", ".join(candidate.components_available[:6])
                more = "..." if len(candidate.components_available) > 6 else ""
                print(f"    components: {shown}{more}")
        failed = puller.last_discovery["queries_failed"]
        if failed:
            print(f"warnings: {len(failed)} query/component probe(s) failed")
            for item in failed[:5]:
                print(f"  - {item['query']}: {item['error']}")

    if args.inspect:
        try:
            plan = puller.plan_components(
                args.inspect,
                components=args.components,
                max_total_bytes=args.max_bytes,
                allow_license=args.allow_license,
            )
        except HFMathPullerError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(plan, indent=2, sort_keys=True))

    if args.pull:
        try:
            target = puller.pull_components(
                args.pull,
                components=args.components,
                max_total_bytes=args.max_bytes,
                allow_license=args.allow_license,
                mmi_ledger=args.mmi_ledger,
                record_mmi=not args.no_mmi,
            )
        except MMIAppendFailed as exc:
            print(f"refused: {exc}", file=sys.stderr)
            print(f"manifest: {exc.manifest_path}", file=sys.stderr)
            return 3
        except HFMathPullerError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        print(f"pulled: {target}")
        print(f"manifest: {target / 'barrot_manifest.json'}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
