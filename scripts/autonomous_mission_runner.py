import sys
from pathlib import Path

sys.path.insert(0, str(Path(".barrot/vendor").resolve()))
sys.path.insert(0, str(Path(".").resolve()))

from barrot_agent.orchestration.autonomous_loop import BarrotAutonomousLoop
from barrot_agent.orchestration.learning_curriculum import LearningCurriculum

# 1. Initialize the Curriculum to get the next goal
print("--- 1. Checking Mission Curriculum ---")
curriculum = LearningCurriculum(workspace=".")
goal = curriculum.next_goal()

if not goal:
    print("No goal returned by curriculum. Exiting.")
    sys.exit(0)

print(f"--- 2. Curriculum assigned goal: ---")
print(goal)
print("------------------------------------")

# 2. Define a generic verifier
# Since missions are open-ended, we just verify that Barrot ran at least one successful command
def generic_verifier(g, last_record):
    success_cmds = [c for c in last_record.get("execution", []) if c.get("success")]
    if success_cmds:
        return {"success": True, "evidence": f"Successfully ran {len(success_cmds)} commands"}
    return {"success": False, "error": "No commands executed successfully"}

# 3. Run the Autonomous Loop (Brain auto-loads from vendor!)
print("\n--- 3. Waking up Barrot for autonomous execution ---")
loop = BarrotAutonomousLoop(goal_verifier=generic_verifier)

result = loop.run(goal)

print(f"\n--- 4. Mission Result ---")
print(f"Success: {result.success}")
print(f"Status: {result.status}")
if result.history:
    print(f"Executed Commands: {len(result.history[-1].get('execution', []))}")
