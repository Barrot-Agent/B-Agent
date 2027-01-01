"""Append SciPy DSP primitives to the audio MathNode corpus.

Extraction rules (TASK_041):
- import ``scipy.signal``;
- read the public DSP entry points named in ``TARGET_FUNCTIONS`` with
  ``inspect.signature``;
- use each function's argument names as its dependency ids
  (``butter`` -> ``N``, ``Wn``, ``btype``, ...);
- write ``domain = "scipy_signal"`` nodes and append them to
  ``data/audio_corpus.json`` produced by ``converge_audio_data.py``.

Fail-closed: a missing function, a missing corpus, or a corpus without any
``audio`` node aborts without writing. Re-running replaces only the
``scipy_signal`` nodes, so the corpus never accumulates duplicates.
"""

import inspect
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

CORPUS_PATH = _REPO_ROOT / "data" / "audio_corpus.json"
DOMAIN = "scipy_signal"
ID_PREFIX = "scipy_signal"
TARGET_FUNCTIONS = ("butter", "filtfilt", "lfilter", "sosfilt", "convolve")


def _argument_names(function: object) -> list[str]:
    """Return the callable's argument names in declaration order."""
    names: list[str] = []
    for parameter in inspect.signature(function).parameters.values():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        names.append(parameter.name)
    return names


def build_nodes() -> list[dict]:
    import scipy.signal

    missing = [name for name in TARGET_FUNCTIONS if not hasattr(scipy.signal, name)]
    if missing:
        raise SystemExit(
            f"error: scipy.signal is missing required functions: {', '.join(missing)}"
        )

    nodes: list[dict] = []
    for name in TARGET_FUNCTIONS:
        arguments = _argument_names(getattr(scipy.signal, name))
        nodes.append({
            "id": f"{ID_PREFIX}.{name}",
            "domain": DOMAIN,
            "signature": f"({', '.join(arguments)})",
            "deps": sorted(arguments),
        })
    nodes.sort(key=lambda node: node["id"])
    return nodes


def main() -> int:
    import scipy

    nodes = build_nodes()

    if not CORPUS_PATH.exists():
        print(
            f"error: {CORPUS_PATH.relative_to(_REPO_ROOT)} not found; "
            "run scripts/converge_audio_data.py first",
            file=sys.stderr,
        )
        return 1
    try:
        existing = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"error: existing corpus is not valid JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(existing, list):
        print("error: existing corpus must be a JSON list", file=sys.stderr)
        return 1
    if not any(
        isinstance(node, dict) and node.get("domain") == "audio" for node in existing
    ):
        print(
            "error: corpus has no 'audio' nodes; "
            "run scripts/converge_audio_data.py first",
            file=sys.stderr,
        )
        return 1

    kept = [node for node in existing if node.get("domain") != DOMAIN]
    merged = kept + nodes
    CORPUS_PATH.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")

    print(f"SciPy version: {scipy.__version__}")
    print(f"Extracted functions: {len(nodes)}")
    for node in nodes:
        print(f"  {node['id']}: {node['signature']}")
    print(f"Preserved existing nodes: {len(kept)}")
    print(f"Wrote {CORPUS_PATH.relative_to(_REPO_ROOT)}")

    from barrot_agent.analysis.math_corpus_parser import load_math_nodes
    loaded = load_math_nodes(str(CORPUS_PATH))
    domains: dict[str, int] = {}
    for node in loaded:
        domains[node.domain] = domains.get(node.domain, 0) + 1
    print("Parser validation: " + ", ".join(f"{k}={v}" for k, v in sorted(domains.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
