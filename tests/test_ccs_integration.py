"""TASK_024 — verify CCS synthesis retry is wired into the autonomous loop."""
import inspect
import pytest
from barrot_agent.orchestration import autonomous_loop as al


def _find_loop_class():
    for _, obj in inspect.getmembers(al, inspect.isclass):
        if obj.__module__ == al.__name__ and hasattr(obj, "_try_ccs_synthesis"):
            return obj
    raise AssertionError("no class in autonomous_loop with _try_ccs_synthesis")


LOOP_CLS = _find_loop_class()


def test_module_missing_detector():
    loop = LOOP_CLS.__new__(LOOP_CLS)
    assert loop._is_module_missing("ModuleNotFoundError: No module named 'pyloudnorm'")
    assert not loop._is_module_missing("some other error")
    assert not loop._is_module_missing("")
    assert not loop._is_module_missing(None)


def test_module_name_extraction():
    loop = LOOP_CLS.__new__(LOOP_CLS)
    assert loop._extract_module_name("ModuleNotFoundError: No module named 'pyloudnorm'") == "pyloudnorm"
    assert loop._extract_module_name("No module named 'foo.bar.baz'") == "foo"
    assert loop._extract_module_name("no matching text") is None


def test_ccs_synth_caches_attempted_modules():
    """Second attempt at the same module must not re-run synthesis."""
    loop = LOOP_CLS.__new__(LOOP_CLS)
    loop._ccs_attempted = set()
    # Simulate a prior attempt
    loop._ccs_attempted.add("foo")
    # Since "foo" is already in the attempted set, method returns False immediately
    record = {}
    assert loop._try_ccs_synthesis("foo", record) is False


def test_ccs_never_raises_when_capability_synthesis_missing(monkeypatch):
    """If capability_synthesis is broken, synthesis returns False, never raises."""
    loop = LOOP_CLS.__new__(LOOP_CLS)
    loop._ccs_attempted = set()
    loop._redact = lambda s: s  # bypass real redact for this unit test

    real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

    def bad_import(name, *a, **kw):
        if name.startswith("barrot_agent.capability_synthesis"):
            raise ImportError("simulated: capability_synthesis unavailable")
        return real_import(name, *a, **kw)

    monkeypatch.setattr("builtins.__import__", bad_import)
    record = {}
    result = loop._try_ccs_synthesis("whatever", record)
    assert result is False
    assert "ccs_synthesis" in record
    assert record["ccs_synthesis"][0]["resolved"] is False
