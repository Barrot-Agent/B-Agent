import sys
from pathlib import Path

# Add vendor and root to path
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

print("--- 1. Waking up Barrot with his new synthesized brain ---")
brain = FreeBrain()
loop = BarrotAutonomousLoop(brain=brain)

goal = """
Inspect the barrot_agent directory. Count how many Python files (.py) exist in total.
"""

print(f"--- 2. Giving Barrot a goal: {goal.strip()} ---")
print("Barrot is thinking...")

try:
    # Run the loop
    result = loop.run(goal)
    
    print("\n--- 3. Loop Result ---")
    print(f"Success: {result.success}")
    print(f"Status: {result.status}")
    
    if result.history:
        last_attempt = result.history[-1]
        print(f"\n--- Barrot's Plan ---")
        print(last_attempt.get('plan', 'No plan recorded')[:500])
        print(f"\n--- Commands Executed ---")
        for cmd in last_attempt.get('execution', []):
            print(f"> {cmd.get('command')}")
            print(cmd.get('stdout', '').strip())
            
except Exception as e:
    print(f"\nCRASHED: {e}")

