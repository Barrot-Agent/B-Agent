"""Tests for math-refined sandbox isolation and promotion."""
from __future__ import annotations

import json
from pathlib import Path

from barrot_agent.science.sandbox_refiner import run_sandboxed_flywheel


def test_sandbox_refiner_isolates_and_promotes(tmp_path: Path) -> None:
    pkg = tmp_path / "barrot_agent" / "science"
    pkg.mkdir(parents=True)
    (pkg / "sample_mod.py").write_text(
        "def run_metric(threshold: float = 0.5) -> float:\n    return threshold * 2.0\n",
        encoding="utf-8",
    )

    payload = run_sandboxed_flywheel(workspace=tmp_path, max_cycles=1, base_trials=25, promote=True)

    assert payload["isolation_verified"] is True
    assert payload["ledger_verified"] is True
    assert payload["policy"]["refined_trials"] <= 25
    assert ".barrot/science/synthesis_manifest.json" in payload["promoted_files"]

    manifest = json.loads((tmp_path / ".barrot" / "science" / "synthesis_manifest.json").read_text(encoding="utf-8"))
    assert isinstance(manifest, dict) and len(manifest) > 0
    latest = manifest["synthesis"]
    assert latest.get("modules_scanned", 0) >= 1
    assert (tmp_path / "sandbox" / "flywheel_runs").exists()
