from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("barrot_pr_resolver", ROOT / "scripts" / "barrot_pr_resolver.py")
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


def test_resolver_allows_only_python_source_and_tests():
    assert MODULE.safe_path("barrot_agent/core/example.py")
    assert MODULE.safe_path("tests/test_example.py")
    assert not MODULE.safe_path(".github/workflows/ci.yml")
    assert not MODULE.safe_path("scripts/deploy.py")
    assert not MODULE.safe_path("pyproject.toml")
    assert not MODULE.safe_path("../secrets.py")


def test_resolver_rejects_hidden_and_vendor_paths():
    assert not MODULE.safe_path("barrot_agent/.github/leak.py")
    assert not MODULE.safe_path("barrot_agent/vendor/copied.py")


def test_resolver_limits_are_bounded():
    assert MODULE.MAX_FILES == 8
    assert MODULE.MAX_DIFF_CHARS == 48000
    assert MODULE.MAX_FILE_CHARS == 30000
