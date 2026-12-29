"""Converge ``barrot_agent/creative/`` function graphs into the MathNode schema.

Extraction rules (TASK_041):
- scan every ``.py`` file under ``barrot_agent/creative/``;
- keep top-level ``def``/``async def`` names;
- render the signature from annotations when any annotation exists, otherwise
  emit the empty signature ``()``;
- resolve calls to other extracted functions into dependency ids;
- write ``domain = "audio"`` nodes to ``data/audio_corpus.json``.

Node ids use a ``creative.`` prefix (``creative.mix_master.mix_and_master``)
so they stay distinguishable from the SciPy nodes appended by
``converge_pro_audio.py``. Local files only; no network access.
"""

import ast
import json
import sys
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Reuse the math converger's AST helpers so both corpora share one rendering
# and call-extraction rule. Import only; that module is never modified.
from scripts.converge_math_data import _called_names, _signature  # noqa: E402

TARGET_DIR = _REPO_ROOT / "barrot_agent" / "creative"
DOMAIN = "audio"
ID_PREFIX = "creative"
OUTPUT_PATH = _REPO_ROOT / "data" / "audio_corpus.json"


def _has_annotations(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return True when the definition carries any annotation at all."""
    args = node.args
    annotated = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if any(arg.annotation for arg in annotated):
        return True
    if args.vararg is not None and args.vararg.annotation:
        return True
    return bool(args.kwarg is not None and args.kwarg.annotation) or node.returns is not None


def _type_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Return the annotation-derived signature, or ``()`` when there is none."""
    return _signature(node) if _has_annotations(node) else "()"


def _extract(path: Path, tree: ast.Module) -> list[dict]:
    module = path.relative_to(TARGET_DIR).with_suffix("").as_posix().replace("/", ".")
    entries: list[dict] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        entries.append({
            "id": f"{ID_PREFIX}.{module}.{node.name}",
            "name": node.name,
            "domain": DOMAIN,
            "module": module,
            "signature": _type_signature(node),
            "calls": _called_names(node),
        })
    return entries


def build_corpus() -> tuple[list[dict], dict]:
    raw: list[dict] = []
    scanned = 0
    failures: list[dict] = []
    duplicates = 0
    seen_ids: set[str] = set()

    for path in sorted(TARGET_DIR.rglob("*.py")):
        scanned += 1
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            failures.append({"file": str(path), "error": type(exc).__name__})
            continue
        for entry in _extract(path, tree):
            if entry["id"] in seen_ids:
                duplicates += 1
                continue
            seen_ids.add(entry["id"])
            raw.append(entry)

    by_name: dict[str, list[str]] = {}
    by_module: dict[str, dict[str, str]] = {}
    for entry in raw:
        by_name.setdefault(entry["name"], []).append(entry["id"])
        by_module.setdefault(entry["module"], {})[entry["name"]] = entry["id"]

    nodes: list[dict] = []
    edges = 0
    for entry in raw:
        same_module = by_module[entry["module"]]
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
        "empty_signatures": sum(1 for node in nodes if node["signature"] == "()"),
        "domains": dict(sorted(Counter(n["domain"] for n in nodes).items())),
    }
    return nodes, stats


def main() -> int:
    nodes, stats = build_corpus()
    if not nodes:
        print("error: no functions extracted from barrot_agent/creative/", file=sys.stderr)
        return 1

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(nodes, indent=2) + "\n", encoding="utf-8")

    print(f"Scanned {stats['files_scanned']} modules")
    print(f"Parse failures: {len(stats['parse_failures'])}")
    print(f"Duplicate definitions skipped: {stats['duplicate_definitions_skipped']}")
    print(f"Nodes: {stats['nodes']}  Edges: {stats['edges']}")
    print(f"Empty signatures: {stats['empty_signatures']}")
    print("Domains: " + ", ".join(f"{k}={v}" for k, v in stats["domains"].items()))
    print(f"Wrote {OUTPUT_PATH.relative_to(_REPO_ROOT)}")

    from barrot_agent.analysis.math_corpus_parser import load_math_nodes
    loaded = load_math_nodes(str(OUTPUT_PATH))
    print(f"Parser validation: {len(loaded)} MathNode objects")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
