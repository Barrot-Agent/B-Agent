"""Tests for the read-only system snapshot.

The snapshot is evidence for an independent reviewer, so the tests focus on the
properties that make it trustworthy: it is deterministic, it never emits a
secret value or a host path, and its entry-point ordering is derived from code
structure rather than a text search that a constant or an import can defeat.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import system_snapshot as snapshot


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_snapshot_is_deterministic_on_a_static_tree(tmp_path: Path) -> None:
    _write(tmp_path / "app.py", "print('hello')\n")
    _write(tmp_path / "tests" / "test_app.py", "def test_one():\n    assert True\n")
    _write(tmp_path / "opencode.json", '{"default_agent": "barrot"}')

    first = snapshot.collect_snapshot(tmp_path, deterministic=True)
    second = snapshot.collect_snapshot(tmp_path, deterministic=True)

    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["generated_at"] is None
    assert first["deterministic"] is True
    assert first["format"] == snapshot.FORMAT_ID


def test_snapshot_omits_absolute_host_paths(tmp_path: Path) -> None:
    _write(tmp_path / "app.py", "print('hello')\n")
    payload = snapshot.collect_snapshot(tmp_path, deterministic=True)
    rendered = json.dumps(payload) + snapshot.render_markdown(payload)

    assert str(tmp_path) not in rendered


def test_redaction_removes_environment_values() -> None:
    marker = "credential-value-9f3a2b7c"
    text = f"token is {marker} and nothing else"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GITHUB_MCP_TOKEN", marker)
        assert marker not in snapshot.redact_secrets(text)
        assert "[REDACTED:GITHUB_MCP_TOKEN]" in snapshot.redact_secrets(text)


def test_redaction_removes_credential_shapes() -> None:
    cases = [
        "ghp_" + "a" * 30,
        "sk-" + "b" * 30,
        "xoxb-" + "1" * 20,
        "AKIA" + "A" * 16,
        "Authorization: Bearer " + "c" * 24,
    ]
    for value in cases:
        assert value not in snapshot.redact_secrets(f"value={value}"), value


def test_redaction_does_not_mangle_ordinary_branch_names() -> None:
    branch = "feat/task-019-base-origin-main"
    assert snapshot.redact_secrets(branch) == branch


def test_entrypoint_ordering_ignores_module_level_constants(tmp_path: Path) -> None:
    _write(
        tmp_path / "scripts" / "ask_barrot.py",
        "\n".join(
            [
                "import requests",
                'GROQ_ENDPOINT = "https://example.invalid/v1"',
                "",
                "def main():",
                "    admission = admit(question)",
                "    return requests.post(GROQ_ENDPOINT)",
                "",
            ]
        ),
    )

    found = snapshot.collect_entrypoints(tmp_path)
    item = next(entry for entry in found if entry["path"] == "scripts/ask_barrot.py")

    assert item["admits"] is True
    assert item["admit_function"] == "main"
    assert item["admission_before_external"] is True
    assert item["external_calls_before_admission"] == []


def test_entrypoint_ordering_detects_a_constructor_before_admission(
    tmp_path: Path,
) -> None:
    _write(
        tmp_path / "b_agent.py",
        "\n".join(
            [
                "def main():",
                "    repo = GitHubRepo(token, name)",
                "    admission = admit(request)",
                "    llm = build_llm(provider, model)",
                "",
            ]
        ),
    )

    item = next(
        entry for entry in snapshot.collect_entrypoints(tmp_path)
        if entry["path"] == "b_agent.py"
    )

    assert item["admission_before_external"] is False
    assert [call["call"] for call in item["external_calls_before_admission"]] == [
        "GitHubRepo"
    ]


def test_entrypoint_ordering_follows_one_local_helper_level(tmp_path: Path) -> None:
    _write(
        tmp_path / "scripts" / "barrot_agent.py",
        "\n".join(
            [
                "import subprocess",
                "",
                "def configure_git():",
                '    subprocess.run(["git", "status"])',
                "",
                "def main():",
                "    admission = admit(request)",
                "    configure_git()",
                "",
            ]
        ),
    )

    item = next(
        entry for entry in snapshot.collect_entrypoints(tmp_path)
        if entry["path"] == "scripts/barrot_agent.py"
    )

    assert item["admission_before_external"] is True
    assert [call["call"] for call in item["external_calls_in_function"]] == [
        "configure_git"
    ]


def test_quarantine_detection_is_precise(tmp_path: Path) -> None:
    _write(
        tmp_path / ".github" / "workflows" / "quarantined.yml",
        "name: Disabled engine\njobs:\n  off:\n    if: ${{ false }}\n    runs-on: ubuntu-latest\n",
    )
    _write(
        tmp_path / ".github" / "workflows" / "ci.yml",
        "name: CI\njobs:\n  build:\n    if: success()\n    runs-on: ubuntu-latest\n",
    )

    workflows = snapshot.collect_workflows(tmp_path)

    assert workflows["quarantined"] == ["quarantined.yml"]
    assert set(workflows["active"]) == {"quarantined.yml", "ci.yml"}


def test_markdown_renders_the_evidence_sections(tmp_path: Path) -> None:
    _write(tmp_path / "app.py", "print('hello')\n")
    payload = snapshot.collect_snapshot(tmp_path, deterministic=True)
    rendered = snapshot.render_markdown(payload)

    for heading in (
        "# Barrot system snapshot",
        "## Repository",
        "## Inbound transmutation",
        "## Entry points",
        "## Capability audit",
        "## MCP servers",
        "## Credential presence (names only)",
        "## Limitations",
    ):
        assert heading in rendered


def test_cli_writes_output_file(tmp_path: Path) -> None:
    _write(tmp_path / "app.py", "print('hello')\n")
    output = tmp_path / "snapshot.json"

    code = snapshot.main(
        [
            "--root",
            str(tmp_path),
            "--deterministic",
            "--format",
            "json",
            "--output",
            str(output),
        ]
    )

    assert code == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["format"] == snapshot.FORMAT_ID
    assert payload["deterministic"] is True


def test_secret_presence_reports_only_names() -> None:
    presence = snapshot.collect_secret_presence()
    assert set(presence) == set(snapshot.SECRET_ENV_NAMES)
    assert set(presence.values()) <= {"set", "unset"}
