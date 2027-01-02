from __future__ import annotations

import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_dependency_audit_covers_every_pyproject_optional_extra() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = project.get("project", {}).get("optional-dependencies", {})
    assert {"integrations", "music"}.issubset(extras)

    workflow = (ROOT / ".github" / "workflows" / "dependency-audit.yml").read_text(
        encoding="utf-8"
    )
    assert 'project.get("project", {}).get("optional-dependencies", {})' in workflow
    assert "for name, dependencies in sorted(extras.items())" in workflow
    assert "pyproject-extras" in workflow
    assert 'pip-audit -r "$requirements_file" --strict' in workflow
    assert "PYPROJECT_OPTIONAL_EXTRAS" in workflow
    assert "steps.pyproject_optional_extras.outcome" in workflow


def test_bleach_constraint_uses_fixed_release_and_ignore_is_scoped() -> None:
    for manifest in (
        "requirements-integrations.txt",
        "legacy/requirements_legacy.txt",
        "pyproject.toml",
    ):
        content = (ROOT / manifest).read_text(encoding="utf-8")
        assert "bleach>=6.4.0" in content, manifest
        assert "bleach<6.3.0" not in content, manifest

    workflow = (ROOT / ".github" / "workflows" / "dependency-audit.yml").read_text(
        encoding="utf-8"
    )
    without_kaggle = (
        "pip-audit -r requirements.txt --strict",
        "pip-audit -r requirements-dev.txt --strict",
        "pip-audit -r hf_space/requirements.txt --strict",
        'pip-audit -r "$RUNNER_TEMP/pyproject-requirements.txt" --strict',
    )
    for command in without_kaggle:
        line = next(line for line in workflow.splitlines() if command in line)
        assert "GHSA-g75f-g53v-794x" not in line, command
    for command in (
        "pip-audit -r requirements-integrations.txt --strict",
        "pip-audit -r legacy/requirements_legacy.txt --strict",
    ):
        line = next(line for line in workflow.splitlines() if command in line)
        assert "--ignore-vuln GHSA-g75f-g53v-794x" in line, command
    assert "grep -qE '^[[:space:]]*kaggle" in workflow
