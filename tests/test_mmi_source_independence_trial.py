"""Run the synthetic MMI source-independence trial as a bounded experiment check.

The trial is a synthetic fixture test: it proves MMI rejects apparent
corroboration from a single publisher group. It is not external validation and
must never be promoted as such.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "experiments" / "mmi_source_independence_trial.py"


def test_experiment_script_exists():
    assert SCRIPT.is_file()


def test_trial_passes_acceptance_checks_and_stays_synthetic(tmp_path):
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(REPO_ROOT), env.get("PYTHONPATH", "")]
    ).strip(os.pathsep)

    completed = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert completed.returncode == 0, completed.stderr
    assert "PASS" in completed.stdout

    report_path = tmp_path / "data" / "experiments" / "mmi_source_independence_trial.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert report["status"] == "SYNTHETIC_FIXTURE_TEST_NOT_EXTERNAL_VALIDATION"
    assert report["promotion"] == "NOT_AUTHORIZED"
    assert report["trial_count"] == 12
    assert report["metrics"]["baseline_false_positive_rate"] == 1.0
    assert report["metrics"]["mmi_false_positive_rate"] == 0.0
    assert report["metrics"]["mmi_true_positive_rate"] == 1.0
    assert all(report["acceptance_checks"].values())
    assert report["limitations"], "limitations must be preserved"
