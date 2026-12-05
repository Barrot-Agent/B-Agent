import json
import runpy
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def _load_reference_script(name):
    output = StringIO()
    with redirect_stdout(output):
        namespace = runpy.run_path(str(DOCS / name), run_name="barrot_reference_import")
    assert output.getvalue() == ""
    return namespace


def test_reference_examples_do_not_execute_or_write_on_import():
    queue_path = DOCS / "a2a-queue.json"
    before = queue_path.read_bytes()
    for name in (
        "BARROT-full.py",
        "BARROT-A2A-worker.py",
        "BARROT-V3-registry.py",
        "BARROT-gate-test.py",
    ):
        _load_reference_script(name)
    assert queue_path.read_bytes() == before


def test_m5_reference_uses_real_fail_closed_gate():
    full = _load_reference_script("BARROT-full.py")
    decision = full["M5"]("test request")
    assert decision.approved is False
    gate_test = _load_reference_script("BARROT-gate-test.py")
    approved, _reason = gate_test["can_trigger"]("M1", "M5")
    assert approved is False


def test_a2a_example_only_constructs_envelope_without_dispatch():
    worker = _load_reference_script("BARROT-A2A-worker.py")
    envelope = worker["send"]("GPT", "Barrot-Agent", "M1", "test", timestamp=1.0)
    assert envelope["status"] == "example_only"
    assert envelope["transport_status"] == "NOT_CONFIGURED"
    assert worker["load"]() == json.loads((DOCS / "a2a-queue.json").read_text(encoding="utf-8"))


def test_static_registry_is_not_misrepresented_as_runtime():
    registry = _load_reference_script("BARROT-V3-registry.py")
    assert registry["REFERENCE_ONLY"] is True
    assert len(registry["REGISTRY"]) == 5
    assert all(item["status"] in {"REFERENCE_ONLY", "GATED_REFERENCE"} for item in registry["REGISTRY"])


def test_a2a_queue_is_explicitly_a_static_fixture():
    queue = json.loads((DOCS / "a2a-queue.json").read_text(encoding="utf-8"))
    assert queue
    assert all(item["status"] == "example_only" for item in queue)
