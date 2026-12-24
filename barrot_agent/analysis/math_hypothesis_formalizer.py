"""Turn structural pattern links into concrete, testable hypothesis artifacts.

Produces a Lean theorem skeleton and a Python assertion from a candidate
analogy found by ``math_pattern_miner``. No Lean execution, no LLM calls.

The generated assertion checks the *recorded* shared structure against the
source nodes (shared dependency ids and structural type tokens), rather than
comparing type signatures that the miner never required to be equal. Nodes are
resolved by their raw node id through ``locals()`` so qualified ids such as
``Mathlib.Algebra.Group.Defs`` are executable too.
"""

import hashlib
import re


def _identifier(value: object, fallback: str) -> str:
    """Convert an arbitrary node/domain label into a Lean/Python-safe name."""
    cleaned = re.sub(r"[^0-9A-Za-z_]", "_", str(value)).strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"n_{cleaned}"
    return cleaned


def _parse_shared_structure(shared: object) -> tuple[list[str], list[str]]:
    """Extract shared dependency ids and structural tokens from the miner format."""
    if not isinstance(shared, str):
        return [], []
    shared_deps: list[str] = []
    shared_tokens: list[str] = []
    for segment in shared.split("|"):
        key, separator, value = segment.partition(":")
        if not separator:
            continue
        items = [item for item in value.split(",") if item]
        if key == "deps":
            shared_deps = items
        elif key == "tokens":
            shared_tokens = items
    return shared_deps, shared_tokens


def _token_clause(token: str, node_ref: str) -> str:
    """Build one token check matching ``math_pattern_miner._structural_tokens``.

    The miner records ``"->"`` for both ASCII and Unicode arrows and matches
    ``Prop``/``Type`` on word boundaries. The generated assertion must use the
    same semantics or it would reject valid mined links or accept substrings.
    """
    signature = f"{node_ref}.type_signature"
    if token == "->":
        return f"('->' in {signature} or '→' in {signature})"
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token):
        pattern = rf"\b{re.escape(token)}\b"
        return f"__import__('re').search({pattern!r}, {signature}) is not None"
    return f"{token!r} in {signature}"


def _build_assertion(
    node_a_ref: str,
    node_b_ref: str,
    shared_deps: list[str],
    shared_tokens: list[str],
) -> str:
    """Build an executable consistency check for the candidate link."""
    clauses: list[str] = []
    if shared_deps:
        clauses.append(
            f"assert set({shared_deps!r}) <= "
            f"(set({node_a_ref}.dependencies) & set({node_b_ref}.dependencies))"
        )
    for token in shared_tokens:
        clauses.append(
            f"assert {_token_clause(token, node_a_ref)} and "
            f"{_token_clause(token, node_b_ref)}"
        )
    if not clauses:
        # Legacy/opaque share token (e.g. a wl_hash-only link): there is no
        # recorded dependency/token structure to check, so fall back to exact
        # signature equality. This is a compatibility path, not shared-
        # structure evidence; current miner output always carries structure.
        clauses.append(
            f"assert {node_a_ref}.type_signature == {node_b_ref}.type_signature"
        )
    return "\n".join(clauses)


class HypothesisFormalizer:
    """Build a Lean skeleton and runnable assertion for a candidate link."""

    def formalize(
        self,
        candidate_link: dict,
        source_a_node: object,
        source_b_node: object,
    ) -> dict:
        raw_a = getattr(
            source_a_node, "node_id", candidate_link.get("source_a", "source_a")
        )
        raw_b = getattr(
            source_b_node, "node_id", candidate_link.get("source_b", "source_b")
        )
        source_a = _identifier(raw_a, "source_a")
        source_b = _identifier(raw_b, "source_b")
        domain_a = _identifier(getattr(source_a_node, "domain", "unknown"), "unknown")
        domain_b = _identifier(getattr(source_b_node, "domain", "unknown"), "unknown")

        lean_skeleton = (
            f"theorem analogy_{source_a}_to_{source_b} : "
            f"(Type {domain_a}) ≃ (Type {domain_b}) := by sorry"
        )

        shared = candidate_link.get(
            "shared_structure", candidate_link.get("wl_hash", "")
        )
        shared_deps, shared_tokens = _parse_shared_structure(shared)
        node_a_ref = f"locals()[{raw_a!r}]"
        node_b_ref = f"locals()[{raw_b!r}]"
        python_assertion = _build_assertion(
            node_a_ref, node_b_ref, shared_deps, shared_tokens
        )

        seed = f"{source_a}|{source_b}|{shared}"
        hypothesis_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()

        return {
            "hypothesis_id": hypothesis_id,
            "lean_skeleton": lean_skeleton,
            "python_assertion": python_assertion,
            "status": "unverified",
        }
