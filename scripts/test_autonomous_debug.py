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

def verify_ls(goal, last_record):
    for cmd in last_record.get("execution", []):
        if "core.py" in cmd.get("stdout", ""):
            return {"success": True, "evidence": "Found core.py"}
    return {"success": False, "error": "core.py not found in stdout"}

brain = FreeBrain()
loop = BarrotAutonomousLoop(brain=brain, goal_verifier=verify_ls)

goal = "List the files in the barrot_agent directory. Use find or ls."

print("--- Waking up Barrot (Fresh Run) ---")
result = loop.run(goal)

print("\n--- Final Result ---")
print(f"Success: {result.success}")
print(f"Status: {result.status}")

if result.history:
    last = result.history[-1]
    print(f"\n--- Barrot's Plan ---")
    print(last.get('plan', 'No plan')[:400])
    print(f"\n--- Execution ---")
    for cmd in last.get('execution', []):
        print(f"Command: {cmd.get('command')}")
        print(f"Success: {cmd.get('success')}")
        print(f"Stdout:  {cmd.get('stdout', '')[:200]}")
        print(f"Stderr:  {cmd.get('stderr', '')[:200]}")
        print(f"Error:   {cmd.get('error')}")
    print(f"\n--- Goal Verification ---")
    print(last.get('goal_verification'))
