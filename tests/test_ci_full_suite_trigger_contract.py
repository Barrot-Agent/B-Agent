from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def test_integration_branch_pushes_run_the_required_full_repository_suite() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "'Full repository test suite (integration push is authoritative)'" in workflow
    assert "'Full repository test suite'" in workflow
    assert "github.event_name != 'pull_request' || !startsWith(github.head_ref, 'integration/')" in workflow
    assert "github.event_name == 'pull_request' && startsWith(github.head_ref, 'integration/')" in workflow
    assert "exact-head full suite runs on integration pushes" in workflow


def test_full_suite_job_is_not_reduced_to_the_core_test_subset() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    full_suite = workflow.split("  full-suite:", 1)[1]
    assert "git ls-files" in full_suite
    assert "python -m pytest" in full_suite
    assert "--cov-fail-under=62" in full_suite
    assert "Enforce mission-critical package coverage floors" in full_suite
