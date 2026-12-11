"""Load math dependency corpora from JSON into MathNode objects."""

import json

from barrot_agent.analysis.math_pattern_miner import MathNode


class MathCorpusError(ValueError):
    """Raised when a math corpus file is missing, malformed, or invalid."""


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
                dependencies=list(deps),
            )
        )
    return nodes
