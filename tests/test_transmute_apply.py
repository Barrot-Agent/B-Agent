"""Apply-path tests: writing a winner is explicit, checked, and reversible.

A dry run reports; only ``apply=True`` writes. Applying requires a clean
checkpoint for the target file, backs up the pre-image, and verifies the write
against the winning candidate's hash.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts"))
import transmute  # noqa: E402


def _project(tmp_path: Path) -> dict[str, Path]:
    target = tmp_path / "mod.py"
    variant = tmp_path / "candidate.py"
    test_file = tmp_path / "test_mod.py"
    log_path = tmp_path / "transmute_log.json"

    target.write_text("VALUE = 'baseline'\n", encoding="utf-8")
    variant.write_text("VALUE = 'candidate'\n", encoding="utf-8")
    test_file.write_text(
        "from mod import VALUE\n\n\ndef test_value():\n    assert VALUE == 'candidate'\n",
        encoding="utf-8",
    )
    return {"target": target, "variant": variant, "test": test_file, "log": log_path}


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _git_repo(tmp_path: Path) -> None:
    assert shutil.which("git"), "git is required for this test"
    assert _git("init", "-q", cwd=tmp_path).returncode == 0
    assert _git("add", "mod.py", cwd=tmp_path).returncode == 0
    commit = _git(
        "-c",
        "user.name=Barrot Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-q",
        "-m",
        "checkpoint",
        cwd=tmp_path,
    )
    assert commit.returncode == 0, commit.stderr


def test_apply_writes_the_winner_and_preserves_the_pre_image(tmp_path: Path) -> None:
    project = _project(tmp_path)
    baseline = project["target"].read_bytes()
    candidate = project["variant"].read_bytes()

    run = transmute.transmute(
        target=project["target"],
        variants=[project["variant"]],
        tests=[project["test"]],
        runner="pytest",
        log_path=project["log"],
        cwd=tmp_path,
        apply=True,
    )

    assert run["mode"] == "applied"
    assert run["applied"] is True
    assert project["target"].read_bytes() == candidate
    assert run["post_image_sha256"] == transmute._sha256_bytes(candidate)
    assert run["pre_image_sha256"] == transmute._sha256_bytes(baseline)

    backups = list((project["log"].parent / "transmute_losers").rglob("pre-image-mod.py"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == baseline

    # The winning variant is a source, not a temporary: it must still exist.
    assert project["variant"].read_bytes() == candidate


def test_apply_refuses_a_dirty_target_without_allow_dirty(tmp_path: Path) -> None:
    project = _project(tmp_path)
    _git_repo(tmp_path)
    project["target"].write_text("VALUE = 'uncommitted edit'\n", encoding="utf-8")
    dirty_bytes = project["target"].read_bytes()

    with pytest.raises(RuntimeError, match="uncommitted changes"):
        transmute.transmute(
            target=project["target"],
            variants=[project["variant"]],
            tests=[project["test"]],
            runner="pytest",
            log_path=project["log"],
            cwd=tmp_path,
            apply=True,
        )
    assert project["target"].read_bytes() == dirty_bytes


def test_allow_dirty_permits_the_write(tmp_path: Path) -> None:
    project = _project(tmp_path)
    _git_repo(tmp_path)
    project["target"].write_text("VALUE = 'uncommitted edit'\n", encoding="utf-8")

    run = transmute.transmute(
        target=project["target"],
        variants=[project["variant"]],
        tests=[project["test"]],
        runner="pytest",
        log_path=project["log"],
        cwd=tmp_path,
        apply=True,
        allow_dirty=True,
    )
    assert run["applied"] is True
    assert "candidate" in project["target"].read_text(encoding="utf-8")


def test_apply_does_nothing_when_the_baseline_wins(tmp_path: Path) -> None:
    project = _project(tmp_path)
    project["variant"].write_text("def broken(:\n", encoding="utf-8")
    baseline = project["target"].read_bytes()

    run = transmute.transmute(
        target=project["target"],
        variants=[project["variant"]],
        tests=[project["test"]],
        runner="pytest",
        log_path=project["log"],
        cwd=tmp_path,
        apply=True,
    )
    assert run["winner"] == "baseline"
    assert run["applied"] is False
    assert run["mode"] == "dry-run"
    assert project["target"].read_bytes() == baseline


def test_apply_is_recorded_in_the_log(tmp_path: Path) -> None:
    project = _project(tmp_path)
    transmute.transmute(
        target=project["target"],
        variants=[project["variant"]],
        tests=[project["test"]],
        runner="pytest",
        log_path=project["log"],
        cwd=tmp_path,
        apply=True,
    )
    entry = json.loads(project["log"].read_text(encoding="utf-8"))[-1]
    assert entry["mode"] == "applied"
    assert entry["applied"] is True
    assert entry["losers_deleted"] == []
    assert entry["excluded"]
    assert entry["pre_image_sha256"] != entry["post_image_sha256"]
