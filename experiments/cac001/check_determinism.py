#!/usr/bin/env python3
"""Run E1 twice and prove the evidence is reproducible except for clock fields.

`run_e1` embeds wall-clock timestamps in every claim, so `state.digest` and the
timings are expected to differ between runs. Everything that supports the
conclusions -- labels, decisions, scores, findings, relation verdicts -- must be
byte-identical. This script fails when that is not true.

Usage: python3 experiments/cac001/check_determinism.py [--seed 7]
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

VOLATILE_PATHS = {"state.digest", "resources"}


def load_runner():
    spec = importlib.util.spec_from_file_location("cac001_run_e1", HERE / "run_e1.py")
    if spec is None or spec.loader is None:
        raise SystemExit("cannot load run_e1.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def differences(left, right, path="", out=None) -> list[str]:
    out = out if out is not None else []
    if path in VOLATILE_PATHS:
        return out
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(set(left) | set(right)):
            child = f"{path}.{key}" if path else key
            if child in VOLATILE_PATHS:
                continue
            if key not in left or key not in right:
                out.append(f"{child}: present in only one run")
                continue
            differences(left[key], right[key], child, out)
        return out
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            out.append(f"{path}: length {len(left)} vs {len(right)}")
            return out
        for index, (a, b) in enumerate(zip(left, right)):
            differences(a, b, f"{path}[{index}]", out)
        return out
    if left != right:
        out.append(f"{path}: {left!r} != {right!r}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)

    runner = load_runner()
    payloads = []
    for _ in range(2):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "evidence.json"
            with contextlib.redirect_stdout(io.StringIO()):
                code = runner.main(["--seed", str(args.seed), "--output", str(target)])
            if code != 0:
                print(f"run failed with exit code {code}")
                return 1
            payloads.append(json.loads(target.read_text(encoding="utf-8")))

    diffs = differences(*payloads)
    if diffs:
        print("NON-DETERMINISTIC:")
        for line in diffs[:20]:
            print("  " + line)
        return 1
    print(
        "deterministic: 2 runs at seed "
        f"{args.seed} agree on every field except state.digest and timings"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
