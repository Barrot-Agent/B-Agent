#!/usr/bin/env python3
"""Turn verified Hugging Face component snapshots into research-engine inputs.

Reads the local snapshots written by ``barrot_hf_math_puller.py`` (no network,
no ``huggingface_hub``), verifies every recorded hash, writes a registry, a
``scientific_discovery`` bundle, and a Markdown handoff report, and appends an
MMI execution record.

Examples:
    python scripts/hf_math_handoff.py --component-root .barrot/hf_math_components \\
        --output-dir results/hf_math_handoff --context-tokens 32768
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from barrot_agent.research.hf_math_components import (  # noqa: E402
    DEFAULT_COMPONENT_ROOT,
    DEFAULT_LICENSE_ALLOWLIST,
    HandoffError,
    HandoffMMIError,
    handoff,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--component-root", type=Path, default=DEFAULT_COMPONENT_ROOT)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--repo-id",
        action="append",
        default=[],
        help="Limit the handoff to this repository id (repeatable)",
    )
    parser.add_argument(
        "--context-tokens",
        type=int,
        default=0,
        help="Minimum context window required for track eligibility (0 = no requirement)",
    )
    parser.add_argument(
        "--allow-license",
        action="append",
        default=[],
        help="Additional license slug accepted for eligibility (repeatable)",
    )
    parser.add_argument("--mmi-ledger", type=Path)
    parser.add_argument("--no-mmi", action="store_true")
    parser.add_argument("--deterministic", action="store_true")
    args = parser.parse_args(argv)

    allowlist = list(DEFAULT_LICENSE_ALLOWLIST) + list(args.allow_license)
    try:
        result = handoff(
            component_root=args.component_root,
            output_dir=args.output_dir,
            repo_ids=args.repo_id or None,
            required_context_tokens=args.context_tokens,
            license_allowlist=allowlist,
            mmi_ledger=args.mmi_ledger,
            record_mmi=not args.no_mmi,
            generated_at="deterministic" if args.deterministic else None,
        )
    except HandoffMMIError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        for name, path in exc.artifacts.items():
            print(f"{name}: {path}", file=sys.stderr)
        return 3
    except HandoffError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - never claim success on unexpected failure
        print(f"refused: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    print(f"registry: {result['artifacts']['registry']}")
    print(f"bundle: {result['artifacts']['bundle']}")
    print(f"report: {result['artifacts']['report']}")
    print(f"snapshots: {len(result['repo_ids'])}; claims: {result['claim_count']}")
    print("capability evidence: UNMEASURED")
    for item in result["candidates"]:
        print(
            f"- {item['repo_id']} eligible={item['eligible']} "
            f"context={item.get('context_window_tokens') or 'unknown'} "
            f"claims={item['card_claim_count']} capability={item['capability_evidence']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
