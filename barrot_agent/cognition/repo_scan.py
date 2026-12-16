"""Deterministic repository-wide ambiguity scanner.

The scanner is an inventory and a classifier, not a fixer. It records the exact
file and line for every match, groups findings by ambiguity category, and keeps
the exclusion list visible. It reuses the existing `AmbiguityAssessment` layer to
turn a scan into a durable record, so a scan is another ambiguity input rather
than a parallel reporting system.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .ambiguity import (
    AmbiguityAssessment,
    MissingInformation,
    assess_ambiguity,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_ROOTS = (
    "barrot_agent",
    "tests",
    "docs",
    "scripts",
    ".github",
    ".opencode",
)
TOP_LEVEL_GLOBS = ("*.md", "*.json", "*.yaml", "*.yml", "*.toml", "*.cfg", "*.ini")

EXCLUDED_DIRS = {
    ".git",
    ".barrot-backup",
    ".cache",
    ".mypy_cache",
    ".nox",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "archive",
    "backups",
    "build",
    "checkpoints",
    "coverage",
    "data",
    "dist",
    "htmlcov",
    "models",
    "node_modules",
    "outputs",
    "results",
    "site-packages",
    "temp",
    "tmp",
    "venv",
    ".opencode/node_modules",
    ".opencode/cache",
    ".opencode/tmp",
}
# Top-level trees that are generated, operational, or historical. They are
# recorded as exclusions instead of being silently skipped.
EXCLUDED_TOP_LEVEL = {
    ".barrot",
    "barrot_chunk_results",
    "brain_corpus",
    "feedback_loops",
    "hf_space",
    "market",
    "memory-bundles",
    "ping-pongings",
    "research",
    "runs",
}
EXCLUDED_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz",
    ".tar", ".wav", ".mp3", ".mp4", ".mov", ".pyc", ".so", ".dll", ".dylib",
    ".woff", ".woff2", ".ttf", ".otf", ".db", ".sqlite", ".sqlite3", ".lock",
    ".min.js", ".map", ".jsonl", ".csv", ".mid", ".midi", ".flac", ".ogg",
    ".aif", ".aiff", ".pkl", ".pt", ".bin", ".onnx", ".h5", ".npy", ".npz",
    ".parquet", ".xlsx", ".docx", ".pptx",
}
EXCLUDED_FILES = {
    ".coverage",
    "barrot_agent/mcp_provenance.jsonl",
    "barrot_all_chunk_analysis.txt",
    "barrot_chunk_analysis.txt",
    "barrot_compact_analysis.txt",
    "barrot_partial_syntheses.txt",
    "package-lock.json",
    "uv.lock",
    "poetry.lock",
    "barrot_agent/cognition/repo_scan.py",
    "tests/test_repo_ambiguity_scan.py",
}
EXCLUDED_PREFIXES = (
    ".barrot/",
    "barrot_chunk_results/",
    "brain_corpus/",
    "docs/cognition/",
    "market/",
    "ping-pongings/",
    "research/xrp_intelligence/",
    "web/",
)


@dataclass(frozen=True)
class ScanRule:
    name: str
    category: str
    severity: str
    pattern: str
    why: str


RULES: tuple[ScanRule, ...] = (
    ScanRule(
        "todo_marker", "missing_information", "medium",
        r"\b(TODO|FIXME|XXX|HACK|TBD)\b",
        "an explicit unfinished-work marker",
    ),
    ScanRule(
        "not_implemented", "missing_information", "medium",
        r"\b(not implemented|placeholder|stub)\b",
        "a placeholder or unimplemented path",
    ),
    ScanRule(
        "bare_except", "suppressed_uncertainty", "high",
        r"except\s*:",
        "a bare except discards the failure type",
    ),
    ScanRule(
        "broad_except", "suppressed_uncertainty", "medium",
        r"except\s+Exception\s*:",
        "a broad except can hide an unexpected failure",
    ),
    ScanRule(
        "silent_suppression", "suppressed_uncertainty", "medium",
        r"\b(silently|ignore_errors|suppress(?:ed|ion)?)\b",
        "the text describes dropping a signal without recording it",
    ),
    ScanRule(
        "fallback_path", "unhandled_edge_case", "medium",
        r"\b(fallback|best effort|default to)\b",
        "a fallback path whose trigger and evidence may be undefined",
    ),
    ScanRule(
        "undefined_behavior", "unhandled_edge_case", "high",
        r"\b(undefined behavior|not handled|edge case)\b",
        "an explicitly undefined or unhandled case",
    ),
    ScanRule(
        "conflicting_records", "conflicting_data", "medium",
        r"\b(disagree\w*|mismatch\w*|diverg\w*)\b",
        "two records or sources may not agree",
    ),
    ScanRule(
        "contradictory_spec", "contradictory_specification", "high",
        r"\b(contradict\w*|inconsistent\w*)\b",
        "a specification or claim may contradict another",
    ),
    ScanRule(
        "implicit_dependency", "implicit_dependency", "low",
        r"\b(assumes?|assumption|prerequisite|depends? on)\b",
        "a dependency or assumption is stated without its evidence",
    ),
    ScanRule(
        "uncertain_claim", "uncertain_classification", "low",
        r"\b(ambiguous|unclear|not sure|probably|maybe|possibly|seems?|appears?|likely)\b",
        "a claim is not classified as fact, hypothesis, or unknown",
    ),
    ScanRule(
        "knowledge_gap", "knowledge_gap", "low",
        r"\b(unknown|cannot determine|insufficient evidence|no data)\b",
        "a fact or capability is marked unknown without an owner or next step",
    ),
    ScanRule(
        "duplicated_logic", "duplicated_logic", "low",
        r"\b(duplicat\w*|copy(?:ied)?|same as)\b",
        "a second implementation may duplicate an existing one",
    ),
    ScanRule(
        "approval_boundary", "governance_gap", "medium",
        r"\b(requires? (?:explicit )?approval|approval needed|authorization required)\b",
        "an approval boundary is named without its enforcement point",
    ),
)


@dataclass(frozen=True)
class ScanFinding:
    path: str
    line: int
    category: str
    severity: str
    rule: str
    excerpt: str

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "line": self.line,
            "category": self.category,
            "severity": self.severity,
            "rule": self.rule,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class InstructionCheck:
    path: str
    code: str
    detail: str

    def to_dict(self) -> dict:
        return {"path": self.path, "code": self.code, "detail": self.detail}


@dataclass(frozen=True)
class ScanReport:
    root: str
    files_scanned: int
    files_skipped: int
    exclusions: tuple[str, ...]
    findings: tuple[ScanFinding, ...]

    def counts_by_category(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.category] = counts.get(finding.category, 0) + 1
        return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))

    def counts_by_severity(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.severity] = counts.get(finding.severity, 0) + 1
        return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))

    def top_files(self, limit: int = 10) -> tuple[tuple[str, int], ...]:
        counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.path] = counts.get(finding.path, 0) + 1
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return tuple(ranked[:limit])

    def patterns(self, limit: int = 20) -> tuple[dict, ...]:
        """Recurring rule/category groups, not a second finding list.

        A pattern is a rule that fires in more than one place. It is the unit
        that can be consolidated into shared infrastructure; a single finding
        stays a local repair.
        """
        groups: dict[tuple[str, str], list[ScanFinding]] = {}
        for finding in self.findings:
            groups.setdefault((finding.category, finding.rule), []).append(finding)
        ranked = sorted(
            groups.items(),
            key=lambda item: (-len(item[1]), item[0][0], item[0][1]),
        )
        patterns = []
        for (category, rule), items in ranked[:limit]:
            files = sorted({item.path for item in items})
            patterns.append(
                {
                    "category": category,
                    "rule": rule,
                    "count": len(items),
                    "files": files[:5],
                    "examples": [
                        f"{item.path}:{item.line}" for item in items[:5]
                    ],
                }
            )
        return tuple(patterns)

    def signature(self) -> str:
        """Stable identity for a scan result, independent of file mtimes."""
        payload = {
            "files_scanned": self.files_scanned,
            "files_skipped": self.files_skipped,
            "counts_by_category": self.counts_by_category(),
            "counts_by_severity": self.counts_by_severity(),
            "top_files": [list(item) for item in self.top_files(20)],
            "findings_total": len(self.findings),
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def to_dict(self, *, include_findings: bool = True) -> dict:
        payload = {
            "root": self.root,
            "files_scanned": self.files_scanned,
            "files_skipped": self.files_skipped,
            "exclusions": list(self.exclusions),
            "counts_by_category": self.counts_by_category(),
            "counts_by_severity": self.counts_by_severity(),
            "top_files": [list(item) for item in self.top_files()],
            "patterns": list(self.patterns()),
            "findings_total": len(self.findings),
            "signature": self.signature(),
        }
        if include_findings:
            payload["findings"] = [finding.to_dict() for finding in self.findings]
        return payload


def _severity_for(path: str, rule: ScanRule) -> str:
    severity = rule.severity
    if path.startswith(("tests/", "docs/", ".github/")):
        severity = {"high": "medium", "medium": "low", "low": "low"}[severity]
    if path.startswith(("barrot_agent/trading/", "barrot_agent/inbound/",
                        "barrot_agent/telegram/", "barrot_agent/orchestration/",
                        "scripts/")):
        if rule.category in ("suppressed_uncertainty", "governance_gap"):
            severity = {"low": "medium", "medium": "high", "high": "high"}[severity]
    return severity


def _is_excluded(relative: str, suffix: str) -> str | None:
    if relative in EXCLUDED_FILES:
        return f"file:{relative}"
    for prefix in EXCLUDED_PREFIXES:
        if relative.startswith(prefix):
            return f"prefix:{prefix}"
    if suffix in EXCLUDED_SUFFIXES:
        return f"suffix:{suffix}"
    return None


def scan_text(relative: str, text: str) -> tuple[ScanFinding, ...]:
    findings: list[ScanFinding] = []
    lines = text.splitlines()
    for rule in RULES:
        pattern = re.compile(rule.pattern, re.IGNORECASE)
        for number, line in enumerate(lines, start=1):
            if not pattern.search(line):
                continue
            findings.append(
                ScanFinding(
                    path=relative,
                    line=number,
                    category=rule.category,
                    severity=_severity_for(relative, rule),
                    rule=rule.name,
                    excerpt=line.strip()[:160],
                )
            )
    return tuple(findings)


def _iter_files(
    root: Path, roots: tuple[str, ...] | None, exclusions: set[str]
):
    seen: set[Path] = set()
    if roots is None:
        discovered = []
        for entry in sorted(root.iterdir()):
            if entry.name in EXCLUDED_DIRS:
                exclusions.add(f"dir:{entry.name}")
                continue
            discovered.append(entry.name)
        roots = tuple(discovered)
    for name in roots:
        base = root / name
        if not base.exists():
            continue
        if name in EXCLUDED_DIRS or Path(name).name in EXCLUDED_DIRS:
            exclusions.add(f"dir:{name}")
            continue
        if base.is_file():
            yield base
            continue
        for current, dirs, files in os.walk(base):
            kept = []
            for directory in dirs:
                relative_dir = str(
                    Path(current, directory).relative_to(root)
                ).replace(os.sep, "/")
                if directory in EXCLUDED_DIRS or relative_dir in EXCLUDED_DIRS:
                    exclusions.add(f"dir:{relative_dir}")
                    continue
                kept.append(directory)
            dirs[:] = kept
            for filename in files:
                path = Path(current, filename)
                if path not in seen:
                    seen.add(path)
                    yield path
    for pattern in TOP_LEVEL_GLOBS:
        for path in root.glob(pattern):
            if path.is_file() and path not in seen:
                seen.add(path)
                yield path


def scan_repository(
    root: Path | str = REPO_ROOT,
    *,
    roots: tuple[str, ...] | None = None,
    max_file_bytes: int = 1_000_000,
) -> ScanReport:
    root = Path(root).resolve()
    findings: list[ScanFinding] = []
    exclusions: set[str] = set()
    files_scanned = 0
    files_skipped = 0

    if roots is not None:
        for name in roots:
            if name in EXCLUDED_DIRS or Path(name).name in EXCLUDED_DIRS:
                exclusions.add(f"dir:{name}")

    for path in _iter_files(root, roots, exclusions):
        relative = str(path.relative_to(root)).replace(os.sep, "/")
        excluded = _is_excluded(relative, path.suffix.lower())
        if excluded is not None:
            exclusions.add(excluded)
            files_skipped += 1
            continue
        try:
            if path.stat().st_size > max_file_bytes:
                exclusions.add("oversize")
                files_skipped += 1
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            exclusions.add("unreadable")
            files_skipped += 1
            continue
        files_scanned += 1
        findings.extend(scan_text(relative, text))

    severity_order = {"high": 0, "medium": 1, "low": 2}
    findings.sort(
        key=lambda item: (
            severity_order.get(item.severity, 3), item.path, item.line, item.rule
        )
    )
    return ScanReport(
        root=str(root),
        files_scanned=files_scanned,
        files_skipped=files_skipped,
        exclusions=tuple(sorted(exclusions)),
        findings=tuple(findings),
    )


def scan_to_assessment(
    report: ScanReport,
    *,
    cycle=None,
    top: int = 3,
) -> AmbiguityAssessment:
    """Turn a scan into the existing ambiguity record.

    One category is one missing item. The top locations are the evidence, not a
    conclusion. The only safe next step is review; no source file is changed.
    """
    missing = []
    for category, count in report.counts_by_category().items():
        examples = [
            f"{finding.path}:{finding.line}"
            for finding in report.findings
            if finding.category == category
        ][:top]
        missing.append(
            MissingInformation(
                item=category,
                why=f"{count} findings; examples: {', '.join(examples)}",
                source="repo_scan",
            )
        )
    kwargs = {
        "missing": missing,
        "assets": tuple(sorted({rule.name for rule in RULES})),
        "reversible_step": (
            "review the scan report; change no source file until a finding is selected"
        ),
        "known_capabilities": ("ambiguity_assessment", "gist_memory"),
        "proposed_capability": "ambiguity assessment",
        "discover": False,
        "provenance": "repo:ambiguity-scan",
    }
    instruction = (
        f"Audit the repository for ambiguity: {report.files_scanned} files scanned; "
        f"signature {report.signature()}."
    )
    if cycle is not None:
        return cycle.consider_ambiguity(instruction, **kwargs)
    return assess_ambiguity(instruction, **kwargs)


def scan_and_record(
    root: Path | str = REPO_ROOT,
    *,
    cycle=None,
    roots: tuple[str, ...] | None = None,
    max_file_bytes: int = 1_000_000,
):
    """Scan, turn the result into an assessment, and feed existing memory.

    Returns `(cycle, report, assessment)`. No source file is changed. A caller
    that passes the same cycle on the next scan gets the prior scan through the
    existing `GistMemory`, so a changed signature is visible as a new record.
    """
    from .cycle import CognitiveCycle

    report = scan_repository(
        root, roots=roots, max_file_bytes=max_file_bytes
    )
    cycle = cycle or CognitiveCycle()
    assessment = scan_to_assessment(report, cycle=cycle)
    return cycle, report, assessment


def check_agent_instructions(root: Path | str = REPO_ROOT) -> tuple[InstructionCheck, ...]:
    """Compare configured MCP servers with the agent instruction surface.

    This is a detector, not an editor. A mismatch is reported with its exact
    file so the protected prompt surface is not changed without approval.
    """
    root = Path(root).resolve()
    checks: list[InstructionCheck] = []
    config_path = root / "opencode.json"
    if not config_path.is_file():
        return ()
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (InstructionCheck("opencode.json", "unreadable_config", "cannot parse"),)
    configured = set(config.get("mcp", {}).get("servers", {}))

    agents_path = root / "AGENTS.md"
    if agents_path.is_file():
        text = agents_path.read_text(encoding="utf-8")
        mcp_lines = [
            line.lower() for line in text.splitlines() if "mcp" in line.lower()
        ]
        documented = " ".join(mcp_lines)
        for server in sorted(configured):
            if server.lower() not in documented:
                checks.append(
                    InstructionCheck(
                        "AGENTS.md",
                        "mcp_server_not_documented",
                        server,
                    )
                )

    prompt_path = root / ".opencode" / "agent" / "barrot.md"
    if prompt_path.is_file():
        text = prompt_path.read_text(encoding="utf-8")
        for line in text.splitlines():
            match = re.search(r"Use\s+(.+?)\s+MCPs?", line, re.IGNORECASE)
            if match is None:
                continue
            for name in re.split(r"\s*(?:\+|,|and)\s*", match.group(1)):
                candidate = name.strip().lower()
                if not re.fullmatch(r"[a-z][a-z0-9_-]+", candidate):
                    continue
                if candidate not in configured:
                    checks.append(
                        InstructionCheck(
                            ".opencode/agent/barrot.md",
                            "mcp_server_not_configured",
                            candidate,
                        )
                    )
    return tuple(checks)
