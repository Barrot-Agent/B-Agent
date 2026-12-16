#!/usr/bin/env python3
"""Repository-wide ambiguity scan.

Read-only inventory. It records exact locations, keeps exclusions visible, and
emits the same `AmbiguityAssessment` record the cognition layer uses. It never
edits a source file.

    python scripts/ambiguity_scan.py
    python scripts/ambiguity_scan.py --json --out /tmp/ambiguity.json
    python scripts/ambiguity_scan.py --check-instructions
    python scripts/ambiguity_scan.py --fail-on high
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from barrot_agent.cognition.repo_scan import (  # noqa: E402
    check_agent_instructions,
    scan_repository,
    scan_to_assessment,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(REPO_ROOT), help="repository root")
    parser.add_argument("--json", action="store_true", help="print JSON only")
    parser.add_argument(
        "--findings",
        type=int,
        default=0,
        metavar="N",
        help="print the first N findings (0 = summary only)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="write the full JSON report to this path",
    )
    parser.add_argument(
        "--check-instructions",
        action="store_true",
        help="also compare configured MCP servers with the agent instructions",
    )
    parser.add_argument(
        "--fail-on",
        choices=("high", "medium", "low"),
        help="exit 1 when at least one finding reaches this severity",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    report = scan_repository(args.root)
    assessment = scan_to_assessment(report)
    checks = check_agent_instructions(args.root) if args.check_instructions else ()

    payload = report.to_dict(include_findings=True)
    payload["assessment"] = assessment.to_dict()
    payload["instruction_checks"] = [check.to_dict() for check in checks]

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"scanned {report.files_scanned} files, skipped {report.files_skipped}")
        print(f"exclusions: {', '.join(report.exclusions) or 'none'}")
        print(f"signature: {report.signature()}")
        print(f"findings: {len(report.findings)}")
        print("by category:")
        for category, count in report.counts_by_category().items():
            print(f"  {category:28s} {count}")
        print("by severity:")
        for severity, count in report.counts_by_severity().items():
            print(f"  {severity:28s} {count}")
        print("top files:")
        for path, count in report.top_files():
            print(f"  {count:5d}  {path}")
        print("patterns:")
        for pattern in report.patterns(limit=10):
            print(
                f"  {pattern['count']:5d}  {pattern['category']}/"
                f"{pattern['rule']}  {', '.join(pattern['examples'][:2])}"
            )
        print(f"disposition: {assessment.disposition.value}")
        if checks:
            print("instruction checks:")
            for check in checks:
                print(f"  {check.path}: {check.code} ({check.detail})")
        if args.findings:
            print("findings:")
            for finding in report.findings[: args.findings]:
                print(
                    f"  {finding.path}:{finding.line} "
                    f"[{finding.severity}/{finding.category}] {finding.excerpt}"
                )

    if args.fail_on:
        order = {"low": 0, "medium": 1, "high": 2}
        threshold = order[args.fail_on]
        if any(order.get(finding.severity, -1) >= threshold for finding in report.findings):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
