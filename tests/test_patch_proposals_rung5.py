import pytest
from barrot_agent.science.patch_proposals import PatchCandidate, PatchProposalRunner


def _make_mini_repo(tmp_path):
    pkg = tmp_path / "barrot_agent"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "math_util.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")

    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_math_util.py").write_text(
        "from barrot_agent.math_util import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )


def test_patch_proposal_runner_keeps_passing_fix_and_reverts_broken_patch(tmp_path):
    _make_mini_repo(tmp_path)
    runner = PatchProposalRunner(tmp_path, timeout_seconds=15)

    # 1. Passing candidate (dry-run first, then apply_on_keep=True)
    good = PatchCandidate(
        target_relpath="barrot_agent/math_util.py",
        new_content="def add(a, b):\n    return a + b\n",
        rationale="Fix subtraction typo in add()",
    )
    res_dry = runner.evaluate(good, test_targets=["tests/test_math_util.py"], apply_on_keep=False)
    assert res_dry.decision == "keep"
    assert res_dry.passed is True
    assert "return a - b" in (tmp_path / "barrot_agent" / "math_util.py").read_text(encoding="utf-8")

    res_apply = runner.evaluate(good, test_targets=["tests/test_math_util.py"], apply_on_keep=True)
    assert res_apply.decision == "keep"
    assert "return a + b" in (tmp_path / "barrot_agent" / "math_util.py").read_text(encoding="utf-8")

    # 2. Regressing candidate must revert and leave working file intact
    bad = PatchCandidate(
        target_relpath="barrot_agent/math_util.py",
        new_content="def add(a, b):\n    return 0\n",
        rationale="Broken return value",
    )
    res_bad = runner.evaluate(bad, test_targets=["tests/test_math_util.py"], apply_on_keep=True)
    assert res_bad.decision == "revert"
    assert res_bad.passed is False
    assert "return a + b" in (tmp_path / "barrot_agent" / "math_util.py").read_text(encoding="utf-8")


def test_patch_proposal_runner_rejects_unsafe_paths(tmp_path):
    _make_mini_repo(tmp_path)
    runner = PatchProposalRunner(tmp_path)
    evil = PatchCandidate(target_relpath="../outside.py", new_content="x = 1\n", rationale="escape")
    with pytest.raises(ValueError):
        runner.evaluate(evil, test_targets=["tests/test_math_util.py"])
