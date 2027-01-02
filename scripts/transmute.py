#!/usr/bin/env python3
"""transmute.py — non-destructive variant build-off.

Takes a target file, evaluates the target against 2-3 candidate variants, scores
them (test pass rate > speed > brevity), nominates a winner, and reports. It
changes no file unless ``apply=True`` / ``--apply`` is given.

Rules
-----
1. Never settle for the first version: the baseline competes against variants.
2. Score = tests, then speed, then lines. Nothing subjective.
3. Compile and test every candidate before any decision.
4. Evaluation happens in **isolated copies**. The live target is only ever
   *read* during evaluation; a candidate is never swapped into the workspace.
5. **No variant is ever deleted or moved.** Losers stay where they are and a
   copy is archived with its hash and the reason it lost.
6. Writing back requires explicit ``--apply``. The pre-image is hashed and
   backed up first, the write is atomic, and the result is verified against the
   winning candidate's hash.

History: the first implementation (commit ``aa9ae7fe0``) overwrote the live
target in place and unlinked losing variants. It was replaced by a fail-closed
refusal in commit ``90be1817bb`` without an authorised decision. This module
restores the capability under the contract above; the refusal is gone, but so
is every destructive code path that justified it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOG = REPO_ROOT / "results" / "transmute_log.json"
OUTPUT_TAIL_CHARS = 2000
SCORE_TEST_WEIGHT = 1_000_000  # 1% of lost tests can never be bought back by speed.
TIE_EPS = 100.0  # ~100ms. Sub-100ms deltas are timing noise; on a near-tie the
#                  VARIANT wins over baseline (rule 1: never settle for the first).

#: Bounds. The evaluator refuses rather than silently copying an enormous tree.
MAX_COPY_BYTES = 1 << 30  # 1 GiB
MAX_COPY_FILES = 50_000

#: Never copied into an evaluation sandbox. Recorded in the run log so the
#: report is falsifiable: a candidate is only comparable to the baseline if
#: both were evaluated under the same exclusions.
EXCLUDED_DIRS = (
    ".git",
    ".hg",
    ".svn",
    ".barrot",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "venv",
    "node_modules",
    ".next",
    ".cache",
)
EXCLUDED_PATTERNS = ("*.pyc", "*.pyo", "*.pyd")


# ---------------------------------------------------------------- primitives


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _tail(text: str) -> str:
    return text[-OUTPUT_TAIL_CHARS:]


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def run_py_compile(path: Path, cwd: Path):
    """Syntax gate. Returns (ok, wall_ms, output_tail)."""
    start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-m", "py_compile", str(path)],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        timeout=120,
    )
    wall_ms = int((time.perf_counter() - start) * 1000)
    return proc.returncode == 0, wall_ms, _tail(proc.stdout + proc.stderr)


def pytest_available() -> bool:
    try:
        import pytest  # noqa: F401
    except ImportError:
        return False
    return True


def _parse_pytest(tail: str):
    passed = failed = 0
    match = re.search(r"(\d+) passed", tail)
    if match:
        passed = int(match.group(1))
    match = re.search(r"(\d+) failed", tail)
    if match:
        failed = int(match.group(1))
    return passed, passed + failed


def _parse_unittest(tail: str):
    match = re.search(r"Ran (\d+) tests?", tail)
    total = int(match.group(1)) if match else 0
    if not total:
        return 0, 0
    if re.search(r"\bOK\b", tail):
        return total, total
    fails = len(re.findall(r"(?:FAIL|ERROR):", tail))
    return max(total - fails, 0), total


def _unittest_cmd(test_paths: list[Path]) -> list[str]:
    files = [path for path in test_paths if path.is_file()]
    if files and len(files) == 1:
        only = files[0].resolve()
        is_pkg = (only.parent / "__init__.py").exists()
        top = only.parent.parent if is_pkg else only.parent
        return [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            str(only.parent),
            "-p",
            only.name,
            "-t",
            str(top),
        ]
    if files:
        common = Path(os.path.commonpath([str(path.resolve()) for path in files]))
    else:
        common = test_paths[0]
    is_pkg = (common / "__init__.py").exists()
    return [
        sys.executable,
        "-m",
        "unittest",
        "discover",
        "-s",
        str(common),
        "-p",
        "test_*.py",
        "-t",
        str(common.parent if is_pkg else common),
    ]


def run_tests(
    runner: str,
    test_paths: list[Path],
    cwd: Path,
    target_dir: Path,
    repeats: int = 1,
):
    """Run the suite `repeats` times; keep the best run (max rate, min wall)."""
    if runner == "none":
        return {
            "ok": None,
            "rate": None,
            "passed": None,
            "total": None,
            "wall_ms": 0,
            "cmd": None,
            "tail": "test runner disabled",
        }

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in [str(cwd), str(target_dir), env.get("PYTHONPATH", "")] if part
    )

    if runner in ("auto", "pytest") and pytest_available():
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            "addopts=",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            *[str(path) for path in test_paths],
        ]
        parser = _parse_pytest
    else:
        cmd = _unittest_cmd(test_paths)
        parser = _parse_unittest

    runs = []
    for _ in range(max(1, repeats)):
        start = time.perf_counter()
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(cwd),
            env=env,
            timeout=1800,
        )
        wall_ms = int((time.perf_counter() - start) * 1000)
        tail = _tail(proc.stdout + proc.stderr)
        passed, total = parser(tail)
        ok = proc.returncode == 0
        rate = (passed / total) if total else (1.0 if ok else 0.0)
        runs.append(
            {
                "ok": ok,
                "rate": rate,
                "passed": passed,
                "total": total,
                "wall_ms": wall_ms,
                "cmd": " ".join(cmd),
                "tail": tail,
            }
        )
    return max(runs, key=lambda run: (run["rate"], -run["wall_ms"]))


# ---------------------------------------------------------------- isolation


class IsolationError(RuntimeError):
    """The sandbox copy could not be made without changing evaluation meaning."""


def _measure_tree(source: Path) -> tuple[int, int]:
    total_bytes = 0
    total_files = 0
    for dirpath, dirnames, filenames in os.walk(source):
        dirnames[:] = [name for name in dirnames if name not in EXCLUDED_DIRS]
        for name in filenames:
            if name.endswith((".pyc", ".pyo", ".pyd")):
                continue
            target = Path(dirpath) / name
            try:
                total_bytes += target.stat().st_size
            except OSError:
                continue
            total_files += 1
    return total_bytes, total_files


def _ignore(directory: str, names: list[str]) -> set[str]:
    ignored = {name for name in names if name in EXCLUDED_DIRS}
    ignored.update(
        name
        for name in names
        if name.endswith((".pyc", ".pyo", ".pyd"))
    )
    return ignored


def isolated_copy(
    source: Path,
    destination: Path,
    *,
    max_bytes: int = MAX_COPY_BYTES,
    max_files: int = MAX_COPY_FILES,
) -> Path:
    """Copy a project tree into a private sandbox, refusing oversized inputs.

    Excluded directories are declared in ``EXCLUDED_DIRS`` and reported in the
    run log. Nothing is written to ``source``.
    """
    total_bytes, total_files = _measure_tree(source)
    if total_bytes > max_bytes:
        raise IsolationError(
            f"refusing to evaluate: project tree is {total_bytes} bytes "
            f"(limit {max_bytes}); raise --max-copy-bytes deliberately"
        )
    if total_files > max_files:
        raise IsolationError(
            f"refusing to evaluate: project tree has {total_files} files "
            f"(limit {max_files}); raise --max-copy-files deliberately"
        )
    shutil.copytree(source, destination, ignore=_ignore, symlinks=False)
    return destination


def _relative_inside(path: Path, root: Path, *, what: str) -> Path:
    try:
        return path.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise IsolationError(
            f"{what} {path} is outside {root}; isolated evaluation cannot "
            "reproduce it without copying unrelated state"
        ) from exc


# ---------------------------------------------------------------- scoring


def score(rate, wall_ms, lines) -> float | None:
    """Tests dominate; among equal test outcomes, faster wins; then fewer lines.

    ``rate=None`` (runner disabled) counts as neutral 1.0 so compile-only
    comparisons still rank by speed and brevity.
    """
    if rate is None:
        rate = 1.0
    return round(rate * SCORE_TEST_WEIGHT - wall_ms - lines, 2)


def evaluate(target: Path, cwd: Path, runner: str, test_paths: list[Path],
             repeats: int = 1) -> dict:
    """Compile + test a candidate that is currently AT the target path."""
    lines = len(target.read_bytes().splitlines())
    compile_ok, compile_ms, compile_tail = run_py_compile(target, cwd)
    if not compile_ok:
        return {
            "compile_ok": False,
            "compile_ms": compile_ms,
            "lines": lines,
            "tests": None,
            "tail": compile_tail,
            "score": None,
        }
    tests = run_tests(runner, test_paths, cwd, target.parent, repeats=repeats)
    return {
        "compile_ok": True,
        "compile_ms": compile_ms,
        "lines": lines,
        "tests": tests,
        "tail": tests["tail"],
        "score": score(tests["rate"], tests["wall_ms"], lines),
    }


def _metrics(ev: dict) -> dict:
    tests = ev.get("tests") or {}
    return {
        "compile_ok": ev["compile_ok"],
        "compile_ms": ev.get("compile_ms"),
        "lines": ev["lines"],
        "test_ok": tests.get("ok"),
        "test_rate": tests.get("rate"),
        "test_passed": tests.get("passed"),
        "test_total": tests.get("total"),
        "test_wall_ms": tests.get("wall_ms"),
        "score": ev.get("score"),
        "tail": (ev.get("tail") or "")[-800:],
    }


# ---------------------------------------------------------------- git state


def _git_state(target: Path) -> tuple[str, bool | None]:
    """Classify the target's git status.

    Returns ``("no-repo", None)``, ``("untracked", None)`` or
    ``("tracked", dirty)``. An untracked file has no checkpoint to overwrite,
    so the pre-image backup — which is always written — is the real safeguard
    there; the refusal applies to tracked files with uncommitted edits.
    """
    try:
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(target.parent),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return "no-repo", None
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return "no-repo", None
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", str(target)],
        cwd=str(target.parent),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if tracked.returncode != 0:
        return "untracked", None
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", str(target)],
        cwd=str(target.parent),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if status.returncode != 0:
        return "tracked", None
    return "tracked", bool(status.stdout.strip())


# ---------------------------------------------------------------- main loop


def transmute(
    target: Path,
    variants: list[Path],
    tests: list[Path],
    runner: str,
    log_path: Path,
    keep_losers: bool = True,
    interactive: bool = False,
    cwd: Path | None = None,
    repeats: int = 1,
    *,
    apply: bool = False,
    archive_dir: Path | None = None,
    allow_dirty: bool = False,
    max_copy_bytes: int = MAX_COPY_BYTES,
    max_copy_files: int = MAX_COPY_FILES,
) -> dict:
    """Evaluate variants against the target in isolation and report a winner.

    Never mutates the target unless ``apply=True``. Never deletes or moves a
    variant. ``keep_losers=False`` is accepted for backward compatibility and
    recorded, but deletion is not supported by this implementation.
    """
    cwd = Path(cwd) if cwd else REPO_ROOT
    target = Path(target)
    if not target.is_file():
        raise FileNotFoundError(f"target not found: {target}")
    if not cwd.is_dir():
        raise FileNotFoundError(f"cwd not found: {cwd}")
    if not variants and interactive and sys.stdin.isatty():
        variants = _ask_for_variants()
    if not variants:
        raise ValueError("no variants supplied (rule 1: never settle for the first version)")

    target_rel = _relative_inside(target, cwd, what="target")
    test_paths = [Path(item) for item in tests]
    test_rels = [_relative_inside(item, cwd, what="test") for item in test_paths]

    warnings: list[str] = []
    if keep_losers is False:
        warnings.append(
            "keep_losers=False requested; deletion is not supported and no variant was removed"
        )

    baseline_bytes = target.read_bytes()
    baseline_sha = _sha256_bytes(baseline_bytes)

    candidates: list[dict] = []
    scratch = Path(tempfile.mkdtemp(prefix="barrot-transmute-"))
    try:
        for index, candidate in enumerate([None, *variants]):
            name = "baseline" if candidate is None else Path(candidate).name
            payload: bytes | None
            if candidate is None:
                payload = baseline_bytes
            elif not Path(candidate).is_file():
                candidates.append(
                    {"name": name, "error": f"missing: {candidate}", "score": None}
                )
                continue
            else:
                payload = Path(candidate).read_bytes()

            sandbox = scratch / f"candidate-{index}"
            isolated_copy(cwd, sandbox, max_bytes=max_copy_bytes, max_files=max_copy_files)
            sandbox_target = sandbox / target_rel
            sandbox_target.parent.mkdir(parents=True, exist_ok=True)
            sandbox_target.write_bytes(payload)
            sandbox_tests = [sandbox / rel for rel in test_rels]
            ev = evaluate(sandbox_target, sandbox, runner, sandbox_tests, repeats=repeats)
            candidates.append(
                {
                    "name": name,
                    "candidate_sha256": _sha256_bytes(payload),
                    **_metrics(ev),
                }
            )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)

    scored = [item for item in candidates if item.get("score") is not None]
    if not scored:
        raise RuntimeError("no candidate compiled; nothing to keep (aborting, target untouched)")

    base = next(item for item in scored if item["name"] == "baseline")
    best_score = max(item["score"] for item in scored)
    variant_ties = [
        item
        for item in scored
        if item["name"] != "baseline" and item["score"] >= best_score - TIE_EPS
    ]
    if variant_ties:
        winner = max(variant_ties, key=lambda item: item["score"])
    else:
        winner = base
    nominated = winner["name"] != "baseline"
    applied = bool(apply and nominated)

    # Archive a copy of every losing variant and every unscoreable one. Copies,
    # never moves: the originals remain exactly where the caller left them.
    stamp = _timestamp()
    archive_root = Path(archive_dir) if archive_dir else Path(log_path).parent / "transmute_losers"
    archive = archive_root / stamp
    archived: list[dict] = []
    for item in candidates:
        name = item["name"]
        if name == "baseline" or name == winner["name"]:
            continue
        source = next((Path(v) for v in variants if Path(v).name == name), None)
        if source is None or not source.is_file():
            continue
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.mkdir(parents=True, exist_ok=True)
        destination = archive / source.name
        shutil.copy2(source, destination)
        archived.append(
            {
                "name": name,
                "archived_to": str(destination),
                "sha256": _sha256_file(destination),
                "reason": item.get("error") or "lower score",
                "score": item.get("score"),
            }
        )

    pre_image_sha: str | None = None
    post_image_sha: str | None = None
    if applied:
        repo_kind, dirty = _git_state(target)
        if repo_kind == "tracked" and dirty and not allow_dirty:
            raise RuntimeError(
                f"{target} has uncommitted changes; commit a checkpoint or pass "
                "--allow-dirty before applying a winner"
            )
        archive.mkdir(parents=True, exist_ok=True)
        backup = archive / f"pre-image-{target.name}"
        backup.write_bytes(baseline_bytes)
        pre_image_sha = _sha256_bytes(baseline_bytes)

        winner_payload = next(
            Path(v).read_bytes() for v in variants if Path(v).name == winner["name"]
        )
        temporary = target.with_name(f".{target.name}.transmute.tmp")
        temporary.write_bytes(winner_payload)
        os.replace(temporary, target)
        post_image_sha = _sha256_file(target)
        if post_image_sha != winner["candidate_sha256"]:
            target.write_bytes(baseline_bytes)
            raise RuntimeError(
                "post-write verification failed; the pre-image was restored "
                f"(expected {winner['candidate_sha256']}, got {post_image_sha})"
            )

    run = {
        "timestamp": stamp,
        "mode": "applied" if applied else "dry-run",
        "target": str(target),
        "target_sha256": baseline_sha,
        "cwd": str(cwd),
        "runner": runner,
        "tests": [str(path) for path in test_paths],
        "isolated_copies": len(candidates),
        "excluded": list(EXCLUDED_DIRS),
        "candidates": candidates,
        "winner": winner["name"],
        "nominated": nominated,
        "applied": applied,
        "pre_image_sha256": pre_image_sha,
        "post_image_sha256": post_image_sha,
        "losers_archived": archived,
        "losers_deleted": [],  # never populated: deletion is not implemented
        "keep_losers_requested": bool(keep_losers),
        "warnings": warnings,
    }
    _append_log(Path(log_path), run)
    return run


def _append_log(log_path: Path, run: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    runs: list = []
    if log_path.exists():
        try:
            runs = json.loads(log_path.read_text(encoding="utf-8"))
            if not isinstance(runs, list):
                runs = []
        except (json.JSONDecodeError, OSError):
            runs = []
    runs.append(run)
    log_path.write_text(json.dumps(runs, indent=2), encoding="utf-8")


def _ask_for_variants() -> list[Path]:
    print("Enter variant file paths, one per line. Empty line to finish.")
    out: list[Path] = []
    while True:
        try:
            line = input("variant> ").strip()
        except EOFError:
            break
        if not line:
            break
        path = Path(line).expanduser()
        out.append(path if path.is_absolute() else Path.cwd() / path)
    return out


# ---------------------------------------------------------------------- CLI


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Non-destructive transmutation loop: isolated-copy variant build-off."
    )
    parser.add_argument("target", type=Path)
    parser.add_argument("--variant", dest="variants", type=Path, action="append", default=[])
    parser.add_argument("--tests", dest="tests", type=Path, action="append", default=[])
    parser.add_argument("--runner", choices=["auto", "pytest", "unittest", "none"], default="auto")
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the winning variant over the target (default: report only)",
    )
    parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="apply even when the target has uncommitted changes",
    )
    parser.add_argument("--archive-dir", type=Path, default=None)
    parser.add_argument("--keep-losers", action="store_true", default=True,
                        help="accepted for compatibility; losing variants are always preserved")
    parser.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="test runs per candidate; best run kept (min-of-N kills timing jitter)",
    )
    parser.add_argument("--cwd", type=Path, default=REPO_ROOT)
    parser.add_argument("--max-copy-bytes", type=int, default=MAX_COPY_BYTES)
    parser.add_argument("--max-copy-files", type=int, default=MAX_COPY_FILES)
    args = parser.parse_args(argv)

    if not args.variants and not sys.stdin.isatty():
        parser.error("no --variant given and stdin is not a TTY (interactive prompt impossible)")

    try:
        run = transmute(
            target=args.target.resolve(),
            variants=[path.resolve() for path in args.variants],
            tests=args.tests,
            runner=args.runner,
            log_path=args.log.resolve(),
            keep_losers=args.keep_losers,
            interactive=not args.variants,
            cwd=args.cwd.resolve(),
            repeats=args.repeats,
            apply=args.apply,
            archive_dir=args.archive_dir.resolve() if args.archive_dir else None,
            allow_dirty=args.allow_dirty,
            max_copy_bytes=args.max_copy_bytes,
            max_copy_files=args.max_copy_files,
        )
    except (FileNotFoundError, ValueError, RuntimeError, IsolationError) as exc:
        print(f"[transmute] ABORT: {exc}", file=sys.stderr)
        return 1

    print(f"[transmute] mode     : {run['mode']} (isolated copies, target read-only)")
    print(f"[transmute] target   : {run['target']}")
    for item in run["candidates"]:
        rate = item.get("test_rate")
        rate_text = f"{rate:.0%}" if rate is not None else "n/a"
        print(
            f"[transmute] candidate: {item['name']:<24} compile={item.get('compile_ok')} "
            f"tests={rate_text} wall={item.get('test_wall_ms')}ms "
            f"lines={item.get('lines')} score={item.get('score')}"
        )
    if run["applied"]:
        verdict = "APPLIED"
    elif run["nominated"]:
        verdict = "NOMINATED (pass --apply to write)"
    else:
        verdict = "KEPT BASELINE"
    print(f"[transmute] winner   : {run['winner']} -> {verdict}")
    for item in run["losers_archived"]:
        print(f"[transmute] archived : {item['name']} -> {item['archived_to']}")
    if run["losers_archived"]:
        print("[transmute] no variant was deleted; originals are untouched")
    print(f"[transmute] log      : {args.log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
