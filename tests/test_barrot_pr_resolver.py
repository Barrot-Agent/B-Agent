from __future__ import annotations

import importlib.util
from pathlib import Path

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
