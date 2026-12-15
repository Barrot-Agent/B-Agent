"""Bridge pulled Hugging Face components into Barrot's research engine.

The canonical puller is :mod:`barrot_agent.research.hf_math_puller`. This
module is the offline half of the workflow: it reads the verified snapshot that
the puller wrote, extracts only what the bytes actually say, and hands the
research engine inputs that keep observation, publisher claims, and measured
capability strictly separate.

The pipeline is domain-neutral. Mathematics is the default profile; another
domain supplies a :class:`BundleProfile` and its own prose-claim parser, and
reuses the same integrity, bundle, ranking, and MMI machinery. A second profile
must not fork the pipeline or add a second ingestion framework.

What the bridge produces
------------------------
* A registry of local snapshots with pinned revisions, verified SHA-256 hashes,
  observed architecture/tokenizer facts, and model-card claims.
* A ``scientific_discovery`` research bundle accepted by
  ``StaticResearchProblemAdapter``: one source per snapshot, one hypothesis
  claim per model-card benchmark entry, unresolved evidence that records the
  publisher's own statement, and replication tracks that describe the
  measurement that would be required.
* A ranked candidate list for track planning. Every entry carries
  ``capability_evidence="UNMEASURED"``; ranking uses license, context window,
  adapter availability, and claim count only. It is not a capability score.

Hard boundaries
---------------
* No network access and no ``huggingface_hub`` import: the bridge works offline
  and on Termux deployments where the integrations extra is absent.
* Tampered manifests, missing sidecars, size changes, or changed file hashes
  fail closed before any bundle is written.
* A model card is a publisher claim, never independent corroboration. Claims
  stay ``HYPOTHESIS`` and evidence stays ``UNASSESSED``. The bridge never
  promotes a claim to verified evidence and never executes a benchmark.
* The generated bundle contains no formal-verification target. If it is run
  through ``ScientificDiscoveryController`` the acceptance gate stays
  unresolved by construction, which is the honest outcome for unmeasured
  capability.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from barrot_agent.ingestion.mmi_ledger import MMILedger

MANIFEST_FILENAME = "barrot_manifest.json"
MANIFEST_HASH_FILENAME = "barrot_manifest.sha256"
MANIFEST_VERSION = "barrot-hf-component-manifest/1"
REGISTRY_VERSION = "barrot-hf-math-registry/1"
BUNDLE_VERSION = "barrot-hf-math-research-bundle/1"
CLAIM_KIND = "model_capability_claim"
DOMAIN = "mathematics.model_capability"
MMI_EVENT = "hf_math_research_handoff"

DEFAULT_COMPONENT_ROOT = Path(__file__).resolve().parents[2] / ".barrot" / "hf_math_components"
DEFAULT_MMI_LEDGER = (
    Path(__file__).resolve().parents[2] / ".barrot" / "mmi" / "execution_ledger.jsonl"
)

# Mirrors the puller's reviewed default. Kept local so importing this module
# never imports the optional ``huggingface_hub`` dependency.
DEFAULT_LICENSE_ALLOWLIST = (
    "apache-2.0",
    "mit",
    "bsd-2-clause",
    "bsd-3-clause",
    "isc",
    "cc0-1.0",
    "cc-by-4.0",
)

_REPO_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_SEPARATOR_CELL_RE = re.compile(r"^:?-{2,}:?$")
_CHUNK = 1024 * 1024
_MAX_CLAIMS_PER_MODEL = 40
_MAX_TOTAL_CLAIMS = 200
_MAX_UNPARSED = 10

_BENCHMARK_RE = re.compile(
    r"\b(AIME(?:\s?\d{2,4})?|MATH(?:-\d+)?|GSM8K|HMMT(?:-\d{2}(?:-\d{2})?)?|"
    r"IMO(?:-ProofBench)?|Putnam(?:\s?\d{4})?|CMO(?:\s?\d{4})?|AMC|"
    r"OlympiadBench|Minerva|ProofNet|miniF2F|HLE(?:-Math)?)\b",
    re.IGNORECASE,
)
_PROSE_VERB_RE = re.compile(
    r"\b(achiev(?:e|es|ed)|reach(?:es|ed)?|scores?|scored|obtains?|obtained|"
    r"attains?|attained|gets?)\b",
    re.IGNORECASE,
)

LIMITATIONS = [
    "Model-card benchmark entries are publisher self-reports; they are not independently reproduced measurements.",
    "Observed config and tokenizer values describe the pinned snapshot bytes only, not model quality or behaviour.",
    "Capability ranking uses license, context window, adapter presence, and claim count; it does not measure mathematical ability.",
    "No weights are executed and no benchmark is run by this bridge; every candidate remains UNMEASURED.",
    "Prose extraction accepts only sentences that name the pulled model exactly and report one score; ambiguous sentences are preserved as unparsed records.",
    "The generated research bundle has no formal-verification target, so the engine's acceptance gate cannot pass on metadata alone.",
]


class ComponentIntegrityError(RuntimeError):
    """A snapshot is missing, tampered with, or structurally invalid."""


class HandoffError(RuntimeError):
    """The handoff cannot be built from the available snapshots."""


class HandoffMMIError(HandoffError):
    """Artifacts were written but the execution trace was not."""

    def __init__(self, message: str, artifacts: Mapping[str, Path]) -> None:
        super().__init__(message)
        self.artifacts = dict(artifacts)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _slug(value: str, *, fallback: str = "unknown") -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return slug or fallback


def _display_path(path: Path) -> str:
    repo_root = Path(__file__).resolve().parents[2]
    try:
        return str(path.resolve().relative_to(repo_root))
    except ValueError:
        return str(path)


def _number(value: Any) -> Any:
    """Return a JSON-safe scalar for values seen in model configs."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_number(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _number(item) for key, item in value.items()}
    return str(value)


def _file_stamp(value: str) -> str:
    """Return a filesystem-safe stamp so runs never overwrite traced artifacts."""
    if value == "deterministic":
        return value
    return re.sub(r"[^0-9TZ]", "", value)[:15] or "run"


@dataclass
class ComponentSnapshot:
    """One verified local view of a pinned Hugging Face repository."""

    repo_id: str
    revision: str
    license: str
    manifest_sha256: str
    local_dir: str
    retrieved_at: str
    files: list[dict[str, Any]] = field(default_factory=list)
    config_facts: dict[str, Any] = field(default_factory=dict)
    tokenizer_facts: dict[str, Any] = field(default_factory=dict)
    card_facts: dict[str, Any] = field(default_factory=dict)
    card_claims: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def source_id(self) -> str:
        owner, _, name = self.repo_id.partition("/")
        return f"hf_{_slug(owner)}_{_slug(name)}_{self.revision[:8]}"

    @property
    def capability_evidence(self) -> str:
        return "UNMEASURED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_id": self.repo_id,
            "revision": self.revision,
            "license": self.license,
            "manifest_sha256": self.manifest_sha256,
            "local_dir": self.local_dir,
            "retrieved_at": self.retrieved_at,
            "source_id": self.source_id,
            "capability_evidence": self.capability_evidence,
            "files": self.files,
            "config_facts": self.config_facts,
            "tokenizer_facts": self.tokenizer_facts,
            "card_facts": self.card_facts,
            "card_claims": self.card_claims,
            "warnings": self.warnings,
        }


def _read_json(path: Path, *, what: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ComponentIntegrityError(f"cannot read {what} at {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ComponentIntegrityError(f"{what} at {path} must be a JSON object")
    return payload


def _load_manifest(component_dir: Path) -> tuple[dict[str, Any], str]:
    manifest_path = component_dir / MANIFEST_FILENAME
    sidecar_path = component_dir / MANIFEST_HASH_FILENAME
    if not manifest_path.is_file():
        raise ComponentIntegrityError(f"{component_dir} has no {MANIFEST_FILENAME}")
    if not sidecar_path.is_file():
        raise ComponentIntegrityError(f"{component_dir} has no {MANIFEST_HASH_FILENAME}")
    manifest_bytes = manifest_path.read_bytes()
    manifest_sha = _sha256_bytes(manifest_bytes)
    sidecar = sidecar_path.read_text(encoding="utf-8").strip().split()
    if not sidecar or sidecar[0] != manifest_sha:
        raise ComponentIntegrityError(
            f"{manifest_path} does not match {MANIFEST_HASH_FILENAME}; "
            "the manifest changed after the pull"
        )
    manifest = _read_json(manifest_path, what="manifest")
    if manifest.get("manifest_version") != MANIFEST_VERSION:
        raise ComponentIntegrityError(
            f"unsupported manifest version {manifest.get('manifest_version')!r}"
        )
    return manifest, manifest_sha


def _verify_files(
    component_dir: Path, manifest: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    files: list[dict[str, Any]] = []
    warnings: list[str] = []
    records = manifest.get("files")
    if not isinstance(records, list) or not records:
        raise ComponentIntegrityError("manifest records no files")
    for record in records:
        if not isinstance(record, Mapping) or not record.get("path"):
            raise ComponentIntegrityError("manifest file record is malformed")
        name = str(record["path"])
        status = str(record.get("status") or "")
        if status != "present":
            warnings.append(f"{name}: pull status was {status or 'unknown'}")
            files.append({"path": name, "status": status, "verified": False})
            continue
        local_path = Path(str(record.get("local_path") or component_dir / name))
        if not local_path.is_absolute():
            local_path = Path(__file__).resolve().parents[2] / local_path
        try:
            local_path.resolve().relative_to(component_dir.resolve())
        except ValueError as exc:
            raise ComponentIntegrityError(
                f"{name}: recorded path escapes the snapshot directory"
            ) from exc
        if not local_path.is_file():
            raise ComponentIntegrityError(f"{name}: recorded file is missing")
        actual_size = local_path.stat().st_size
        expected_size = int(record.get("size_bytes") or 0)
        if expected_size and actual_size != expected_size:
            raise ComponentIntegrityError(
                f"{name}: size {actual_size} != manifest size {expected_size}"
            )
        actual_sha = _sha256_file(local_path)
        if actual_sha != record.get("local_sha256"):
            raise ComponentIntegrityError(
                f"{name}: SHA-256 mismatch; the file changed after the pull"
            )
        files.append(
            {
                "path": name,
                "status": status,
                "size_bytes": actual_size,
                "sha256": actual_sha,
                "verified": True,
            }
        )
    return files, warnings


def _parse_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """Parse the small YAML subset used in model-card front matter."""
    if not text.startswith("---"):
        return {}, ""
    lines = text.splitlines()
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return {}, ""
    block = lines[1:end]
    raw = "\n".join(lines[: end + 1])
    facts: dict[str, Any] = {}
    current_key: str | None = None
    for line in block:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        stripped = line.strip()
        if stripped.startswith("- ") and current_key:
            if isinstance(facts.get(current_key), list):
                item = stripped[2:].strip()
                if item:
                    facts[current_key].append(item.strip("'\""))
                continue
        if line.startswith((" ", "\t")) and current_key:
            item = stripped
            if item.startswith("- "):
                item = item[2:].strip()
            if isinstance(facts.get(current_key), list) and item:
                facts[current_key].append(item.strip("'\""))
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        current_key = key
        if not value:
            facts[key] = []
        elif value.startswith("[") and value.endswith("]"):
            facts[key] = [
                item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()
            ]
        else:
            facts[key] = value.strip("'\"")
    return facts, raw


def _plain_cell(cell: str) -> str:
    return _MD_LINK_RE.sub(r"\1", cell).strip()


def _split_table_row(line: str) -> list[str]:
    return [part.strip() for part in line.strip().strip("|").split("|")]


def _is_separator(line: str) -> bool:
    cells = _split_table_row(line)
    return bool(cells) and all(
        _SEPARATOR_CELL_RE.fullmatch(cell.replace(" ", "")) for cell in cells if cell
    )


def _model_aliases(repo_id: str) -> list[str]:
    name = repo_id.split("/")[-1]
    aliases = {name, name.replace("-", " "), name.replace("_", "-")}
    return sorted({_slug(alias) for alias in aliases if alias})


# Suffixes that describe an evaluation variant of the same checkpoint. A table
# row for a *different* checkpoint (e.g. "-Instruct", "-MIX", "-Kaggle") is not
# accepted as a claim about the pulled model.
_EVAL_VARIANT_TOKENS = frozenset(
    {"cot", "tir", "greedy", "self", "gen", "select", "maj", "pass", "sample", "avg"}
)


def _match_model_row(cells: Sequence[str], aliases: Sequence[str]) -> bool:
    if not cells:
        return False
    label = _slug(_plain_cell(cells[0]))
    if not label:
        return False
    for alias in aliases:
        if label == alias:
            return True
        if label.startswith(alias + "_"):
            suffix = [token for token in label[len(alias) + 1 :].split("_") if token]
            if suffix and all(token in _EVAL_VARIANT_TOKENS for token in suffix):
                return True
    return False


def _parse_table_claims(
    text: str, repo_id: str, *, limit: int = _MAX_CLAIMS_PER_MODEL
) -> list[dict[str, Any]]:
    """Extract benchmark-table rows that name the pulled model."""
    aliases = _model_aliases(repo_id)
    lines = text.splitlines()
    claims: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    index = 0
    while index + 1 < len(lines):
        if not lines[index].lstrip().startswith("|") or not _is_separator(lines[index + 1]):
            index += 1
            continue
        header = [_plain_cell(cell) for cell in _split_table_row(lines[index])]
        row_index = index + 2
        while row_index < len(lines) and lines[row_index].lstrip().startswith("|"):
            raw_row = lines[row_index]
            cells = _split_table_row(raw_row)
            if _match_model_row(cells, aliases) and len(cells) > 1:
                label = _plain_cell(cells[0])
                for column, cell in enumerate(cells[1:], start=1):
                    if column >= len(header) or not header[column]:
                        continue
                    values = _NUMBER_RE.findall(cell)
                    if not values:
                        continue
                    benchmark = header[column].strip()
                    if benchmark.lower() in {"model", ""}:
                        continue
                    annotation = None
                    annotation_match = re.search(r"\(([-0-9.]+)\)", cell)
                    if annotation_match:
                        annotation = annotation_match.group(1)
                    key = (benchmark, values[0], label)
                    if key in seen:
                        continue
                    seen.add(key)
                    claims.append(
                        {
                            "benchmark": benchmark,
                            "value": values[0],
                            "annotation": annotation,
                            "variant": label,
                            "quote": raw_row.strip(),
                            "header_quote": lines[index].strip(),
                            "line": row_index + 1,
                            "method": "markdown_table",
                        }
                    )
                    if len(claims) >= limit:
                        return claims
            row_index += 1
        index = row_index
    return claims


def _normalize_label(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", " ", text.lower()).strip()


def _parse_prose_claims(
    text: str, repo_id: str, *, limit: int = _MAX_CLAIMS_PER_MODEL
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract unambiguous prose claims and record ambiguous ones verbatim.

    A prose sentence is accepted only when it names the pulled model exactly
    before the reporting verb, reports exactly one numeric score, and names a
    recognised benchmark. Sentences with multiple numbers or series labels
    (for example ``1.5B/7B/72B-Instruct achieve 79.7, 85.3, and 87.8``) are
    returned as unparsed records instead of being guessed at.
    """
    aliases = [_normalize_label(alias) for alias in _model_aliases(repo_id)]
    claims: list[dict[str, Any]] = []
    unparsed: list[dict[str, Any]] = []
    lines = text.splitlines()
    excluded: set[int] = set()
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                excluded.update(range(1, index + 2))
                break
    in_fence = False
    for index, line in enumerate(lines, 1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            excluded.add(index)
            continue
        if in_fence or line.lstrip().startswith("|"):
            excluded.add(index)
    for line_index, line in enumerate(lines, 1):
        if line_index in excluded:
            continue
        for match in re.finditer(r".+?(?:[.!?](?=\s|$)|$)", line):
            sentence = match.group(0).strip()
            if len(sentence) < 12:
                continue
            line_no = line_index
            verb_match = _PROSE_VERB_RE.search(sentence)
            if not verb_match:
                if (
                    _BENCHMARK_RE.search(sentence)
                    and _NUMBER_RE.search(sentence)
                    and len(unparsed) < _MAX_UNPARSED
                ):
                    unparsed.append(
                        {"quote": sentence, "line": line_no, "reason": "no reporting verb"}
                    )
                continue
            prefix = _normalize_label(sentence[: verb_match.start()])
            if not any(alias and re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", prefix) for alias in aliases):
                if _NUMBER_RE.search(sentence) and len(unparsed) < _MAX_UNPARSED:
                    unparsed.append(
                        {"quote": sentence, "line": line_no, "reason": "model label not exact or ambiguous"}
                    )
                continue
            # Search only after the verb so a model name such as "Math-7B"
            # cannot be mistaken for the MATH benchmark.
            tail_text = sentence[verb_match.end() :]
            benchmark_match = _BENCHMARK_RE.search(tail_text)
            if not benchmark_match:
                if (
                    _BENCHMARK_RE.search(sentence)
                    and _NUMBER_RE.search(tail_text)
                    and len(unparsed) < _MAX_UNPARSED
                ):
                    unparsed.append(
                        {
                            "quote": sentence,
                            "line": line_no,
                            "reason": "benchmark name does not follow the reporting verb",
                        }
                    )
                continue
            numbers = []
            for number in _NUMBER_RE.finditer(tail_text):
                if benchmark_match.start() <= number.start() < benchmark_match.end():
                    continue
                # Four-digit years attached to competition names are not scores.
                if re.fullmatch(r"(19|20)\d{2}", number.group(0)):
                    continue
                numbers.append(number.group(0))
            if len(numbers) != 1:
                if len(unparsed) < _MAX_UNPARSED:
                    unparsed.append(
                        {
                            "quote": sentence,
                            "line": line_no,
                            "reason": f"expected one score, found {len(numbers)}",
                        }
                    )
                continue
            claims.append(
                {
                    "benchmark": benchmark_match.group(1).strip(),
                    "value": numbers[0],
                    "annotation": None,
                    "variant": repo_id.split("/")[-1],
                    "quote": sentence,
                    "header_quote": None,
                    "line": line_no,
                    "method": "prose_pattern",
                }
            )
            if len(claims) >= limit:
                return claims, unparsed
    return claims, unparsed


def _load_optional_json(component_dir: Path, files: Sequence[Mapping[str, Any]], name: str) -> dict[str, Any] | None:
    by_name = {str(item["path"]): item for item in files if item.get("verified")}
    if name not in by_name:
        return None
    payload = _read_json(component_dir / name, what=name)
    return payload


def load_snapshot(
    component_dir: str | Path,
    *,
    prose_parser: Callable[[str, str], tuple[list[dict[str, Any]], list[str]]] | None = None,
) -> ComponentSnapshot:
    """Load one pulled snapshot, verifying every recorded hash before use.

    ``prose_parser`` replaces the default mathematics prose-claim extractor for
    another domain. Table extraction and integrity checking are shared.
    """
    parse_prose = prose_parser or _parse_prose_claims
    component_dir = Path(component_dir).resolve()
    if not component_dir.is_dir():
        raise ComponentIntegrityError(f"{component_dir} is not a directory")
    manifest, manifest_sha = _load_manifest(component_dir)
    repo_id = str(manifest.get("repo_id") or "")
    if not _REPO_ID_RE.fullmatch(repo_id):
        raise ComponentIntegrityError(f"manifest has an invalid repo_id: {repo_id!r}")
    revision = str(manifest.get("resolved_revision") or "")
    if not revision:
        raise ComponentIntegrityError(f"{repo_id}: manifest has no pinned revision")
    files, warnings = _verify_files(component_dir, manifest)

    config = _load_optional_json(component_dir, files, "config.json") or {}
    tokenizer_config = _load_optional_json(component_dir, files, "tokenizer_config.json") or {}
    weight_index = _load_optional_json(component_dir, files, "model.safetensors.index.json") or {}
    added_tokens = _load_optional_json(component_dir, files, "added_tokens.json") or {}

    config_keys = (
        "model_type",
        "architectures",
        "max_position_embeddings",
        "n_positions",
        "vocab_size",
        "hidden_size",
        "num_hidden_layers",
        "num_attention_heads",
        "torch_dtype",
        "tie_word_embeddings",
    )
    config_facts = {key: _number(config[key]) for key in config_keys if key in config}
    for key in ("max_position_embeddings", "n_positions"):
        if key in config and "context_window_tokens" not in config_facts:
            config_facts["context_window_tokens"] = _number(config[key])
    if "architectures" in config_facts:
        config_facts["architecture_family"] = _slug(
            " ".join(str(item) for item in config_facts["architectures"])
        )
    metadata = weight_index.get("metadata") if isinstance(weight_index, Mapping) else None
    if isinstance(metadata, Mapping) and metadata.get("total_size") is not None:
        config_facts["weight_bytes_total"] = int(metadata["total_size"])
    weight_map = weight_index.get("weight_map") if isinstance(weight_index, Mapping) else None
    if isinstance(weight_map, Mapping):
        config_facts["weight_shard_count"] = len({str(value) for value in weight_map.values()})

    tokenizer_facts: dict[str, Any] = {
        "tokenizer_class": tokenizer_config.get("tokenizer_class"),
        "chat_template_present": "chat_template" in tokenizer_config,
        "model_max_length": _number(tokenizer_config.get("model_max_length")),
        "added_token_count": len(added_tokens) if isinstance(added_tokens, Mapping) else 0,
        "pad_token": tokenizer_config.get("pad_token"),
        "eos_token": tokenizer_config.get("eos_token"),
    }
    tokenizer_facts = {key: value for key, value in tokenizer_facts.items() if value not in (None, "")}
    config_context = config_facts.get("context_window_tokens")
    tokenizer_context = tokenizer_facts.get("model_max_length")
    if (
        isinstance(config_context, (int, float))
        and isinstance(tokenizer_context, (int, float))
        and int(config_context) != int(tokenizer_context)
    ):
        warnings.append(
            f"{repo_id}: context disagreement config={int(config_context)} "
            f"tokenizer={int(tokenizer_context)}; ranking uses config"
        )

    card_facts: dict[str, Any] = {}
    card_claims: list[dict[str, Any]] = []
    by_name = {str(item["path"]): item for item in files if item.get("verified")}
    if "README.md" in by_name:
        readme_path = component_dir / "README.md"
        readme = readme_path.read_text(encoding="utf-8", errors="replace")
        front_matter, front_matter_raw = _parse_front_matter(readme)
        card_facts = {key: _number(value) for key, value in front_matter.items()}
        card_facts["readme_sha256"] = by_name["README.md"]["sha256"]
        card_facts["front_matter_sha256"] = _sha256_bytes(front_matter_raw.encode("utf-8"))
        declared = front_matter.get("license")
        if isinstance(declared, list):
            declared = declared[0] if declared else None
        if declared and str(declared).strip().lower() != str(manifest.get("license") or "").strip().lower():
            warnings.append(
                f"{repo_id}: license disagreement manifest={manifest.get('license')!r} "
                f"card={declared!r}; preserved, not reconciled"
            )
        card_claims = _parse_table_claims(readme, repo_id)
        prose_claims, unparsed = parse_prose(readme, repo_id)
        seen_claims = {
            (str(item["benchmark"]).lower(), str(item["value"]), str(item["variant"]))
            for item in card_claims
        }
        for item in prose_claims:
            key = (str(item["benchmark"]).lower(), str(item["value"]), str(item["variant"]))
            if key in seen_claims:
                continue
            seen_claims.add(key)
            card_claims.append(item)
        if unparsed:
            card_facts["unparsed_benchmark_sentences"] = unparsed
        if not card_claims:
            warnings.append(
                f"{repo_id}: no benchmark-table row or unambiguous prose claim naming this model was found"
            )
    else:
        warnings.append(f"{repo_id}: README.md is absent; no model-card claims were extracted")

    return ComponentSnapshot(
        repo_id=repo_id,
        revision=revision,
        license=str(manifest.get("license") or ""),
        manifest_sha256=manifest_sha,
        local_dir=_display_path(component_dir),
        retrieved_at=str(manifest.get("retrieved_at") or ""),
        files=files,
        config_facts=config_facts,
        tokenizer_facts=tokenizer_facts,
        card_facts=card_facts,
        card_claims=card_claims,
        warnings=warnings,
    )


def load_snapshots(
    component_root: str | Path | None = None,
    *,
    prose_parser: Callable[[str, str], tuple[list[dict[str, Any]], list[str]]] | None = None,
) -> list[ComponentSnapshot]:
    """Load every snapshot under ``component_root``; corrupt ones fail closed."""
    root = Path(component_root) if component_root else DEFAULT_COMPONENT_ROOT
    if not root.is_dir():
        raise HandoffError(f"component root does not exist: {root}")
    snapshots: list[ComponentSnapshot] = []
    for path in sorted(root.iterdir()):
        if not path.is_dir():
            continue
        if not (path / MANIFEST_FILENAME).is_file():
            continue
        snapshots.append(load_snapshot(path, prose_parser=prose_parser))
    if not snapshots:
        raise HandoffError(f"no pulled component snapshots found under {root}")
    return snapshots


def _claim_id(snapshot: ComponentSnapshot, index: int, claim: Mapping[str, Any]) -> str:
    digest = _sha256_bytes(
        f"{snapshot.source_id}|{claim.get('benchmark')}|{claim.get('variant')}|{claim.get('quote')}".encode()
    )[:10]
    benchmark = _slug(str(claim.get("benchmark") or "benchmark"))[:24]
    return f"{snapshot.source_id}_claim_{index:02d}_{benchmark}_{digest}"


@dataclass(frozen=True)
class BundleProfile:
    """Domain wording for a research bundle.

    A profile changes vocabulary only. It cannot relax evidence semantics: the
    bundle builder still emits ``HYPOTHESIS`` claims, ``UNASSESSED`` evidence,
    and no formal-verification target.
    """

    problem_id: str = "hf_math_model_capability"
    domain: str = DOMAIN
    claim_type: str = CLAIM_KIND
    track_role: str = "benchmark_replication"
    unit_noun: str = "benchmark"
    problem_title: str = "Measured capability of locally pulled Hugging Face math models"
    primary_question: str = (
        "Which publisher-reported mathematical benchmark results for locally pulled "
        "Hugging Face models survive independent replication?"
    )
    evidence_summary: str = (
        "Publisher-reported benchmark value; no independent reproduction evidence."
    )
    objections: tuple[str, ...] = (
        "Publisher-run evaluation is not independent verification.",
        "Benchmark and decoding choices may be favourable to the model.",
        "No seed, prompt, or scoring protocol has been reproduced by Barrot.",
    )
    question: str = "What would independently reproduce {variant} on {benchmark}?"
    statement_template: str = (
        "The publisher's model card reports {variant} on {benchmark} with value "
        "{value}{annotation}; Barrot has not reproduced the measurement."
    )
    statement_builder: Callable[[ComponentSnapshot, Mapping[str, Any]], str] | None = None
    registry_version: str = REGISTRY_VERSION
    report_title: str = "Hugging Face math component handoff"
    feasibility_label: str = "mathematical ability"
    limitations: tuple[str, ...] = tuple(LIMITATIONS)
    bundle_version: str = BUNDLE_VERSION

    def statement(self, snapshot: ComponentSnapshot, claim: Mapping[str, Any]) -> str:
        if self.statement_builder is not None:
            return self.statement_builder(snapshot, claim)
        return self.statement_template.format(
            variant=claim["variant"],
            benchmark=claim["benchmark"],
            value=claim["value"],
            annotation=(
                f" (annotation {claim['annotation']})" if claim.get("annotation") else ""
            ),
        )


def build_research_bundle(
    snapshots: Sequence[ComponentSnapshot],
    *,
    problem_id: str | None = None,
    created_at: str | None = None,
    profile: BundleProfile | None = None,
) -> dict[str, Any]:
    """Build a ``scientific_discovery`` bundle from verified snapshots.

    Claims remain hypotheses and evidence remains unassessed. The bundle is a
    plan for measurement, not a measurement.
    """
    if not snapshots:
        raise HandoffError("at least one snapshot is required")

    active = profile or BundleProfile()
    if problem_id:
        active = replace(active, problem_id=problem_id)

    sources: list[dict[str, Any]] = []
    claims: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    tracks: list[dict[str, Any]] = []
    reviews: list[dict[str, Any]] = []
    question_map: list[dict[str, Any]] = []
    claimed_by_model: dict[str, list[str]] = {}

    for snapshot in snapshots:
        facts = []
        facts.extend(f"{key}={value}" for key, value in sorted(snapshot.config_facts.items()))
        facts.extend(
            f"tokenizer.{key}={value}" for key, value in sorted(snapshot.tokenizer_facts.items())
        )
        facts.append(f"license_manifest={snapshot.license}")
        if snapshot.card_facts.get("license"):
            facts.append(f"license_card={snapshot.card_facts['license']}")
        if snapshot.card_facts.get("base_model"):
            facts.append(f"base_model={snapshot.card_facts['base_model']}")
        if snapshot.card_facts.get("datasets"):
            facts.append(f"datasets={snapshot.card_facts['datasets']}")

        sources.append(
            {
                "source_id": snapshot.source_id,
                "title": f"{snapshot.repo_id} component snapshot @ {snapshot.revision[:12]}",
                "author_or_organization": snapshot.repo_id.split("/")[0],
                "source_type": "hf_model_component_snapshot",
                "url": f"https://huggingface.co/{snapshot.repo_id}/tree/{snapshot.revision}",
                "publication_date": snapshot.retrieved_at[:10],
                "version": snapshot.revision,
                "source_commit": snapshot.revision,
                "sections": [str(item["path"]) for item in snapshot.files],
                "equations": [],
                "theorem_names": [],
                "definitions": facts,
                "citations": [f"manifest_sha256:{snapshot.manifest_sha256}"],
                "relationships": [
                    {
                        "type": "snapshot_of",
                        "target": f"https://huggingface.co/{snapshot.repo_id}",
                    }
                ],
            }
        )

        for index, card_claim in enumerate(snapshot.card_claims):
            if len(claims) >= _MAX_TOTAL_CLAIMS:
                break
            claim_id = _claim_id(snapshot, index, card_claim)
            benchmark = str(card_claim["benchmark"])
            variant = str(card_claim["variant"])
            statement = active.statement(snapshot, card_claim)
            quote_sha = _sha256_bytes(str(card_claim["quote"]).encode("utf-8"))
            claims.append(
                {
                    "claim_id": claim_id,
                    "statement": statement,
                    "domain": active.domain,
                    "claim_type": active.claim_type,
                    "source": snapshot.source_id,
                    "source_location": f"README.md:{card_claim['line']}",
                    "source_commit": snapshot.revision,
                    "assumptions": [
                        "Publisher self-report in the model card.",
                        "Benchmark protocol, sampling policy, and evaluation code are not verified by Barrot.",
                    ],
                    "dependencies": [],
                    "supporting_evidence": [],
                    "contradicting_evidence": [],
                    "derivation_status": "HYPOTHESIS",
                    "formalization_status": "UNASSESSED",
                    "independent_verification_status": "UNASSESSED",
                    "adversarial_status": "UNRESOLVED",
                    "acceptance_status": "UNASSESSED",
                    "confidence": 0.0,
                    "provenance": [
                        snapshot.source_id,
                        f"manifest_sha256:{snapshot.manifest_sha256}",
                        f"quote_sha256:{quote_sha}",
                    ],
                }
            )
            claimed_by_model.setdefault(snapshot.source_id, []).append(claim_id)
            evidence.append(
                {
                    "evidence_id": f"ev_{claim_id}",
                    "claim_id": claim_id,
                    "kind": "unresolved_question",
                    "summary": active.evidence_summary,
                    "source_id": snapshot.source_id,
                    "source_location": f"README.md:{card_claim['line']}",
                    "status": "UNASSESSED",
                    "independence": "same_model_confirmation",
                    "provenance": [snapshot.source_id, f"quote_sha256:{quote_sha}"],
                    "details": {
                        "benchmark": benchmark,
                        "variant": variant,
                        "reported_value": card_claim["value"],
                        "reported_annotation": card_claim.get("annotation"),
                        "quote": card_claim["quote"],
                        "header_quote": card_claim["header_quote"],
                        "extraction_method": card_claim.get("method"),
                        "manifest_sha256": snapshot.manifest_sha256,
                    },
                }
            )
            reviews.append(
                {
                    "review_id": f"review_{claim_id}",
                    "claim_id": claim_id,
                    "objections": list(active.objections),
                    "evidence": [snapshot.source_id],
                    "responses": [],
                    "status": "UNRESOLVED",
                    "reviewer_role": "adversarial_ml_evaluator",
                    "provenance": [snapshot.source_id],
                }
            )
            question_map.append(
                {
                    "question_id": f"q_{claim_id}",
                    "prompt": active.question.format(variant=variant, benchmark=benchmark),
                    "claim_ids": [claim_id],
                    "source_ids": [snapshot.source_id],
                    "answer": {
                        "status": "UNRESOLVED",
                        "requires": [
                            "isolated model runtime",
                            "protocol-level seed and decoding record",
                            "independent scoring implementation",
                        ],
                    },
                }
            )

    snapshot_by_id = {snapshot.source_id: snapshot for snapshot in snapshots}
    for source_id, claim_ids in sorted(claimed_by_model.items()):
        snapshot = snapshot_by_id[source_id]
        benchmarks = sorted(
            {
                str(item["details"]["benchmark"])
                for item in evidence
                if item["claim_id"] in claim_ids
            }
        )
        tracks.append(
            {
                "track_id": f"replicate_{source_id}",
                "role": active.track_role,
                "strategy": (
                    f"Host {snapshot.repo_id} at revision {snapshot.revision[:12]} in an isolated "
                    f"runner and execute every publisher-reported {active.unit_noun} for this snapshot "
                    f"({', '.join(benchmarks)}) with recorded seeds, prompts, decoding settings, and "
                    "an independent scoring implementation."
                ),
                "hypothesis": (
                    f"{snapshot.repo_id.split('/')[-1]} reproduces its {len(claim_ids)} published "
                    f"{active.unit_noun} result(s) under a protocol Barrot records independently."
                ),
                "assumptions": [
                    "Sufficient compute and a license-compatible isolated runtime exist.",
                    f"Each {active.unit_noun} protocol can be reconstructed without look-ahead leakage.",
                ],
                "dependencies": [],
                "focus_claims": list(claim_ids),
                "provenance": [snapshot.source_id],
            }
        )

    if not claims:
        raise HandoffError(
            f"no model-card {active.unit_noun} claims were found; nothing to hand to the research engine"
        )

    primary_claims = [str(item["claim_id"]) for item in claims]
    bundle = {
        "bundle_version": active.bundle_version,
        "created_at": created_at or _utc_now(),
        "generated_by": "barrot_agent.research.hf_math_components",
        "problem": {
            "problem_id": active.problem_id,
            "title": active.problem_title,
            "domain": active.domain,
            "primary_question": active.primary_question,
            "primary_claims": primary_claims,
            "related_problems": [],
            "acceptance_requirements": {
                "formal_verification_required": False,
                "independent_verification_required": True,
                "resolved_adversarial_reviews_required": True,
                "measured_benchmark_replication_required": True,
            },
            "research_questions": [
                {
                    "question_id": "license_feasibility",
                    "prompt": "Does the declared license permit the evaluation Barrot intends?",
                },
                {
                    "question_id": "runtime_feasibility",
                    "prompt": "Can the pinned snapshot be hosted within the available compute budget?",
                },
                {
                    "question_id": "protocol_integrity",
                    "prompt": "Is the evaluation protocol reconstructable without leakage?",
                },
                {
                    "question_id": "baseline_comparison",
                    "prompt": "How does the measured result compare with a documented baseline?",
                },
            ],
        },
        "sources": sources,
        "claims": claims,
        "evidence": evidence,
        "tracks": tracks,
        "adversarial_reviews": reviews,
        "formal_verification": [],
        "question_map": question_map,
        "provenance": {
            "snapshots": [
                {
                    "repo_id": snapshot.repo_id,
                    "revision": snapshot.revision,
                    "license": snapshot.license,
                    "manifest_sha256": snapshot.manifest_sha256,
                    "source_id": snapshot.source_id,
                }
                for snapshot in snapshots
            ],
            "capability_evidence": "UNMEASURED",
        },
        "limitations": list(active.limitations),
    }
    return bundle


def rank_track_candidates(
    snapshots: Sequence[ComponentSnapshot],
    *,
    required_context_tokens: int = 0,
    license_allowlist: Iterable[str] = DEFAULT_LICENSE_ALLOWLIST,
    feasibility_label: str = "mathematical ability",
) -> list[dict[str, Any]]:
    """Rank snapshots for evaluation planning using non-capability attributes.

    Every entry is explicitly ``UNMEASURED``. A higher rank means only that a
    snapshot is easier to evaluate lawfully and technically; it says nothing
    about the capability itself.
    """
    allowlist = {str(item).strip().lower() for item in license_allowlist}
    ranked: list[dict[str, Any]] = []
    for snapshot in snapshots:
        reasons: list[str] = []
        license_slug = str(snapshot.license).strip().lower()
        license_ok = "*" in allowlist or license_slug in allowlist
        if not license_ok:
            reasons.append(f"license {snapshot.license!r} is not on the reviewed allow-list")
        context = snapshot.config_facts.get("context_window_tokens")
        context_ok = required_context_tokens <= 0
        if required_context_tokens > 0:
            if isinstance(context, (int, float)):
                context_ok = int(context) >= required_context_tokens
                if not context_ok:
                    reasons.append(
                        f"context window {context} < required {required_context_tokens}"
                    )
            else:
                reasons.append("context window is unknown in the snapshot")
        adapter_present = any(
            "adapter" in str(item["path"]).lower() or "lora" in str(item["path"]).lower()
            for item in snapshot.files
            if item.get("verified")
        )
        claim_count = len(snapshot.card_claims)
        feasibility = (
            (2.0 if license_ok else 0.0)
            + (2.0 if context_ok else 0.0)
            + (1.0 if adapter_present else 0.0)
            + min(claim_count, 10) * 0.1
        )
        ranked.append(
            {
                "repo_id": snapshot.repo_id,
                "revision": snapshot.revision,
                "source_id": snapshot.source_id,
                "license": snapshot.license,
                "context_window_tokens": context,
                "adapter_present": adapter_present,
                "card_claim_count": claim_count,
                "eligible": license_ok and context_ok,
                "rank_reasons": reasons,
                "feasibility_score": round(feasibility, 2),
                "score_kind": "evaluation_feasibility_only",
                "capability_evidence": "UNMEASURED",
                "feasibility_label": feasibility_label,
            }
        )
    ranked.sort(key=lambda item: (item["eligible"], item["feasibility_score"]), reverse=True)
    return ranked


def write_registry(
    snapshots: Sequence[ComponentSnapshot],
    path: str | Path,
    *,
    component_root: str | Path | None = None,
    generated_at: str | None = None,
    registry_version: str = REGISTRY_VERSION,
    limitations: Sequence[str] = LIMITATIONS,
) -> Path:
    registry_path = Path(path)
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "registry_version": registry_version,
        "generated_at": generated_at or _utc_now(),
        "component_root": _display_path(Path(component_root)) if component_root else None,
        "score_kind": "evaluation_feasibility_only",
        "capability_evidence": "UNMEASURED",
        "snapshots": [snapshot.to_dict() for snapshot in snapshots],
        "limitations": list(limitations),
    }
    registry_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    return registry_path


def render_handoff(
    snapshots: Sequence[ComponentSnapshot],
    bundle: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    *,
    generated_at: str | None = None,
    title: str = "Hugging Face math component handoff",
    limitations: Sequence[str] = LIMITATIONS,
) -> str:
    lines: list[str] = []
    add = lines.append
    add(f"# {title}")
    add("")
    add(f"- Bundle: `{bundle.get('bundle_version')}`")
    add(f"- Problem: `{bundle['problem']['problem_id']}`")
    if generated_at:
        add(f"- Generated: `{generated_at}`")
    add(f"- Snapshots: {len(snapshots)}")
    add("- Capability evidence: `UNMEASURED` (publisher claims only)")
    add("")
    add("## Snapshots")
    add("| Model | Revision | License | Context | Claims | Verified files |")
    add("|---|---|---|---|---|---|")
    for snapshot in snapshots:
        context = snapshot.config_facts.get("context_window_tokens", "unknown")
        verified = sum(1 for item in snapshot.files if item.get("verified"))
        add(
            f"| `{snapshot.repo_id}` | `{snapshot.revision[:12]}` | `{snapshot.license}` | "
            f"{context} | {len(snapshot.card_claims)} | {verified}/{len(snapshot.files)} |"
        )
    add("")
    add("## Evaluation feasibility ranking")
    add("| Model | Eligible | License | Context | Feasibility | Capability |")
    add("|---|---|---|---|---|---|")
    for item in candidates:
        add(
            f"| `{item['repo_id']}` | {item['eligible']} | `{item['license']}` | "
            f"{item.get('context_window_tokens') or 'unknown'} | {item['feasibility_score']} | "
            f"`{item['capability_evidence']}` |"
        )
    add("")
    add("## Publisher claims handed to the engine")
    for claim in bundle.get("claims", []):
        add(f"- `{claim['claim_id']}`: {claim['statement']}")
    add("")
    add("## Warnings")
    warn = [warning for snapshot in snapshots for warning in snapshot.warnings]
    for warning in warn or ["none"]:
        add(f"- {warning}")
    add("")
    add("## Limitations")
    for item in limitations:
        add(f"- {item}")
    add("")
    return "\n".join(lines)


def handoff(
    *,
    component_root: str | Path | None = None,
    output_dir: str | Path,
    repo_ids: Sequence[str] | None = None,
    required_context_tokens: int = 0,
    license_allowlist: Iterable[str] = DEFAULT_LICENSE_ALLOWLIST,
    mmi_ledger: str | Path | None = None,
    record_mmi: bool = True,
    generated_at: str | None = None,
    profile: BundleProfile | None = None,
    prose_parser: Callable[[str, str], tuple[list[dict[str, Any]], list[str]]] | None = None,
    mmi_event: str = MMI_EVENT,
) -> dict[str, Any]:
    """Build registry, bundle, and report; optionally append the MMI trace."""
    active = profile or BundleProfile()
    snapshots = load_snapshots(component_root, prose_parser=prose_parser)
    if repo_ids:
        wanted = {item.strip() for item in repo_ids}
        snapshots = [item for item in snapshots if item.repo_id in wanted]
        if not snapshots:
            raise HandoffError(f"no snapshots match {sorted(wanted)}")

    stamp = generated_at or _utc_now()
    file_stamp = _file_stamp(stamp)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    registry_path = write_registry(
        snapshots,
        output / f"registry-{file_stamp}.json",
        component_root=component_root,
        generated_at=stamp,
        registry_version=active.registry_version,
        limitations=active.limitations,
    )
    bundle = build_research_bundle(snapshots, created_at=stamp, profile=active)
    bundle_path = output / f"bundle-{file_stamp}.json"
    bundle_path.write_text(json.dumps(bundle, indent=2, sort_keys=True), encoding="utf-8")
    candidates = rank_track_candidates(
        snapshots,
        required_context_tokens=required_context_tokens,
        license_allowlist=license_allowlist,
        feasibility_label=active.feasibility_label,
    )
    report_path = output / f"handoff-{file_stamp}.md"
    report_path.write_text(
        render_handoff(
            snapshots,
            bundle,
            candidates,
            generated_at=stamp,
            title=active.report_title,
            limitations=active.limitations,
        ),
        encoding="utf-8",
    )
    artifacts = {
        "registry": registry_path,
        "bundle": bundle_path,
        "report": report_path,
    }
    result = {
        "artifacts": {name: str(path) for name, path in artifacts.items()},
        "hashes": {name: _sha256_file(path) for name, path in artifacts.items()},
        "repo_ids": [snapshot.repo_id for snapshot in snapshots],
        "revisions": {snapshot.repo_id: snapshot.revision for snapshot in snapshots},
        "claim_count": len(bundle["claims"]),
        "candidates": candidates,
        "capability_evidence": "UNMEASURED",
    }

    if record_mmi:
        ledger_path = Path(mmi_ledger) if mmi_ledger else DEFAULT_MMI_LEDGER
        payload = {
            "repo_ids": result["repo_ids"],
            "revisions": result["revisions"],
            "registry": str(registry_path),
            "registry_sha256": result["hashes"]["registry"],
            "bundle": str(bundle_path),
            "bundle_sha256": result["hashes"]["bundle"],
            "report": str(report_path),
            "report_sha256": result["hashes"]["report"],
            "claim_count": result["claim_count"],
            "capability_evidence": "UNMEASURED",
        }
        try:
            MMILedger(ledger_path).append(
                mmi_event,
                payload,
                source_id="+".join(result["repo_ids"])[:200],
                result_hash=result["hashes"]["bundle"],
            )
        except Exception as exc:  # noqa: BLE001 - fail closed, keep the artifacts
            raise HandoffMMIError(
                f"MMI append failed: {type(exc).__name__}: {exc}", artifacts
            ) from exc

    return result


__all__ = [
    "BUNDLE_VERSION",
    "BundleProfile",
    "CLAIM_KIND",
    "ComponentIntegrityError",
    "ComponentSnapshot",
    "DEFAULT_COMPONENT_ROOT",
    "DEFAULT_LICENSE_ALLOWLIST",
    "DEFAULT_MMI_LEDGER",
    "HandoffError",
    "HandoffMMIError",
    "LIMITATIONS",
    "MANIFEST_VERSION",
    "MMI_EVENT",
    "REGISTRY_VERSION",
    "build_research_bundle",
    "handoff",
    "load_snapshot",
    "load_snapshots",
    "rank_track_candidates",
    "render_handoff",
    "write_registry",
]
