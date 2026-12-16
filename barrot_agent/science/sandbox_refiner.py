"""Math-refined sandbox isolation and verification harness for UpgradeFlywheel."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from barrot_agent.directives import verify_ledger
from barrot_agent.upgrade_flywheel import UpgradeFlywheel

__all__ = [
    "SandboxPolicy",
    "SandboxRunResult",
    "SandboxMathRefiner",
    "run_sandboxed_flywheel",
]

_READONLY_LINKS = (
    "barrot_agent",
    "experiments",
    "core",
    "data",
    "directive_platform",
    "apex_lattice",
    "tests",
)

_STATE_FILES = (
    ".barrot/directives.jsonl",
    ".barrot/mmi/execution_ledger.jsonl",
    ".barrot/rsi/capability_gaps.jsonl",
    ".barrot/science/synthesis_manifest.json",
)


def _tree_digest(root: Path, ignore_prefixes: tuple[str, ...] = ("sandbox", ".git", "__pycache__", ".pytest_cache")) -> str:
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        dirnames[:] = sorted(
            d for d in dirnames
            if not any(
                (f"{rel_dir}/{d}".lstrip("./") == p or f"{rel_dir}/{d}".lstrip("./").startswith(f"{p}/"))
                for p in ignore_prefixes
            )
        )
        for fname in sorted(filenames):
            rel_file = f"{rel_dir}/{fname}".lstrip("./")
            if any(rel_file == p or rel_file.startswith(f"{p}/") for p in ignore_prefixes):
                continue
            fpath = Path(dirpath) / fname
            try:
                st = fpath.lstat()
                h.update(f"{rel_file}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
            except OSError:
                continue
    return h.hexdigest()


@dataclass
class SandboxPolicy:
    base_trials: int = 25
    refined_trials: int = 25
    target_margin_of_error: float = 0.08
    estimated_sigma: float = 0.20
    math_models_active: list[str] | None = None
    isolation_mode: str = "symlink_copy_on_write"


@dataclass
class SandboxRunResult:
    run_id: str
    sandbox_dir: str
    policy: SandboxPolicy
    isolation_verified: bool
    ledger_verified: bool
    promoted_files: list[str]
    flywheel_summary: dict[str, Any]


class SandboxMathRefiner:
    """Refines trial budgets via math discovery models and isolates UpgradeFlywheel in sandbox/."""

    def __init__(self, workspace: str | Path = ".", keep_runs: int = 3) -> None:
        self.root = Path(workspace).resolve()
        self.sandbox_root = self.root / "sandbox" / "flywheel_runs"
        self.keep_runs = max(1, keep_runs)

    def _discover_math_models(self) -> list[str]:
        loader_path = self.root / "experiments" / "math_discovery" / "barrot_math_loader.py"
        registry_path = self.root / ".barrot" / "hf_math_components" / "barrot_math_registry.json"
        if not loader_path.exists() or not registry_path.exists():
            return []
        try:
            spec = importlib.util.spec_from_file_location("barrot_math_loader", loader_path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                mod.REGISTRY_PATH = registry_path
                return list(mod.list_available_models())
        except Exception:
            return []
        return []

    def refine_policy(self, base_trials: int = 25, target_moe: float = 0.08) -> SandboxPolicy:
        models = self._discover_math_models()
        # Tighter margin of error when symbolic/theorem-proving models are registered
        effective_moe = target_moe * (0.85 if models else 1.0)
        sigma = 0.20
        z_95 = 1.96
        raw_n = math.ceil((z_95 * sigma / max(effective_moe, 1e-3)) ** 2)
        refined = max(8, min(max(base_trials, 10), raw_n))
        return SandboxPolicy(
            base_trials=base_trials,
            refined_trials=refined,
            target_margin_of_error=round(effective_moe, 4),
            estimated_sigma=sigma,
            math_models_active=models,
        )

    def _stage_sandbox(self, run_id: str) -> Path:
        run_dir = self.sandbox_root / run_id
        if run_dir.exists():
            shutil.rmtree(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)

        for name in _READONLY_LINKS:
            src = self.root / name
            if src.exists():
                os.symlink(src, run_dir / name, target_is_directory=src.is_dir())

        for rel in _STATE_FILES:
            src = self.root / rel
            if src.exists():
                dst = run_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

        return run_dir

    def _prune_old_runs(self) -> None:
        if not self.sandbox_root.exists():
            return
        runs = sorted(
            (p for p in self.sandbox_root.iterdir() if p.is_dir()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in runs[self.keep_runs :]:
            shutil.rmtree(stale, ignore_errors=True)

    def execute(self, max_cycles: int = 2, base_trials: int = 25, promote: bool = True) -> SandboxRunResult:
        policy = self.refine_policy(base_trials=base_trials)
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        pre_digest = _tree_digest(self.root)
        run_dir = self._stage_sandbox(run_id)

        with UpgradeFlywheel(
            workspace=run_dir,
            dry_run=False,
            discovery_trials=policy.refined_trials,
            agent_ids=[],
        ) as flywheel:
            report = flywheel.run(max_cycles=max_cycles)

        post_digest = _tree_digest(self.root)
        isolation_verified = pre_digest == post_digest

        sb_directives = run_dir / ".barrot" / "directives.jsonl"
        ledger_verified = verify_ledger(sb_directives) if sb_directives.exists() else True

        promoted: list[str] = []
        if promote and isolation_verified and ledger_verified:
            for rel in (
                ".barrot/science/synthesis_manifest.json",
                ".barrot/mmi/execution_ledger.jsonl",
            ):
                src = run_dir / rel
                if src.exists():
                    if rel.endswith(".json"):
                        json.loads(src.read_text(encoding="utf-8"))
                    dst = self.root / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    promoted.append(rel)

        self._prune_old_runs()
        return SandboxRunResult(
            run_id=run_id,
            sandbox_dir=str(run_dir.relative_to(self.root)),
            policy=policy,
            isolation_verified=isolation_verified,
            ledger_verified=ledger_verified,
            promoted_files=promoted,
            flywheel_summary=report.to_dict(),
        )


def run_sandboxed_flywheel(
    workspace: str | Path = ".",
    max_cycles: int = 2,
    base_trials: int = 25,
    promote: bool = True,
) -> dict[str, Any]:
    res = SandboxMathRefiner(workspace=workspace).execute(
        max_cycles=max_cycles,
        base_trials=base_trials,
        promote=promote,
    )
    return asdict(res)
