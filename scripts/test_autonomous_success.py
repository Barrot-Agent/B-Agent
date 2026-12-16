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

brain = FreeBrain()
loop = BarrotAutonomousLoop(brain=brain)

# A goal that can be solved with the "find" or "ls" commands
goal = "List the files in the barrot_agent directory. Use find or ls."

print("--- Waking up Barrot (Attempt 2) ---")
result = loop.run(goal)

print("\n--- Result ---")
print(f"Success: {result.success}")
print(f"Status: {result.status}")

last_attempt = result.history[-1]
print(f"\n--- Barrot's Plan ---")
print(last_attempt.get('plan', 'No plan recorded')[:400])

print(f"\n--- Execution ---")
for cmd in last_attempt.get('execution', []):
    print(f"Command: {cmd.get('command')}")
    print(f"Success: {cmd.get('success')}")
    print(f"Output: {cmd.get('stdout', '').strip()[:500]}")
    if cmd.get('error'):
        print(f"Error: {cmd.get('error')}")
