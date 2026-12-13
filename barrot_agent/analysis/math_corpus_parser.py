"""Load math dependency corpora from JSON into MathNode objects."""

import json

from barrot_agent.analysis.math_pattern_miner import MathNode


class MathCorpusError(ValueError):
    """Raised when a math corpus file is missing, malformed, or invalid."""


BOILERPLATE_PREFIXES = ("import:", "namespace:", "locale:", "attribute:")


def is_boilerplate_dependency(dependency: str) -> bool:
    """Return True when ``dependency`` is Lean scaffolding, not a reference.

    ``import:``/``namespace:``/``locale:``/``attribute:`` entries are shared by
    every declaration in a domain and carry no theorem-to-theorem signal.
    """
    return dependency.startswith(BOILERPLATE_PREFIXES)


def filter_boilerplate_dependencies(dependencies: list[str]) -> list[str]:
    """Return ``dependencies`` with Lean scaffolding entries removed."""
    return [dep for dep in dependencies if not is_boilerplate_dependency(dep)]


def load_math_nodes(file_path: str) -> list[MathNode]:
    """Read a JSON corpus and return validated ``MathNode`` instances."""
    try:
        with open(file_path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError as exc:
        raise MathCorpusError(f"math corpus not found: {file_path}") from exc
    except json.JSONDecodeError as exc:
        raise MathCorpusError(f"invalid JSON in math corpus: {file_path}") from exc

    if not isinstance(raw, list):
        raise MathCorpusError("math corpus must be a JSON list of node objects")

    nodes: list[MathNode] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise MathCorpusError(f"entry {index} must be an object")
        missing = {"id", "domain", "signature", "deps"} - set(item)
        if missing:
            fields = ", ".join(sorted(missing))
            raise MathCorpusError(f"entry {index} missing fields: {fields}")
        for key in ("id", "domain", "signature"):
            if not isinstance(item[key], str):
                raise MathCorpusError(f"entry {index} field {key!r} must be a string")
        deps = item["deps"]
        if not isinstance(deps, list) or not all(isinstance(dep, str) for dep in deps):
            raise MathCorpusError(f"entry {index} field 'deps' must be a list of strings")

        nodes.append(
            MathNode(
                node_id=item["id"],
                domain=item["domain"],
                type_signature=item["signature"],
                dependencies=filter_boilerplate_dependencies(deps),
            )
        )
    return nodes
