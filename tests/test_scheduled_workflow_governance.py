from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def _read(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def test_automatic_pr_merging_is_quarantined() -> None:
    content = _read("barrot-pr-automerge.yml").lower()
    assert "workflow_dispatch:" in content
    assert "permissions: {}" in content
    assert "if: ${{ false }}" in content
    assert "schedule:" not in content
    assert "secrets." not in content
    assert "gh pr merge" not in content
    assert "contents: write" not in content
    assert "pull-requests: write" not in content


def test_scheduled_discovery_is_read_only_and_artifact_backed() -> None:
    content = _read("continuous-discovery-flywheel.yml")
    assert "schedule:" in content
    assert "contents: read" in content
    assert "contents: write" not in content
    assert "persist-credentials: false" in content
    assert "git push" not in content.lower()
    assert "git commit" not in content.lower()
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in content
    assert "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0" in content
    assert "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in content
    assert "retention-days: 90" in content
    assert "science/discovery-state" in content


def test_no_scheduled_workflow_can_write_or_merge() -> None:
    for path in WORKFLOWS.glob("*.yml"):
        content = path.read_text(encoding="utf-8")
        if not re.search(r"^\\s{2}schedule:", content, flags=re.MULTILINE):
            continue
        assert not re.search(
            r"^\\s+(?:contents|actions|issues|pull-requests):\\s*write\\b",
            content,
            flags=re.MULTILINE,
        ), path.name
        assert "git push" not in content.lower(), path.name
        assert "gh pr merge" not in content.lower(), path.name
