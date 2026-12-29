"""Local Pyxis benchmark: your agent vs the three baselines over N seeds."""
import sys
from kaggle_environments import make

AGENT = sys.argv[1] if len(sys.argv) > 1 else "kaggle/pyxis/main.py"
N_SEEDS = int(sys.argv[2]) if len(sys.argv) > 2 else 5
BASELINES = ["knapsack", "random", "do_nothing"]

for base in BASELINES:
    wins = losses = draws = 0
    for seed in range(N_SEEDS):
        env = make("pyxis", configuration={"seed": seed})
        env.run([AGENT, base])
        r0 = env.steps[-1][0].reward
        r1 = env.steps[-1][1].reward
        if r0 is None:
            print(f"  {base} seed={seed}: INVALID")
            continue
        if r0 > r1: wins += 1
        elif r0 < r1: losses += 1
        else: draws += 1
    print(f"vs {base:12s}  W={wins} L={losses} D={draws}  (n={N_SEEDS})")
