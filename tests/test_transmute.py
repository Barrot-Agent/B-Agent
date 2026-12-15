"""Contract tests for the non-destructive transmutation evaluator.

The two properties that matter most here:

* evaluation never touches the live workspace; and
* no variant is ever deleted, whether it wins, loses, or fails to compile.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts"))
import transmute  # noqa: E402

SCRIPT = REPOSITORY_ROOT / "scripts" / "transmute.py"


def _project(tmp_path: Path) -> dict[str, Path]:
    """A tiny project where the baseline fails and the candidate passes."""
    target = tmp_path / "mod.py"
    variant = tmp_path / "candidate.py"
    broken = tmp_path / "broken.py"
    test_file = tmp_path / "test_mod.py"
    log_path = tmp_path / "transmute_log.json"

    target.write_text("VALUE = 'baseline'\n", encoding="utf-8")
    variant.write_text("VALUE = 'candidate'\n", encoding="utf-8")
    broken.write_text("def broken(:\n", encoding="utf-8")
    test_file.write_text(
        "from mod import VALUE\n\n\ndef test_value():\n    assert VALUE == 'candidate'\n",
        encoding="utf-8",
    )
    return {
        "target": target,
        "variant": variant,
        "broken": broken,
        "test": test_file,
        "log": log_path,
    }


def _bytes(*paths: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in paths}


def test_dry_run_reports_a_winner_without_touching_the_workspace(tmp_path: Path) -> None:
    project = _project(tmp_path)
    before = _bytes(project["target"], project["variant"], project["test"])

    run = transmute.transmute(
        target=project["target"],
        variants=[project["variant"]],
        tests=[project["test"]],
        runner="pytest",
        log_path=project["log"],
        cwd=tmp_path,
    )

    assert run["mode"] == "dry-run"
    assert run["winner"] == "candidate.py"
    assert run["nominated"] is True
    assert run["applied"] is False
    assert _bytes(*before) == before  # every input byte-identical
    assert project["variant"].is_file()

    logged = json.loads(project["log"].read_text(encoding="utf-8"))
    assert logged[-1]["mode"] == "dry-run"
    assert logged[-1]["losers_deleted"] == []
    assert logged[-1]["isolated_copies"] == 2


def test_losing_variant_is_archived_not_deleted(tmp_path: Path) -> None:
    project = _project(tmp_path)
    before = project["variant"].read_bytes()

    run = transmute.transmute(
        target=project["target"],
        variants=[project["variant"]],
        tests=[project["test"]],
        runner="pytest",
        log_path=project["log"],
        cwd=tmp_path,
        keep_losers=False,  # deletion is requested and must still be refused
    )

    # The loser here is the baseline, which has no file; the variant won, so
    # assert the request itself was refused and recorded rather than honoured.
    assert run["losers_deleted"] == []
    assert run["keep_losers_requested"] is False
    assert any("deletion is not supported" in item for item in run["warnings"])
    assert project["variant"].read_bytes() == before
    assert project["variant"].is_file()


def test_a_variant_that_fails_to_compile_is_kept_and_never_wins(tmp_path: Path) -> None:
    project = _project(tmp_path)
    broken_bytes = project["broken"].read_bytes()

    run = transmute.transmute(
        target=project["target"],
        variants=[project["broken"]],
        tests=[project["test"]],
        runner="pytest",
        log_path=project["log"],
        cwd=tmp_path,
    )

    record = next(item for item in run["candidates"] if item["name"] == "broken.py")
    assert record["compile_ok"] is False
    assert record["score"] is None
    # With no scoreable variant the baseline stands.
    assert run["winner"] == "baseline"
    assert run["applied"] is False
    # The broken candidate still exists, byte-identical.
    assert project["broken"].read_bytes() == broken_bytes
    assert any(item["name"] == "broken.py" for item in run["losers_archived"])


def test_missing_variant_is_recorded_rather_than_fatal(tmp_path: Path) -> None:
    project = _project(tmp_path)
    run = transmute.transmute(
        target=project["target"],
        variants=[tmp_path / "does-not-exist.py"],
        tests=[project["test"]],
        runner="pytest",
        log_path=project["log"],
        cwd=tmp_path,
    )
    record = next(item for item in run["candidates"] if item["name"].startswith("does-not-exist"))
    assert "error" in record
    assert run["winner"] == "baseline"


def test_target_outside_the_evaluated_tree_is_refused(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    project = _project(project_dir)
    outside = tmp_path / "outside.py"
    outside.write_text("VALUE = 1\n", encoding="utf-8")

    with pytest.raises(transmute.IsolationError, match="outside"):
        transmute.transmute(
            target=outside,
            variants=[project["variant"]],
            tests=[project["test"]],
            runner="none",
            log_path=project["log"],
            cwd=project_dir,
        )


def test_copy_size_limit_refuses_instead_of_copying(tmp_path: Path) -> None:
    project = _project(tmp_path)
    before = project["target"].read_bytes()

    with pytest.raises(transmute.IsolationError, match="refusing to evaluate"):
        transmute.transmute(
            target=project["target"],
            variants=[project["variant"]],
            tests=[project["test"]],
            runner="none",
            log_path=project["log"],
            cwd=tmp_path,
            max_copy_bytes=1,
        )
    assert project["target"].read_bytes() == before


def test_no_variants_is_an_error_not_a_silent_keep(tmp_path: Path) -> None:
    project = _project(tmp_path)
    with pytest.raises(ValueError, match="never settle for the first version"):
        transmute.transmute(
            target=project["target"],
            variants=[],
            tests=[project["test"]],
            runner="pytest",
            log_path=project["log"],
            cwd=tmp_path,
            interactive=False,
        )


def test_cli_dry_run_exits_zero_and_leaves_files_alone(tmp_path: Path) -> None:
    project = _project(tmp_path)
    before = _bytes(project["target"], project["variant"])

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(project["target"]),
            "--variant",
            str(project["variant"]),
            "--tests",
            str(project["test"]),
            "--runner",
            "pytest",
            "--log",
            str(project["log"]),
            "--cwd",
            str(tmp_path),
        ],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )

    assert result.returncode == 0, result.stderr
    assert "mode     : dry-run" in result.stdout
    assert "NOMINATED" in result.stdout
    assert _bytes(*before) == before


def test_cli_rejects_a_non_tty_without_variants(tmp_path: Path) -> None:
    project = _project(tmp_path)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(project["target"])],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
        timeout=60,
    )
    assert result.returncode != 0
    assert "interactive prompt impossible" in result.stderr
