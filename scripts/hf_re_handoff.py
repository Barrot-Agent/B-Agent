#!/usr/bin/env python3
"""Discover, pull, and hand off reverse-engineering Hugging Face components.

Lightweight components only: config, tokenizer, adapter metadata, and the model
card. Weight shards are refused by the shared puller's size and component plan.

Usage:
  python3 scripts/hf_re_handoff.py discover
  python3 scripts/hf_re_handoff.py pull ylfeng/ReF-Decompile Divij/Qwen3.5-4B-SFT-decompiler-O0-full
  python3 scripts/hf_re_handoff.py handoff --output-dir results/hf_re_handoff
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _puller(component_root: Path):
    from barrot_agent.research.hf_math_puller import BarrotHFMathPuller

    return BarrotHFMathPuller(cache_dir=component_root)


def cmd_discover(args: argparse.Namespace) -> int:
    from barrot_agent.research.hf_reverse_engineering import RE_QUERIES, _is_quantised

    puller = _puller(Path(args.component_root))
    seen: dict[str, dict] = {}
    for query in RE_QUERIES:
        try:
            models = puller.api.list_models(
                search=query, sort="downloads", direction=-1, limit=args.per_query
            )
        except Exception as exc:  # noqa: BLE001 - report, do not crash discovery
            print(f"[warn] query {query!r} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        for model in models:
            repo_id = getattr(model, "id", "")
            if not repo_id or repo_id in seen or _is_quantised(repo_id):
                continue
            tags = getattr(model, "tags", []) or []
            licence = next(
                (t.split("license:", 1)[1] for t in tags if t.startswith("license:")), ""
            )
            seen[repo_id] = {
                "repo_id": repo_id,
                "license": licence,
                "downloads": getattr(model, "downloads", 0) or 0,
                "query": query,
            }
    ordered = sorted(seen.values(), key=lambda item: -item["downloads"])
    print(json.dumps({"candidates": ordered[: args.limit]}, indent=2))
    return 0


def cmd_pull(args: argparse.Namespace) -> int:
    from barrot_agent.research.hf_math_components import DEFAULT_LICENSE_ALLOWLIST
    from barrot_agent.research.hf_reverse_engineering import _is_quantised

    component_root = Path(args.component_root)
    component_root.mkdir(parents=True, exist_ok=True)
    puller = _puller(component_root)
    rc = 0
    for repo_id in args.repo_ids:
        if _is_quantised(repo_id):
            print(f"[refuse] {repo_id}: quantised derivative, no architecture facts")
            rc = 1
            continue
        try:
            path = puller.pull_components(
                repo_id,
                allow_license=DEFAULT_LICENSE_ALLOWLIST,
                record_mmi=not args.no_mmi,
                max_total_bytes=args.max_bytes,
            )
        except Exception as exc:  # noqa: BLE001 - one failure must not abort the rest
            print(f"[fail] {repo_id}: {type(exc).__name__}: {exc}", file=sys.stderr)
            rc = 1
            continue
        print(f"[ok] {repo_id} -> {path}")
    return rc


def cmd_handoff(args: argparse.Namespace) -> int:
    from barrot_agent.research.hf_reverse_engineering import re_handoff

    result = re_handoff(
        output_dir=args.output_dir,
        component_root=args.component_root,
        required_context_tokens=args.context_tokens,
        record_mmi=not args.no_mmi,
    )
    print(
        json.dumps(
            {
                "artifacts": result["artifacts"],
                "claim_count": result["claim_count"],
                "repo_ids": result["repo_ids"],
                "revisions": result["revisions"],
                "capability_evidence": result["capability_evidence"],
                "domain": result["domain"],
            },
            indent=2,
        )
    )
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--component-root",
        default=str(ROOT / ".barrot" / "hf_re_components"),
        help="local snapshot root",
    )
    parser.add_argument("--no-mmi", action="store_true", help="skip the MMI ledger append")
    sub = parser.add_subparsers(dest="command", required=True)

    discover = sub.add_parser("discover", help="list reverse-engineering candidates")
    discover.add_argument("--per-query", type=int, default=20)
    discover.add_argument("--limit", type=int, default=40)
    discover.set_defaults(func=cmd_discover)

    pull = sub.add_parser("pull", help="pull lightweight components for given repositories")
    pull.add_argument("repo_ids", nargs="+")
    pull.add_argument("--max-bytes", type=int, default=64 * 1024 * 1024)
    pull.set_defaults(func=cmd_pull)

    hand = sub.add_parser("handoff", help="build registry, bundle, report, and MMI record")
    hand.add_argument("--output-dir", default=str(ROOT / "results" / "hf_re_handoff"))
    hand.add_argument("--context-tokens", type=int, default=0)
    hand.set_defaults(func=cmd_handoff)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
