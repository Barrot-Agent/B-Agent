# Task: build a stronger Pyxis portfolio agent

## Environment
Installed locally. Source:
`python3 -c "import kaggle_environments, os; print(os.path.dirname(kaggle_environments.__file__))"`
then `envs/pyxis/`.

## Files to read (in this order)
1. `envs/pyxis/pyxis.py` — the env entry point. Look at:
   - `_normalize_action` (line ~393) — exact action format
   - `step` (line ~430-500) — how `investments` array maps to actions
   - what `observation["obs"]` flat array contains (read the `obs` builder)
2. `envs/pyxis/pyxis_portfolio_challenge/agents/knapsack.py` — the baseline
   we want to beat. It shows the ideal policy (0/1 knapsack on idle assets by
   `delta_npv` / `remaining_trial_cost`) but uses internal `GameState` objects
   which a submission CANNOT import.
3. `envs/pyxis/pyxis_portfolio_challenge/game/` — `AssetState`, `DrugAsset`,
   `GameState`, cost fields. Read to learn the semantics.

## Current agent (naive, scores 0.0 vs knapsack's 1.0)
    def agent(observation, configuration):
        masks = observation["actionMask"]
        return {"investments": [1 if slot[1] else 0 for slot in masks["investments"]]}

Invests in every idle asset regardless of budget → overspends → bankrupt-ish end state.

## Goal
Budget-aware policy that:
1. reads `observation["cash"]` as available budget
2. determines each asset's state (idle vs in-development vs other) — learn
   this from `observation["render"]["agents"][player]["assets"]` (list of
   per-asset tuples) and `observation["actionMask"]["investments"]` (per
   asset: `[continue_allowed, start_allowed, abandon_allowed]`)
3. extracts each idle asset's cost and expected value from `observation["obs"]`
   (flat float array — decode the layout from the env source, don't guess)
4. ranks idle assets by value/cost
5. invests only while `sum(cost of chosen) <= cash` (subtract in-development
   asset costs first, like the baseline does)
6. continues in-development assets (action 0) — never abandons unless mask
   forces it

## Constraints
- No imports from `pyxis_portfolio_challenge.*` (submission sandbox lacks them)
- Only use `observation` and `configuration` dicts
- Must return quickly (per-step time budget)
- Handle empty/missing fields gracefully

## Success criterion
`python3 kaggle/pyxis/benchmark_local.py kaggle/pyxis/main.py 10` shows W >= 5
against `knapsack` (i.e. win or draw more than half of 10 seeds).

## Report back
1. Diff of `main.py`
2. The 10-seed result vs each baseline
3. If knapsack still wins, say by how much and what the next lever is
