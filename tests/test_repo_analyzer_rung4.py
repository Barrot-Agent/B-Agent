from barrot_agent.science.repo_analyzer import RepoAnalyzer


def test_repo_analyzer_detects_missing_tests_and_branching(tmp_path):
    pkg = tmp_path / "barrot_agent"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")

    # Complex untested module
    complex_code = "def heavy(x):\n" + "".join(
        f"    if x == {i}:\n        return {i}\n" for i in range(14)
    ) + "    return -1\n"
    (pkg / "untested_heavy.py").write_text(complex_code, encoding="utf-8")

    # Tested simple module
    (pkg / "covered_mod.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_covered_mod.py").write_text(
        "from barrot_agent.covered_mod import ok\ndef test_ok():\n    assert ok() == 1\n",
        encoding="utf-8",
    )

    analyzer = RepoAnalyzer(tmp_path, branch_threshold=12)
    report = analyzer.analyze()

    assert report.modules_scanned == 2
    assert report.tests_indexed == 1
    assert report.untested_modules == ["barrot_agent/untested_heavy.py"]
    kinds = {f.kind for f in report.findings}
    assert {"missing_test", "high_branching"} <= kinds

    hyps = analyzer.to_hypotheses(limit=5)
    assert len(hyps) == 2
    filtered = analyzer.to_hypotheses(limit=5, exclude_signatures={hyps[0].signature})
    assert len(filtered) == 1
    assert filtered[0].signature == hyps[1].signature


def test_repo_analyzer_live_repo_smoke():
    analyzer = RepoAnalyzer(".")
    report = analyzer.analyze()
    assert report.modules_scanned > 0
    assert report.tests_indexed > 0
    assert all(f.kind != "syntax_error" for f in report.findings)
