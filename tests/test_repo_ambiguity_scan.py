"""AMB-003: the repository scanner is an inventory, not a fixer.

It records exact file and line evidence, keeps exclusions visible, and turns a
scan into the existing ambiguity record instead of a parallel report store.
"""
from __future__ import annotations

import json
from pathlib import Path

from barrot_agent.cognition import Disposition
from barrot_agent.cognition.repo_scan import (
    RULES,
    check_agent_instructions,
    scan_and_record,
    scan_repository,
    scan_text,
    scan_to_assessment,
)


def test_every_rule_category_is_covered_by_the_suite():
    covered = {
        "missing_information",
        "suppressed_uncertainty",
        "unhandled_edge_case",
        "conflicting_data",
        "contradictory_specification",
        "implicit_dependency",
        "uncertain_classification",
        "knowledge_gap",
        "duplicated_logic",
        "governance_gap",
    }
    assert {rule.category for rule in RULES} == covered


def test_scan_text_classifies_each_ambiguity_type():
    text = "\n".join(
        [
            "TODO: finish the parser",
            "this is a placeholder path",
            "except:",
            "except Exception:",
            "we silently drop the record",
            "the fallback path is untested",
            "undefined behavior on empty input",
            "the two records disagree",
            "a contradictory specification",
            "this assumes the cache is warm",
            "the cause is unknown",
            "probably correct",
            "duplicated logic lives here",
            "requires explicit approval",
        ]
    )
    findings = scan_text("barrot_agent/example.py", text)
    categories = {finding.category for finding in findings}
    assert categories == {
        "missing_information",
        "suppressed_uncertainty",
        "unhandled_edge_case",
        "conflicting_data",
        "contradictory_specification",
        "implicit_dependency",
        "uncertain_classification",
        "knowledge_gap",
        "duplicated_logic",
        "governance_gap",
    }
    assert all(finding.path == "barrot_agent/example.py" for finding in findings)
    assert all(finding.line >= 1 for finding in findings)


def test_scan_text_is_deterministic():
    text = "TODO: later\nwe silently ignore it\n"
    assert scan_text("barrot_agent/x.py", text) == scan_text("barrot_agent/x.py", text)


def test_severity_rises_on_live_paths_and_falls_in_docs():
    live = scan_text("barrot_agent/trading/x.py", "we silently drop it")
    docs = scan_text("docs/x.md", "we silently drop it")
    assert live[0].severity == "high"
    assert docs[0].severity == "low"


def _make_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "src" / "__pycache__").mkdir(parents=True)
    (root / "src" / "a.py").write_text("TODO: later\n")
    (root / "src" / "__pycache__" / "cached.py").write_text("TODO: ignored\n")
    (root / "src" / "image.png").write_bytes(b"\x89PNG\r\n")
    (root / "src" / "huge.py").write_text("TODO: " + "x" * 400)
    (root / "NOTES.md").write_text("this is probably fine\n")
    return root


def test_scan_repository_records_exclusions_and_skips(tmp_path):
    root = _make_repo(tmp_path)
    report = scan_repository(root, roots=("src",), max_file_bytes=200)

    assert report.files_scanned == 2
    assert report.files_skipped == 2
    assert "dir:src/__pycache__" in report.exclusions
    assert "suffix:.png" in report.exclusions
    assert "oversize" in report.exclusions
    assert all("__pycache__" not in finding.path for finding in report.findings)
    assert report.counts_by_category()["missing_information"] >= 1
    assert report.counts_by_category()["uncertain_classification"] >= 1


def test_scan_report_ranks_the_noisiest_files(tmp_path):
    root = _make_repo(tmp_path)
    report = scan_repository(root, roots=("src",), max_file_bytes=200)
    ranked = report.top_files(limit=2)
    assert ranked
    assert ranked[0][1] >= ranked[-1][1]
    payload = report.to_dict(include_findings=False)
    assert "findings" not in payload
    assert payload["findings_total"] == len(report.findings)
    assert payload["signature"] == report.signature()
    assert payload["patterns"]


def test_scan_signature_is_stable_and_changes_with_a_new_finding(tmp_path):
    root = _make_repo(tmp_path)
    first = scan_repository(root, roots=("src",), max_file_bytes=200)
    second = scan_repository(root, roots=("src",), max_file_bytes=200)
    assert first.signature() == second.signature()

    (root / "src" / "b.py").write_text("TODO: a new unfinished path\n")
    third = scan_repository(root, roots=("src",), max_file_bytes=200)
    assert third.signature() != first.signature()


def test_scan_patterns_group_recurring_rules(tmp_path):
    root = _make_repo(tmp_path)
    report = scan_repository(root, roots=("src",), max_file_bytes=200)
    patterns = report.patterns()
    assert patterns
    assert all(
        {"category", "rule", "count", "files", "examples"} <= set(pattern)
        for pattern in patterns
    )
    assert patterns[0]["count"] >= 1
    assert patterns[0]["examples"]


def test_scan_and_record_uses_the_existing_cycle_memory(tmp_path):
    root = _make_repo(tmp_path)
    cycle, report, assessment = scan_and_record(
        root, roots=("src",), max_file_bytes=200
    )
    assert cycle.state.claims
    assert assessment.provenance == "repo:ambiguity-scan"
    assert report.signature() in assessment.instruction
    recall = cycle.retrieve("ambiguity scan")
    assert recall["tokens"] > 0


def test_scan_becomes_the_existing_ambiguity_record(tmp_path):
    root = _make_repo(tmp_path)
    report = scan_repository(root, roots=("src",), max_file_bytes=200)
    assessment = scan_to_assessment(report)

    assert assessment.provenance == "repo:ambiguity-scan"
    assert assessment.missing
    assert all(item.source == "repo_scan" for item in assessment.missing)
    assert assessment.disposition is Disposition.SAFE_TO_PROCEED
    assert assessment.reversible_step
    assert "review" in assessment.reversible_step


def test_agent_instruction_mismatch_is_detected_not_edited(tmp_path):
    root = tmp_path / "repo"
    (root / ".opencode" / "agent").mkdir(parents=True)
    (root / "opencode.json").write_text(
        json.dumps({"mcp": {"servers": {"github": {}, "searxng": {}}}})
    )
    (root / "AGENTS.md").write_text("MCP servers: GitHub only.\n")
    (root / ".opencode" / "agent" / "barrot.md").write_text(
        "Use filesystem + github MCPs before guessing.\n"
    )

    checks = check_agent_instructions(root)
    pairs = {(check.path, check.code, check.detail) for check in checks}
    assert ("AGENTS.md", "mcp_server_not_documented", "searxng") in pairs
    assert (
        ".opencode/agent/barrot.md",
        "mcp_server_not_configured",
        "filesystem",
    ) in pairs


def test_agent_instructions_match_when_configuration_is_documented(tmp_path):
    root = tmp_path / "repo"
    (root / ".opencode" / "agent").mkdir(parents=True)
    (root / "opencode.json").write_text(
        json.dumps({"mcp": {"servers": {"github": {}, "searxng": {}}}})
    )
    (root / "AGENTS.md").write_text("MCP servers: github, searxng.\n")
    (root / ".opencode" / "agent" / "barrot.md").write_text(
        "Use github + searxng MCPs before guessing.\n"
    )
    assert check_agent_instructions(root) == ()


def test_agent_instruction_match_uses_the_mcp_line_not_the_whole_file(tmp_path):
    root = tmp_path / "repo"
    (root / ".opencode" / "agent").mkdir(parents=True)
    (root / "opencode.json").write_text(
        json.dumps({"mcp": {"servers": {"github": {}, "barrot": {}}}})
    )
    # "Barrot" appears everywhere, but not in the MCP line. The check must not
    # accept a passing mention as documentation of the server.
    (root / "AGENTS.md").write_text(
        "Barrot is the main agent.\nMCP servers: GitHub.\n"
    )
    (root / ".opencode" / "agent" / "barrot.md").write_text("No MCP line.\n")
    checks = check_agent_instructions(root)
    assert any(
        check.code == "mcp_server_not_documented" and check.detail == "barrot"
        for check in checks
    )


def test_unreadable_config_is_reported(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "opencode.json").write_text("{not json")
    checks = check_agent_instructions(root)
    assert len(checks) == 1
    assert checks[0].code == "unreadable_config"


def test_real_repository_scan_is_bounded_and_visible():
    report = scan_repository()
    assert report.files_scanned > 500
    assert report.findings
    assert any(item.startswith("dir:") for item in report.exclusions)
    assert report.counts_by_category()
