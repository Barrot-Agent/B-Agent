"""Bounded patch proposal evaluator with isolated pytest keep/revert gating (Rung 5)."""
from __future__ import annotations

import difflib
import hashlib
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

__all__ = ["PatchCandidate", "PatchEvaluationResult", "PatchProposalRunner"]


@dataclass(frozen=True)
class PatchCandidate:
    """One bounded code or test modification candidate."""

    target_relpath: str
    new_content: str
    rationale: str
    hypothesis_signature: str = ""

    def unified_diff(self, original_content: str) -> str:
        lines = difflib.unified_diff(
            original_content.splitlines(keepends=True),
            self.new_content.splitlines(keepends=True),
            fromfile=f"a/{self.target_relpath}",
            tofile=f"b/{self.target_relpath}",
        )
        return "".join(lines)

    def patch_hash(self, original_content: str) -> str:
        diff_text = self.unified_diff(original_content)
        return hashlib.sha256(diff_text.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class PatchEvaluationResult:
    """Deterministic keep/revert outcome for a PatchCandidate."""

    decision: str  # "keep" | "revert"
    passed: bool
    returncode: int
    patch_hash: str
    diff: str
    reason: str
    stdout_tail: str = ""
    stderr_tail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class PatchProposalRunner:
    """Evaluate bounded PatchCandidate diffs in an isolated temp workspace."""

    def __init__(
        self,
        repo_root: str | Path = ".",
        *,
        allowed_prefixes: tuple[str, ...] = ("barrot_agent/", "tests/", "scripts/", "experiments/"),
        timeout_seconds: int = 30,
    ) -> None:
        self.root = Path(repo_root).resolve()
        self.allowed_prefixes = allowed_prefixes
        self.timeout_seconds = timeout_seconds

    def _validate_relpath(self, relpath: str) -> Path:
        norm = Path(relpath)
        if norm.is_absolute() or ".." in norm.parts:
            raise ValueError(f"Unsafe target path: {relpath!r}")
        posix = norm.as_posix()
        if not any(posix.startswith(prefix) for prefix in self.allowed_prefixes):
            raise ValueError(f"Path {posix!r} outside allowed prefixes {self.allowed_prefixes}")
        return norm

    def evaluate(
        self,
        candidate: PatchCandidate,
        *,
        test_targets: tuple[str, ...] | list[str],
        apply_on_keep: bool = False,
    ) -> PatchEvaluationResult:
        """Run candidate patch against ``test_targets`` in an isolated copy."""
        if not test_targets:
            raise ValueError("test_targets must specify at least one pytest target")

        rel = self._validate_relpath(candidate.target_relpath)
        src_file = self.root / rel
        original = src_file.read_text(encoding="utf-8") if src_file.exists() else ""
        diff_text = candidate.unified_diff(original)
        p_hash = candidate.patch_hash(original)

        if not diff_text.strip():
            return PatchEvaluationResult(
                decision="revert",
                passed=False,
                returncode=2,
                patch_hash=p_hash,
                diff="",
                reason="no-op diff produced",
            )

        with tempfile.TemporaryDirectory(prefix="barrot_rung5_") as tmp:
            sandbox = Path(tmp)
            for top_dir in ("barrot_agent", "tests", "scripts", "experiments"):
                src_dir = self.root / top_dir
                if src_dir.exists():
                    shutil.copytree(
                        src_dir,
                        sandbox / top_dir,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
                    )

            sandbox_target = sandbox / rel
            sandbox_target.parent.mkdir(parents=True, exist_ok=True)
            sandbox_target.write_text(candidate.new_content, encoding="utf-8")

            cmd = [sys.executable, "-m", "pytest", "-o", "addopts=", "-q", *list(test_targets)]
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(sandbox),
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    env={"PYTHONPATH": str(sandbox), "PATH": ""},
                )
            except subprocess.TimeoutExpired as exc:
                return PatchEvaluationResult(
                    decision="revert",
                    passed=False,
                    returncode=124,
                    patch_hash=p_hash,
                    diff=diff_text,
                    reason=f"pytest timed out after {self.timeout_seconds}s",
                    stdout_tail=(exc.stdout or "")[-400:],
                    stderr_tail=(exc.stderr or "")[-400:],
                )

        if proc.returncode == 0:
            if apply_on_keep:
                src_file.parent.mkdir(parents=True, exist_ok=True)
                src_file.write_text(candidate.new_content, encoding="utf-8")
            return PatchEvaluationResult(
                decision="keep",
                passed=True,
                returncode=0,
                patch_hash=p_hash,
                diff=diff_text,
                reason="pytest passed in isolated sandbox",
                stdout_tail=proc.stdout[-400:],
                stderr_tail=proc.stderr[-400:],
            )

        return PatchEvaluationResult(
            decision="revert",
            passed=False,
            returncode=proc.returncode,
            patch_hash=p_hash,
            diff=diff_text,
            reason=f"pytest failed with exit code {proc.returncode}",
            stdout_tail=proc.stdout[-400:],
            stderr_tail=proc.stderr[-400:],
        )
