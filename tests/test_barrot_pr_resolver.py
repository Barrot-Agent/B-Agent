from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("barrot_pr_resolver", ROOT / "scripts" / "barrot_pr_resolver.py")
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


def test_resolver_allows_only_python_source_and_tests():
    assert MODULE.safe_path("barrot_agent/core/example.py")
    assert MODULE.safe_path("tests/test_example.py")
    assert not MODULE.safe_path(".github/workflows/ci.yml")
    assert not MODULE.safe_path("scripts/deploy.py")
    assert not MODULE.safe_path("pyproject.toml")
    assert not MODULE.safe_path("../secrets.py")
    assert not MODULE.safe_path("barrot_agent/../outside.py")
    assert not MODULE.safe_path("barrot_agent/.hidden.py")


def test_resolver_rejects_hidden_and_vendor_paths():
    assert not MODULE.safe_path("barrot_agent/.github/leak.py")
    assert not MODULE.safe_path("barrot_agent/vendor/copied.py")


def test_resolver_limits_are_bounded():
    assert MODULE.MAX_FILES == 8
    assert MODULE.MAX_DIFF_CHARS == 48000
    assert MODULE.MAX_FILE_CHARS == 30000


def test_resolver_batches_large_file_sets_without_exceeding_limits():
    files = [
        {"path": f"barrot_agent/module_{i}.py", "content": "x" * 100,
         "patch": "p" * 9000, "sha": str(i), "status": "modified"}
        for i in range(12)
    ]
    batches, oversized = MODULE.build_batches(files)
    assert not oversized
    assert len(batches) == 3
    assert [len(batch["files"]) for batch in batches] == [5, 5, 2]
    assert all(len(batch["diff"]) <= MODULE.MAX_DIFF_CHARS for batch in batches)


def test_resolver_isolates_a_single_oversized_patch_and_continues():
    files = [
        {"path": "barrot_agent/too_large.py", "content": "x",
         "patch": "p" * (MODULE.MAX_DIFF_CHARS + 1)},
        {"path": "barrot_agent/valid.py", "content": "ok",
         "patch": "@@ -1 +1 @@\\n-ok\\n+fine"},
    ]
    batches, oversized = MODULE.build_batches(files)
    assert oversized == ["barrot_agent/too_large.py"]
    assert len(batches) == 1
    assert [item["path"] for item in batches[0]["files"]] == ["barrot_agent/valid.py"]


def test_resolver_batches_by_character_budget():
    files = [
        {"path": f"barrot_agent/chunk_{i}.py", "content": "x",
         "patch": "p" * 24000}
        for i in range(3)
    ]
    batches, oversized = MODULE.build_batches(files)
    assert not oversized
    assert len(batches) == 3
    assert all(len(batch["diff"]) <= MODULE.MAX_DIFF_CHARS for batch in batches)


def test_pr_resolver_workflow_uses_safe_pull_request_event_and_pinned_actions():
    workflow = (ROOT / ".github" / "workflows" / "barrot-pr-resolver.yml").read_text()
    lowered = workflow.lower()
    assert "pull_request:" in lowered
    assert "pull_request_target:" not in lowered
    assert "persist-credentials: false" in lowered
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in lowered
    assert "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in lowered
    assert "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333" in lowered
    assert "contents: write" in lowered
    assert "groq_api_key" in lowered
    assert "fork" not in lowered or "head.repo.full_name == github.repository" in lowered
    assert "pull-requests: write" in lowered
    assert "gh pr merge" not in lowered
    assert "pull_request_target" not in lowered


@pytest.mark.parametrize("status", [401, 403])
def test_propose_fails_closed_when_optional_provider_is_unavailable(monkeypatch, tmp_path, status):
    state = tmp_path / ".barrot-pr"
    batches = [{
        "files": [{"path": "barrot_agent/core/example.py", "content": "value = 1\n"}],
        "diff": "FILE: barrot_agent/core/example.py\n+value = 1",
    }]
    monkeypatch.setattr(MODULE, "STATE", state)
    monkeypatch.setattr(
        MODULE,
        "get_context",
        lambda: (batches, 1, "head-sha", [], []),
    )

    def unavailable_provider(*args, **kwargs):
        raise MODULE.ResolverError(f"Groq API HTTP {status}")

    monkeypatch.setattr(MODULE, "groq_proposal", unavailable_provider)

    MODULE.propose()

    proposal = json.loads((state / "proposal.json").read_text(encoding="utf-8"))
    assert proposal["changes"] == []
    assert proposal["head_sha"] == "head-sha"
    assert "Optional Groq proposal service unavailable" in proposal["summary"]
    assert f"Groq API HTTP {status}" in proposal["summary"]
    assert "no model-generated edits were applied" in proposal["summary"]


def test_propose_still_fails_on_non_authentication_provider_errors(monkeypatch, tmp_path):
    state = tmp_path / ".barrot-pr"
    batches = [{
        "files": [{"path": "barrot_agent/core/example.py", "content": "value = 1\n"}],
        "diff": "FILE: barrot_agent/core/example.py\n+value = 1",
    }]
    monkeypatch.setattr(MODULE, "STATE", state)
    monkeypatch.setattr(
        MODULE,
        "get_context",
        lambda: (batches, 1, "head-sha", [], []),
    )

    def rate_limited_provider(*args, **kwargs):
        raise MODULE.ResolverError("Groq API HTTP 429")

    monkeypatch.setattr(MODULE, "groq_proposal", rate_limited_provider)

    with pytest.raises(MODULE.ResolverError, match="HTTP 429"):
        MODULE.propose()


def test_validate_accepts_fail_closed_no_change_proposal(monkeypatch, tmp_path):
    state = tmp_path / ".barrot-pr"
    state.mkdir()
    monkeypatch.setattr(MODULE, "STATE", state)
    monkeypatch.setenv("EXPECTED_HEAD_SHA", "head-sha")
    (state / "proposal.json").write_text(
        json.dumps({
            "head_sha": "head-sha",
            "pr_number": 1,
            "eligible_paths": [],
            "reviewed_paths": [],
            "skipped_oversized_paths": [],
            "summary": "Optional Groq proposal service unavailable (Groq API HTTP 403).",
            "changes": [],
        }),
        encoding="utf-8",
    )

    MODULE.validate()

    validated = json.loads((state / "validated.json").read_text(encoding="utf-8"))
    assert validated["changes"] == []
    assert validated["head_sha"] == "head-sha"


def test_pr_resolver_validation_discovers_same_active_tests_as_ci():
    resolver = (ROOT / ".github" / "workflows" / "barrot-pr-resolver.yml").read_text()
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    validate = resolver.split("  validate-repair:", 1)[1].split("  apply-repair:", 1)[0]
    expected_excludes = "^[.]barrot/disabled_tests/|^archive/quarantined/|^tests/fixtures/|^scripts/"
    assert expected_excludes in validate
    assert expected_excludes in ci


def test_pr_resolver_workflow_separates_untrusted_test_and_write_jobs():
    workflow = (ROOT / ".github" / "workflows" / "barrot-pr-resolver.yml").read_text()
    validate = workflow.split("  validate-repair:", 1)[1].split("  apply-repair:", 1)[0]
    apply = workflow.split("  apply-repair:", 1)[1]
    assert "persist-credentials: false" in validate
    assert "contents: write" not in validate
    assert "GROQ_API_KEY" not in validate
    assert "contents: write" in apply
    assert "issues: write" in apply
    assert "GROQ_API_KEY" not in apply
    assert "actions/checkout" in apply
    assert "base.sha" in apply
    assert "head.sha" in apply
