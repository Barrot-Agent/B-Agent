"""Converge local Python function graphs into the MathNode JSON schema.

Reads top-level functions from real repository modules, summarizes each
signature from its annotations, and resolves calls to other extracted
functions into dependency IDs. Local files only; no network access.
"""

import ast
import json
import sys
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

TARGET_DIRS = {
    "analysis": _REPO_ROOT / "barrot_agent" / "analysis",
    "evolution": _REPO_ROOT / "barrot_agent" / "evolution",
    "rsi": _REPO_ROOT / "barrot_agent" / "rsi",
}
OUTPUT_PATH = _REPO_ROOT / "data" / "math_corpus_converged.json"


def _unparse(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:  # noqa: BLE001 - annotation rendering is best effort
        return "?"


def _signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = fn.args
    parts = [
        arg.arg + (f": {_unparse(arg.annotation)}" if arg.annotation else "")
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)
    ]
    if args.vararg:
        parts.append("*" + args.vararg.arg)
    if args.kwarg:
        parts.append("**" + args.kwarg.arg)
    returns = f" -> {_unparse(fn.returns)}" if fn.returns else ""
    return f"({', '.join(parts)}){returns}"


def _called_names(fn: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            names.add(func.id)
        elif isinstance(func, ast.Attribute):
            names.add(func.attr)
    return names


def _extract(domain: str, path: Path, tree: ast.Module) -> list[dict]:
    entries: list[dict] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        entries.append({
            "id": f"{domain}.{path.stem}.{node.name}",
            "name": node.name,
            "domain": domain,
            "module": path.stem,
            "signature": _signature(node),
            "calls": _called_names(node),
        })
    return entries


def build_corpus() -> tuple[list[dict], dict]:
    raw: list[dict] = []
    scanned = 0
    failures: list[dict] = []
    duplicates = 0
    seen_ids: set[str] = set()

    for domain, directory in TARGET_DIRS.items():
        for path in sorted(directory.glob("*.py")):
            scanned += 1
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError, UnicodeDecodeError) as exc:
                failures.append({"file": str(path), "error": type(exc).__name__})
                continue
            for entry in _extract(domain, path, tree):
                if entry["id"] in seen_ids:
                    duplicates += 1
                    continue
                seen_ids.add(entry["id"])
                raw.append(entry)

    by_name: dict[str, list[str]] = {}
    by_module: dict[tuple[str, str], dict[str, str]] = {}
    for entry in raw:
        by_name.setdefault(entry["name"], []).append(entry["id"])
        by_module.setdefault((entry["domain"], entry["module"]), {})[entry["name"]] = entry["id"]

    nodes: list[dict] = []
    edges = 0
    for entry in raw:
        same_module = by_module[(entry["domain"], entry["module"])]
        deps: set[str] = set()
        for called in entry["calls"]:
            target = same_module.get(called)
            if target is None:
                candidates = by_name.get(called, [])
                if len(candidates) == 1:
                    target = candidates[0]
            if target is not None and target != entry["id"]:
                deps.add(target)
        nodes.append({
            "id": entry["id"],
            "domain": entry["domain"],
            "signature": entry["signature"],
            "deps": sorted(deps),
        })
        edges += len(deps)

    nodes.sort(key=lambda node: node["id"])
    stats = {
        "files_scanned": scanned,
        "parse_failures": failures,
        "duplicate_definitions_skipped": duplicates,
        "nodes": len(nodes),
        "edges": edges,
        "domains": dict(sorted(Counter(n["domain"] for n in nodes).items())),
    }
    return nodes, stats


def main() -> int:
    nodes, stats = build_corpus()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(nodes, indent=2) + "\n", encoding="utf-8")

    print(f"Scanned {stats['files_scanned']} modules")
    print(f"Parse failures: {len(stats['parse_failures'])}")
    print(f"Duplicate definitions skipped: {stats['duplicate_definitions_skipped']}")
    print(f"Nodes: {stats['nodes']}  Edges: {stats['edges']}")
    print("Domains: " + ", ".join(f"{k}={v}" for k, v in stats["domains"].items()))
    print(f"Wrote {OUTPUT_PATH.relative_to(_REPO_ROOT)}")

    from barrot_agent.analysis.math_corpus_parser import load_math_nodes
    loaded = load_math_nodes(str(OUTPUT_PATH))
    print(f"Parser validation: {len(loaded)} MathNode objects")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
