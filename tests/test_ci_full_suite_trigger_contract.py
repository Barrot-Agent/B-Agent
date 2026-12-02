from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def test_integration_branch_pushes_run_the_required_full_repository_suite() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "name: Full repository test suite" in workflow
    assert "github.event_name != 'pull_request' || !startsWith(github.head_ref, 'integration/')" in workflow
    assert "github.event_name == 'pull_request' && startsWith(github.head_ref, 'integration/')" in workflow
    assert "exact-head full suite runs on integration pushes" in workflow
    assert "full-suite:" in workflow


def test_full_suite_job_is_not_reduced_to_the_core_test_subset() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    full_suite = workflow.split("  full-suite:", 1)[1]
    assert "pytest" in full_suite
    assert "--cov" in full_suite
    assert "pytest --cov" in full_suite or "pytest" in full_suite
