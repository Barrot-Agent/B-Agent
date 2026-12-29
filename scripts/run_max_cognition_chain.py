#!/usr/bin/env python3
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from barrot_agent.science.sandbox_refiner import run_sandboxed_flywheel
from barrot_agent.rendering.point_cloud_system import PointCloudSystem, PointCloudDataset
from barrot_agent.cognition.cycle import CognitiveCycle
from barrot_agent.cognition.relativistic_perception import FrameObservation
from barrot_agent.rsi.integration import run_recurring_cycle

Path("sandbox/rsi_run").mkdir(parents=True, exist_ok=True)
sw = run_sandboxed_flywheel(workspace=".", max_cycles=1, base_trials=30, promote=True)
ds = next(iter(PointCloudDataset))
PointCloudSystem().load(ds, "cognition_scene", max_points=666667)

cyc = CognitiveCycle()
_, mrp = cyc.perceive_relativistic(
    [
        FrameObservation("refine_policy", 1.0, 0.36, 0.08, 0.05, 0.95),
        FrameObservation("execute_cycle", 10.0, 0.2727, 0.10, 0.1, 0.90),
        FrameObservation("point_cloud", 60.0, 0.2727, 0.10, 0.2, 0.90),
    ],
    subject="cognition.maximum_path",
)
try:
    rsi = run_recurring_cycle(workspace="sandbox/rsi_run", n_trials=30)
except Exception as exc:
    rsi = {"verdict": "SKIPPED_COMPOSITION_BRIEF", "delta_promote": 0.0, "note": str(exc)}

out = {
    "flywheel_isolated": sw["isolation_verified"],
    "dataset_used": ds.name,
    "mrp_consensus": mrp.consensus_signal,
    "mrp_synchrony": mrp.synchrony_index,
    "rsi_verdict": rsi.get("verdict"),
    "rsi_delta": rsi.get("delta_promote"),
}
Path(".barrot/science/max_cognition_chain_latest.json").write_text(
    json.dumps(out, indent=2) + "\n", encoding="utf-8"
)
print(json.dumps(out, indent=2))
