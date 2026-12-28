#!/usr/bin/env python3
"""QC Receipt CLI — measure a WAV and emit a signed quality receipt.

Exit codes: 0 = PASS, 2 = FAIL, 1 = error.
"""
import argparse
import json
import sys
from pathlib import Path

from barrot_agent.science.qc_receipt import TARGETS, make_receipt, verify_chain


def main() -> int:
    ap = argparse.ArgumentParser(description="Produce a signed QC receipt for a WAV file.")
    ap.add_argument("wav", help="path to input WAV")
    ap.add_argument("--target", default="streaming", choices=sorted(TARGETS))
    ap.add_argument("--out", default=None)
    ap.add_argument("--ledger", default=".barrot/qc_receipts/chain.jsonl")
    ap.add_argument("--print-human", action="store_true")
    ap.add_argument("--verify-chain", action="store_true")
    args = ap.parse_args()

    receipt = make_receipt(args.wav, target=args.target, ledger_path=args.ledger)
    out = Path(args.out) if args.out else Path(args.wav).with_suffix(".receipt.json")
    out.write_text(json.dumps(receipt, indent=2), encoding="utf-8")

    if args.print_human:
        print(f"QC Receipt — {receipt['asset_path']}")
        print(f"  target:   {receipt['target']}")
        print(f"  verdict:  {receipt['verdict']}")
        for c in receipt["checks"]:
            if c.get("ok") is None:
                print(f"    ~ {c['name']}: skipped ({c.get('note','')})")
            else:
                mark = "PASS" if c["ok"] else "FAIL"
                print(f"    [{mark}] {c['name']}: observed={c['observed']}")
        print(f"  receipt_hash:    {receipt['receipt_hash']}")
        print(f"  prev_receipt:    {receipt['prev_receipt_hash']}")
        print(f"  chain_index:     {receipt['chain_index']}")
        print(f"  asset_sha256:    {receipt['asset_sha256']}")
        print(f"  out: {out}")
    else:
        print(str(out))

    if args.verify_chain:
        v = verify_chain(args.ledger)
        print(f"chain verify: {v}")

    return 0 if receipt["verdict"] == "PASS" else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
