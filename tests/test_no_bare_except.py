"""Suppressed-uncertainty regression guard.

A bare `except:` discards the failure class. The repository scanner can only
flag it as a candidate; this AST check makes it a hard failure for the source
packages. The existing bare handlers were narrowed to the exceptions each
block can actually raise, so a new one is a regression, not baseline debt.
"""
from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE_ROOTS = ("barrot_agent", "scripts")


def _bare_handlers(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler) and node.type is None
    ]


def test_source_packages_have_no_bare_except_handlers():
    failures = []
    for name in SOURCE_ROOTS:
        for path in (REPO / name).rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            for line in _bare_handlers(path):
                failures.append(f"{path.relative_to(REPO)}:{line}")
    assert not failures, "bare except handlers suppress uncertainty: " + ", ".join(
        failures
    )


def test_guard_detects_a_bare_handler(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text("try:\n    pass\nexcept:\n    pass\n")
    assert _bare_handlers(sample) == [3]
