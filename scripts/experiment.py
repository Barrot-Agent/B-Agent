#!/usr/bin/env python3
"""Design a controlled experiment for a hypothesis and log it to MMI.

Usage:
    python3 scripts/experiment.py --hypothesis "Higher context improves accuracy"
    python3 scripts/experiment.py --hypothesis "..." --json
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from barrot_agent.rsi.integration import propose_experiment
from barrot_agent.science.experimental_design import Variable


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Design a controlled experiment for a hypothesis"
    )
    ap.add_argument("--hypothesis", required=True)
    ap.add_argument("--domain", default=None)
    ap.add_argument("--workspace", default=".")
    ap.add_argument("--json", action="store_true", help="Emit raw JSON")
    ap.add_argument(
        "--iv",
        default=None,
        help='JSON for IV: {"name": ..., "description": ..., "levels": [...]}',
    )
    ap.add_argument(
        "--dvs",
        default=None,
        help='JSON for DVs: [{"name": ..., "description": ..., "unit": ...}]',
    )
    args = ap.parse_args()

    iv = None
    if args.iv:
        iv_data = json.loads(args.iv)
        iv = Variable(
            name=iv_data["name"],
            description=iv_data.get("description", ""),
            levels=list(iv_data.get("levels", [])),
        )
    dvs = None
    if args.dvs:
        dvs_data = json.loads(args.dvs)
        dvs = [
            Variable(
                name=d["name"],
                description=d.get("description", ""),
                unit=d.get("unit", ""),
            )
            for d in dvs_data
        ]
    result = propose_experiment(
        args.hypothesis,
        domain=args.domain,
        iv=iv,
        dvs=dvs,
        workspace=args.workspace,
    )

    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return 0

    p = result["proposal"]
    print(f"Proposal ID:   {p['proposal_id']}")
    print(f"Signature:     {p['hypothesis_signature']}")
    print(f"Status:        {p['status']}")
    print(f"Ledger record: {result['ledger_record_hash']}")
    print()

    if p.get("iv"):
        print(f"IV: {p['iv']['name']}  —  {p['iv']['description']}")
        print(f"    levels: {p['iv']['levels']}")
    else:
        print("IV: (not inferred — needs human input)")
    print()

    print("DVs:")
    if p.get("dvs"):
        for dv in p["dvs"]:
            print(f"  - {dv['name']} [{dv['unit']}]  —  {dv['description']}")
    else:
        print("  (none inferred — needs human input)")
    print()

    print(f"Control condition: {p['control_condition']}")
    print(f"Statistical test:  {p['statistical_test']}")
    print(f"Sample size:       {p['sample_size_per_condition']} per condition")
    print(f"Total trials:      {p['cost_estimate']['total_trials']}")
    print()

    if p.get("needs_human_input"):
        print("NEEDS HUMAN INPUT:")
        for w in p.get("warnings", []):
            print(f"  - {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
