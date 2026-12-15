"""Reverse-engineering domain profile for the Hugging Face component bridge.

This module is a *profile*, not a second pipeline. It reuses:

* :mod:`barrot_agent.research.hf_math_puller` for discovery gating, license and
  size refusal, component planning, manifests, and the MMI append;
* :mod:`barrot_agent.research.hf_math_components` for manifest verification,
  config/tokenizer extraction, table-claim extraction, bundle assembly,
  feasibility ranking, and the handoff report.

What is genuinely domain-specific and lives here:

* which repositories are reverse-engineering candidates, and the exclusion of
  quantised derivatives (GGUF/AWQ/GPTQ/EXL2) that carry no architecture facts;
* a conservative prose parser for reverse-engineering *capability assertions*
  and *metric self-reports*, which the mathematics parser would miss or
  misclassify;
* the wording of the research bundle.

Hard boundaries
---------------
A model card is a publisher claim. Nothing here measures a capability, executes
a model, runs a decompiler, or validates generated source. Claims stay
``HYPOTHESIS`` and evidence stays ``UNASSESSED``; the bundle carries no
formal-verification target, so the engine's acceptance gate cannot pass on
metadata alone. Per TRACE-5, a publisher statement is at best grade ``E``
(existence only), never ``Q``.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from barrot_agent.research.hf_math_components import (
    DEFAULT_LICENSE_ALLOWLIST,
    BundleProfile,
    ComponentSnapshot,
    _match_model_row,
    _model_aliases,
    _normalize_label,
    handoff,
    load_snapshot,
)

RE_DOMAIN = "software.reverse_engineering_capability"
RE_CLAIM_TYPE = "reverse_engineering_capability_claim"
RE_PROBLEM_ID = "hf_reverse_engineering_capability"
RE_REGISTRY_VERSION = "barrot-hf-re-registry/1"
RE_MMI_EVENT = "hf_reverse_engineering_handoff"

DEFAULT_RE_COMPONENT_ROOT = (
    Path(__file__).resolve().parents[2] / ".barrot" / "hf_re_components"
)

# Repositories excluded because a quantised or serialised derivative exposes no
# architecture or tokenizer facts, and its card is usually a copy of the parent.
_QUANT_TOKENS = (
    "gguf",
    "awq",
    "gptq",
    "exl2",
    "bnb",
    "int4",
    "int8",
    "q2_k",
    "q3_k",
    "q4_0",
    "q4_k",
    "q5_k",
    "q6_k",
    "q8_0",
    "w4a16",
    "fp8",
)

RE_QUERIES = (
    "decompile",
    "decompiler",
    "reverse engineering",
    "binary analysis",
    "vulnerability detection",
    "ghidra",
    "disassembly",
    "malware analysis",
)

# Metric vocabulary observed in reverse-engineering model cards. Deliberately
# narrow: a sentence must name one of these to become a metric claim.
RE_METRIC_RE = re.compile(
    r"\b(re-?executability|re-?compilability|re-?executable|re-?compilable|"
    r"pass@\d+|pass@k|exact[- ]match|codebleu|edit[- ]similarity|"
    r"compile rate|accuracy|precision|recall|f1|bleu)\b",
    re.IGNORECASE,
)

# Capability verbs. A sentence must name one of these to become a capability
# assertion, and must also name the model or use an explicit self-reference.
RE_CAPABILITY_RE = re.compile(
    r"\b(decompil(?:e|es|ed|ation|er)|disassembl(?:e|es|ed|y)|"
    r"reverse[- ]engineer(?:s|ed|ing)?|deobfuscat(?:e|es|ed|ion)|"
    r"reconstruct(?:s|ed|ing)?\s+(?:the\s+)?(?:source|code|function)|"
    r"recover(?:s|ed|ing)?\s+(?:the\s+)?(?:function|symbol|type|struct)|"
    r"lift(?:s|ed|ing)?\s+(?:to\s+)?(?:ir|intermediate representation)|"
    r"vulnerabilit(?:y|ies)\s+detect(?:s|ed|ion)|"
    r"malware\s+(?:analysis|classification|detection)|"
    r"binary\s+(?:analysis|understanding|similarity))\b",
    re.IGNORECASE,
)

_SELF_REFERENCE_RE = re.compile(
    r"\b(this model|our model|the model|we (?:present|introduce|release|train))\b",
    re.IGNORECASE,
)
_PRONOUN_START_RE = re.compile(r"^(it|this|they|these)\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_MAX_CLAIMS_PER_MODEL = 40
_MAX_UNPARSED = 12

# Canonical task nouns. The regex matches inflections; a claim must read as a
# task, not as the raw verb form that happened to appear in the sentence.
_TASK_LABELS = (
    (re.compile(r"\bdecompil", re.IGNORECASE), "decompilation"),
    (re.compile(r"\bdisassembl", re.IGNORECASE), "disassembly"),
    (re.compile(r"\breverse[- ]engineer", re.IGNORECASE), "reverse engineering"),
    (re.compile(r"\bdeobfuscat", re.IGNORECASE), "deobfuscation"),
    (re.compile(r"\breconstruct", re.IGNORECASE), "source reconstruction"),
    (re.compile(r"\brecover", re.IGNORECASE), "symbol recovery"),
    (re.compile(r"\blift", re.IGNORECASE), "intermediate-representation lifting"),
    (re.compile(r"\bvulnerabilit", re.IGNORECASE), "vulnerability detection"),
    (re.compile(r"\bmalware", re.IGNORECASE), "malware analysis"),
    (re.compile(r"\bbinary\s+(?:analysis|understanding|similarity)", re.IGNORECASE), "binary analysis"),
)


def _task_label(matched: str) -> str:
    for pattern, label in _TASK_LABELS:
        if pattern.search(matched):
            return label
    return matched.strip().lower()


def _number_near(sentence: str, metric_start: int, metric_end: int) -> str | None:
    """Return the numeric value that belongs to the metric, not to a model name."""
    before = sentence[:metric_start]
    preceding = list(re.finditer(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*%?\s*(?:of\s+)?$", before))
    if preceding:
        return preceding[-1].group(1)
    after = sentence[metric_end:]
    following = re.match(r"[^.!?\d]{0,20}?(\d+(?:\.\d+)?)\s*%?", after)
    if following:
        return following.group(1)
    return None


class _HtmlTableCollector(HTMLParser):
    """Collect HTML tables as rows of (text, colspan) cells.

    Hugging Face model cards frequently publish results as HTML tables, which a
    markdown-table extractor cannot see. ``rowspan`` is not modelled; a spanned
    cell is attributed to the row where it appears.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[tuple[str, int]]]] = []
        self._table: list[list[tuple[str, int]]] | None = None
        self._row: list[tuple[str, int]] | None = None
        self._cell_text: list[str] | None = None
        self._colspan = 1

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell_text = []
            values = dict(attrs)
            try:
                self._colspan = max(1, int(values.get("colspan") or 1))
            except (TypeError, ValueError):
                self._colspan = 1
        elif tag == "br" and self._cell_text is not None:
            self._cell_text.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell_text is not None and self._row is not None:
            text = " ".join("".join(self._cell_text).split())
            self._row.append((text, self._colspan))
            self._cell_text = None
        elif tag == "tr" and self._row is not None and self._table is not None:
            if self._row:
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            if self._table:
                self.tables.append(self._table)
            self._table = None

    def handle_data(self, data: str) -> None:
        if self._cell_text is not None:
            self._cell_text.append(data)


def _expand(cells: Sequence[tuple[str, int]]) -> list[str]:
    out: list[str] = []
    for text, span in cells:
        out.extend([text] * span)
    return out


def parse_re_html_table_claims(
    text: str, repo_id: str, *, limit: int = _MAX_CLAIMS_PER_MODEL
) -> list[dict[str, Any]]:
    """Extract numeric cells from HTML tables whose first column names the model."""
    collector = _HtmlTableCollector()
    try:
        collector.feed(text)
    except Exception:  # noqa: BLE001 - malformed markup must not abort extraction
        return []
    aliases = [
        normalized
        for normalized in (_normalize_label(item) for item in _model_aliases(repo_id))
        if normalized
    ]
    claims: list[dict[str, Any]] = []
    for table in collector.tables:
        if len(table) < 3:
            continue
        expanded = [_expand(row) for row in table]
        # Rows before the first genuine data row form the header. A genuine data
        # row starts with a non-numeric label and carries at least two numbers.
        data_start = None
        for index, cells in enumerate(expanded):
            if not cells:
                continue
            numeric = sum(1 for cell in cells[1:] if _NUMBER_RE.search(cell))
            labelled = bool(re.search(r"[A-Za-z]{3,}", cells[0]))
            if numeric >= 2 and labelled:
                data_start = index
                break
        if data_start is None:
            continue
        header_rows = expanded[:data_start]
        width = max(len(cells) for cells in expanded)
        header: list[str] = []
        for column in range(width):
            labels: list[str] = []
            for row_index, row in enumerate(header_rows):
                if not row or len({_normalize_label(cell) for cell in row}) == 1:
                    continue  # a section banner, not a column label
                offset = 0
                if row_index > 0 and len(row) == width - 1:
                    # A sub-header without the model column belongs to columns 1..N.
                    offset = 1
                position = column - offset
                text = row[position].strip() if 0 <= position < len(row) else ""
                if text and (not labels or labels[-1] != text):
                    labels.append(text)
            header.append(" · ".join(labels))
        section = ""
        matched_rows: list[tuple[list[str], str, bool]] = []
        for cells in expanded[data_start:]:
            if not cells:
                continue
            if len({_normalize_label(cell) for cell in cells}) == 1:
                # A full-width section row names the block the following rows
                # belong to (for example "Ours" or "Refine-Based Method").
                section = cells[0].strip()
                continue
            first = _normalize_label(cells[0])
            exact = first in aliases
            partial = any(alias and alias in first for alias in aliases)
            if exact or partial:
                matched_rows.append((cells, section, exact))
        # An ablation row such as "Model+SCC" contains the alias but is a
        # different checkpoint; exact rows win whenever any exist.
        if any(exact for _, _, exact in matched_rows):
            matched_rows = [row for row in matched_rows if row[2]]
        for cells, section, _exact in matched_rows:
            for column, cell in enumerate(cells[1:], start=1):
                if column >= len(header) or not header[column]:
                    continue
                if header[column].strip().lower() in {"model", "model/metrics", ""}:
                    continue
                values = _NUMBER_RE.findall(cell)
                if not values:
                    continue
                benchmark = header[column].strip()
                if section:
                    benchmark = f"{section} · {benchmark}"
                claims.append(
                    {
                        "kind": "metric",
                        "benchmark": benchmark,
                        "value": values[0],
                        "annotation": None,
                        "variant": cells[0].strip(),
                        "quote": " | ".join(cells),
                        "header_quote": " | ".join(header),
                        "line": 0,
                        "method": "html_table",
                    }
                )
                if len(claims) >= limit:
                    return claims
    return claims


def _statement(snapshot: ComponentSnapshot, claim: Mapping[str, Any]) -> str:
    if claim.get("kind") == "capability":
        return (
            f"The publisher's model card presents {claim['variant']} as capable of "
            f"{claim['benchmark']}; Barrot has not reproduced the capability."
        )
    annotation = f" (annotation {claim['annotation']})" if claim.get("annotation") else ""
    return (
        f"The publisher's model card reports {claim['variant']} on "
        f"{claim['benchmark']} with value {claim['value']}{annotation}; "
        "Barrot has not reproduced the measurement."
    )


RE_PROFILE = BundleProfile(
    problem_id=RE_PROBLEM_ID,
    domain=RE_DOMAIN,
    claim_type=RE_CLAIM_TYPE,
    track_role="capability_replication",
    unit_noun="capability claim",
    problem_title=(
        "Measured reverse-engineering capability of locally pulled Hugging Face models"
    ),
    primary_question=(
        "Which publisher-claimed reverse-engineering capabilities for locally pulled "
        "Hugging Face models survive independent replication?"
    ),
    evidence_summary=(
        "Publisher capability claim or metric self-report; no independent reproduction "
        "evidence."
    ),
    objections=(
        "Publisher capability claims are promotional text, not measurement.",
        "Task definitions and scoring scripts for reverse-engineering benchmarks are "
        "usually undisclosed.",
        "A model that emits source code is not evidence that the source is correct, "
        "compilable, or semantically equivalent.",
        "Training-data overlap with public reverse-engineering benchmarks is not excluded.",
    ),
    question="What would independently reproduce {variant} on {benchmark}?",
    statement_builder=_statement,
    registry_version=RE_REGISTRY_VERSION,
    report_title="Hugging Face reverse-engineering component handoff",
    feasibility_label="reverse-engineering ability",
    bundle_version="barrot-hf-re-research-bundle/1",
    limitations=(
        "Model-card claims are publisher self-reports; none is an independently reproduced measurement.",
        "Observed config and tokenizer values describe the pinned snapshot bytes only, not model behaviour.",
        "Feasibility ranking uses license, context window, adapter presence, and claim count; it does not measure reverse-engineering ability.",
        "No weights are executed and no decompiler is run; every candidate remains UNMEASURED.",
        "Capability assertions are accepted only when the sentence names the pulled model or uses an explicit self-reference; everything else is preserved as unparsed.",
        "The generated research bundle has no formal-verification target, so the engine's acceptance gate cannot pass on metadata alone.",
        "Publisher statements are TRACE-5 grade E (existence only) at best; none is grade Q.",
    ),
)


def _is_quantised(repo_id: str) -> bool:
    lowered = repo_id.lower()
    return any(token in lowered for token in _QUANT_TOKENS)


def _sentences(text: str) -> list[tuple[int, str]]:
    """Return (1-based line number, sentence) for prose outside code fences."""
    out: list[tuple[int, str]] = []
    in_fence = False
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not stripped or stripped.startswith("|"):
            continue
        if stripped.startswith("#"):
            continue
        for sentence in _SENTENCE_SPLIT_RE.split(stripped):
            sentence = sentence.strip()
            if len(sentence) >= 24:
                out.append((line_no, sentence))
    return out


def _names_model(sentence: str, repo_id: str) -> bool:
    lowered = _normalize_label(sentence)
    if _SELF_REFERENCE_RE.search(sentence):
        return True
    for alias in _model_aliases(repo_id):
        normalized = _normalize_label(alias)
        if normalized and normalized in lowered:
            return True
    return False


def _alias_pattern(repo_id: str) -> re.Pattern[str]:
    """Match the model name across -, _, and space separators."""
    name = repo_id.split("/")[-1]
    parts = [re.escape(part) for part in re.split(r"[-_.]+", name) if part]
    if not parts:
        return re.compile(r"(?!x)x")
    return re.compile(r"\b" + r"[-_ ]?".join(parts) + r"\b", re.IGNORECASE)


def parse_re_claims(
    text: str, repo_id: str
) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract reverse-engineering claims from a model card.

    Combines HTML-table metrics, metric self-reports in prose, and capability
    assertions. Returns ``(claims, unparsed)``. Prose attribution requires the
    sentence to name the pulled model, to use an explicit self-reference, or to
    open with a pronoun whose immediately preceding prose sentence named the
    model. Anything else is preserved in ``unparsed`` rather than guessed at.
    """
    claims: list[dict[str, Any]] = parse_re_html_table_claims(text, repo_id)
    unparsed: list[str] = []
    seen: set[tuple[str, str]] = {
        (_normalize_label(str(item["benchmark"])), str(item["value"]))
        for item in claims
    }
    previous_named = False

    for line_no, sentence in _sentences(text):
        identity_here = _model_mentioned_anywhere(sentence, repo_id)
        # Mask the model name so that a task word inside it ("ReF-Decompile")
        # cannot be mistaken for a capability assertion.
        masked = _alias_pattern(repo_id).sub(" the model ", sentence)
        metric = RE_METRIC_RE.search(masked)
        capability = RE_CAPABILITY_RE.search(masked)
        named = identity_here or (
            previous_named and bool(_PRONOUN_START_RE.match(sentence))
        )
        if not metric and not capability:
            previous_named = identity_here
            continue
        previous_named = identity_here or named
        if not named:
            if len(unparsed) < _MAX_UNPARSED:
                unparsed.append(f"line {line_no}: {sentence}")
            continue

        if metric:
            value = _number_near(sentence, metric.start(), metric.end())
            if value is None:
                if len(unparsed) < _MAX_UNPARSED:
                    unparsed.append(f"line {line_no}: {sentence}")
                continue
            benchmark = metric.group(1).strip()
            key = (_normalize_label(benchmark), value)
            if key in seen:
                continue
            seen.add(key)
            claims.append(
                {
                    "kind": "metric",
                    "benchmark": benchmark,
                    "value": value,
                    "annotation": None,
                    "variant": repo_id.split("/")[-1],
                    "quote": sentence,
                    "header_quote": "",
                    "line": line_no,
                    "method": "prose_metric",
                }
            )
        elif capability:
            task = _task_label(capability.group(1))
            key = (_normalize_label(task), "claimed")
            if key in seen:
                continue
            seen.add(key)
            claims.append(
                {
                    "kind": "capability",
                    "benchmark": task,
                    "value": "claimed",
                    "annotation": None,
                    "variant": repo_id.split("/")[-1],
                    "quote": sentence,
                    "header_quote": "",
                    "line": line_no,
                    "method": "prose_capability",
                }
            )
        if len(claims) >= _MAX_CLAIMS_PER_MODEL:
            break

    return claims, unparsed


def _model_mentioned_anywhere(sentence: str, repo_id: str) -> bool:
    """True when the sentence itself carries model identity or a self-reference."""
    if _SELF_REFERENCE_RE.search(sentence):
        return True
    lowered = _normalize_label(sentence)
    return any(
        normalized and normalized in lowered
        for normalized in (_normalize_label(alias) for alias in _model_aliases(repo_id))
    )


def load_re_snapshot(component_dir: str):
    """Load one verified snapshot with the reverse-engineering prose parser."""
    return load_snapshot(component_dir, prose_parser=parse_re_claims)


def re_handoff(
    *,
    output_dir: str,
    component_root: str | None = None,
    repo_ids: Sequence[str] | None = None,
    required_context_tokens: int = 0,
    license_allowlist: Iterable[str] = DEFAULT_LICENSE_ALLOWLIST,
    mmi_ledger: str | None = None,
    record_mmi: bool = True,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build the reverse-engineering registry, bundle, report, and MMI trace."""
    root = component_root or str(DEFAULT_RE_COMPONENT_ROOT)
    result = handoff(
        component_root=root,
        output_dir=output_dir,
        repo_ids=repo_ids,
        required_context_tokens=required_context_tokens,
        license_allowlist=license_allowlist,
        mmi_ledger=mmi_ledger,
        record_mmi=record_mmi,
        generated_at=generated_at,
        profile=RE_PROFILE,
        prose_parser=parse_re_claims,
        mmi_event=RE_MMI_EVENT,
    )
    result["domain"] = RE_DOMAIN
    result["claim_type"] = RE_CLAIM_TYPE
    result["capability_evidence"] = "UNMEASURED"
    return result


def table_claims_for_review(readme: str, repo_id: str) -> list[dict[str, Any]]:
    """Expose the shared table extractor for tests and review without a pull."""
    from barrot_agent.research.hf_math_components import _parse_table_claims

    return _parse_table_claims(readme, repo_id)


def matches_model_row(cells: Sequence[str], repo_id: str) -> bool:
    """Shared row-matching helper, exposed for tests."""
    return _match_model_row(cells, _model_aliases(repo_id))


__all__ = [
    "DEFAULT_RE_COMPONENT_ROOT",
    "RE_CLAIM_TYPE",
    "RE_DOMAIN",
    "RE_MMI_EVENT",
    "RE_PROBLEM_ID",
    "RE_PROFILE",
    "RE_QUERIES",
    "RE_REGISTRY_VERSION",
    "load_re_snapshot",
    "parse_re_claims",
    "parse_re_html_table_claims",
    "re_handoff",
]
