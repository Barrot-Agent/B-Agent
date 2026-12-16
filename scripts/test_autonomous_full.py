import sys
from pathlib import Path
sys.path.insert(0, str(Path(".barrot/vendor").resolve()))
sys.path.insert(0, str(Path(".").resolve()))

import pytest

# Retained audit/demo script, not a test: it executes an autonomous loop at
# import time and needs the gitignored .barrot/vendor brain_adapter module.
# Skip at collection so the suite neither errors nor runs the loop.
pytest.importorskip(
    "brain_adapter",
    reason="demo script requires the gitignored .barrot/vendor brain_adapter",
)

from brain_adapter import FreeBrain
from barrot_agent.orchestration.autonomous_loop import BarrotAutonomousLoop

# 1. Define the verifier
def verify_ls(goal, last_record):
    # Check if the ls command actually printed files
    for cmd in last_record.get("execution", []):
        if cmd.get("command") == "ls barrot_agent" and "core.py" in cmd.get("stdout", ""):
            return {"success": True, "evidence": "Verified barrot_agent contents"}
    return {"success": False, "error": "Could not find expected files"}

brain = FreeBrain()
# 2. Pass the verifier into the loop
loop = BarrotAutonomousLoop(brain=brain, goal_verifier=verify_ls)

goal = "List the files in the barrot_agent directory. Use find or ls."

print("--- Waking up Barrot (Attempt 3 - with Verifier) ---")
result = loop.run(goal)

print("\n--- Final Result ---")
print(f"Success: {result.success}")
print(f"Status: {result.status}")
