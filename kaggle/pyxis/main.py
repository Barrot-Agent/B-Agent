"""Observation-only knapsack agent mirroring GSK delta_npv + 0/1 knapsack."""
from __future__ import annotations

import math

DISCOUNT_RATE = 0.95
UNITS = 1_000_000.0
GLOBAL_OFFSET = 6
ASSET_STRIDE = 29


def _solve_knapsack_01(items, capacity):
    n = len(items)
    if capacity <= 0 or n == 0:
        return []
    dp = [0.0] * (capacity + 1)
    keep = [[False] * (capacity + 1) for _ in range(n)]
    for i, (val, wt, _) in enumerate(items):
        if val <= 0.0 or wt <= 0 or wt > capacity:
            continue
        for w in range(capacity, wt - 1, -1):
            cand = dp[w - wt] + val
            if cand > dp[w] + 1e-12:
                dp[w] = cand
                keep[i][w] = True
    best_w = max(range(capacity + 1), key=lambda w: dp[w])
    selected = []
    w = best_w
    for i in range(n - 1, -1, -1):
        if keep[i][w]:
            selected.append(items[i])
            w -= items[i][1]
    return selected


def _can_invest(inv_mask) -> bool:
    if inv_mask is None:
        return False
    if isinstance(inv_mask, (list, tuple)):
        return len(inv_mask) > 1 and bool(inv_mask[1])
    return inv_mask == 1


def _delta_from_obs(flat, base, rem_cost):
    obs_enpv = float(flat[base + 7])
    eroi = float(flat[base + 8])
    if obs_enpv > 0.0:
        enpv = obs_enpv
    elif eroi > 1.0 and rem_cost > 0.0:
        enpv = rem_cost * (eroi - 1.0)
    else:
        return 0.0
    if enpv <= 0.0:
        return 0.0
    return enpv * (1.0 - DISCOUNT_RATE)


def agent(observation, configuration):
    obs = observation or {}
    masks = obs.get("actionMask") or {}
    inv_masks = masks.get("investments") or []
    n_slots = len(inv_masks)
    actions = [0] * n_slots
    if n_slots == 0:
        return {"investments": actions}

    flat = list(obs.get("obs") or [])
    cash = float(obs.get("cash") if obs.get("cash") is not None else (flat[0] if flat else 0.0))
    budget = cash
    items = []

    for i in range(n_slots):
        base = GLOBAL_OFFSET + i * ASSET_STRIDE
        if base + 14 >= len(flat):
            continue
        state = int(round(float(flat[base + 9])))
        if state == 1:
            budget -= max(0.0, float(flat[base + 13]))
            continue
        if not _can_invest(inv_masks[i] if i < len(inv_masks) else None):
            continue
        pending = int(round(float(flat[base + 3])))
        ph_idx = max(0, min(2, pending - 1)) if pending > 0 else 0
        t_off = base + 13 + ph_idx * 4
        rem_cost = float(flat[t_off]) if t_off < len(flat) else 0.0
        if rem_cost <= 0.0:
            rem_cost = float(flat[base + 13])
        if rem_cost <= 0.0:
            continue
        value = _delta_from_obs(flat, base, rem_cost)
        if value <= 0.0:
            continue
        weight = max(1, math.ceil(rem_cost / UNITS))
        items.append((value, weight, i))

    if budget <= 0.0 or not items:
        return {"investments": actions}
    capacity = math.floor(budget / UNITS)
    if capacity <= 0:
        return {"investments": actions}
    for _, _, idx in _solve_knapsack_01(items, capacity):
        actions[idx] = 1
    return {"investments": actions}
