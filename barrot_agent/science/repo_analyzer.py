"""Repository static structural analyzer for Repo-Repair Rung 4."""
from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
from pathlib import Path

from barrot_agent.science.hypothesis_generator import Hypothesis, _make

__all__ = ["ModuleFinding", "RepoAnalysisReport", "RepoAnalyzer"]

_BRANCH_NODES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith)


@dataclass(frozen=True)
class ModuleFinding:
    """One structural deficiency or coverage gap detected in the repository."""

    kind: str  # "missing_test" | "high_branching" | "syntax_error"
    module_path: str
    symbol: str
    severity: float
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class RepoAnalysisReport:
    """Aggregated structural audit across scanned Python modules."""

    modules_scanned: int
    tests_indexed: int
    untested_modules: list[str]
    findings: list[ModuleFinding]

    def to_dict(self) -> dict:
        return {
            "modules_scanned": self.modules_scanned,
            "tests_indexed": self.tests_indexed,
            "untested_modules": list(self.untested_modules),
            "findings": [f.to_dict() for f in self.findings],
        }


class RepoAnalyzer:
    """AST-based repository analyzer emitting structured repair hypotheses."""

    def __init__(
        self,
        repo_root: str | Path = ".",
        *,
        package_dir: str = "barrot_agent",
        tests_dir: str = "tests",
        branch_threshold: int = 12,
    ) -> None:
        self.root = Path(repo_root).resolve()
        self.package_dir = package_dir
        self.tests_dir = tests_dir
        self.branch_threshold = branch_threshold

    def _iter_package_files(self) -> list[Path]:
        pkg = self.root / self.package_dir
        if not pkg.exists():
            return []
        out: list[Path] = []
        for py in sorted(pkg.rglob("*.py")):
            if "__pycache__" in py.parts or py.name == "__init__.py":
                continue
            out.append(py)
        return out

    def _collect_test_corpus(self) -> tuple[int, set[str], str]:
        tdir = self.root / self.tests_dir
        if not tdir.exists():
            return 0, set(), ""
        test_files = [
            p for p in sorted(tdir.rglob("test_*.py"))
            if "__pycache__" not in p.parts
        ]
        stems = {p.stem.removeprefix("test_") for p in test_files}
        blobs: list[str] = []
        for tf in test_files:
            try:
                blobs.append(tf.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
        return len(test_files), stems, "\n".join(blobs)

    def analyze(self) -> RepoAnalysisReport:
        pkg_files = self._iter_package_files()
        test_count, test_stems, test_blob = self._collect_test_corpus()

        findings: list[ModuleFinding] = []
        untested: list[str] = []

        for py_path in pkg_files:
            rel = str(py_path.relative_to(self.root))
            stem = py_path.stem
            dotted = rel.removesuffix(".py").replace("/", ".")

            has_test = (
                stem in test_stems
                or any(stem in ts for ts in test_stems)
                or dotted in test_blob
                or f"/{stem}.py" in test_blob
            )
            if not has_test:
                untested.append(rel)
                findings.append(
                    ModuleFinding(
                        kind="missing_test",
                        module_path=rel,
                        symbol=stem,
                        severity=0.85,
                        detail=f"No direct test reference found for {dotted}",
                    )
                )

            try:
                tree = ast.parse(py_path.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError as exc:
                findings.append(
                    ModuleFinding(
                        kind="syntax_error",
                        module_path=rel,
                        symbol="<module>",
                        severity=1.0,
                        detail=f"SyntaxError at line {exc.lineno}: {exc.msg}",
                    )
                )
                continue

            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                    branches = sum(1 for sub in ast.walk(node) if isinstance(sub, _BRANCH_NODES))
                    if branches >= self.branch_threshold:
                        sev = min(0.95, round(0.60 + 0.015 * (branches - self.branch_threshold), 3))
                        findings.append(
                            ModuleFinding(
                                kind="high_branching",
                                module_path=rel,
                                symbol=node.name,
                                severity=sev,
                                detail=f"{node.name} has {branches} control-flow branches (threshold={self.branch_threshold})",
                            )
                        )

        findings.sort(key=lambda f: (-f.severity, f.module_path, f.symbol))
        return RepoAnalysisReport(
            modules_scanned=len(pkg_files),
            tests_indexed=test_count,
            untested_modules=untested,
            findings=findings,
        )

    def to_hypotheses(
        self,
        *,
        limit: int = 10,
        exclude_signatures: set[str] | None = None,
    ) -> list[Hypothesis]:
        """Convert top structural findings into deduplicated Hypothesis items."""
        excluded = set(exclude_signatures or ())
        report = self.analyze()
        out: list[Hypothesis] = []
        seen: set[str] = set()

        for f in report.findings:
            if f.kind == "syntax_error":
                text = f"Repairing syntax error in {f.module_path} restores module importability"
            elif f.kind == "missing_test":
                text = f"Adding targeted unit tests for {f.module_path} reduces regression risk"
            else:
                text = f"Refactoring high-branching function {f.module_path}:{f.symbol} improves maintainability"

            h = _make(
                hypothesis=text,
                rationale=f.detail,
                source=f"repo_analyzer:{f.kind}",
                parent=f.module_path,
                iv={"name": "repo_patch_target", "levels": ["baseline", f"{f.module_path}:{f.symbol}"]},
                dvs=[{"name": "pytest_pass_rate", "unit": "%"}],
            )
            if h.signature in excluded or h.signature in seen:
                continue
            seen.add(h.signature)
            out.append(h)
            if len(out) >= limit:
                break
        return out
