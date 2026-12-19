"""Turn structural pattern links into concrete, testable hypothesis artifacts.

Produces a Lean theorem skeleton and a Python assertion from a candidate
analogy found by ``math_pattern_miner``. No Lean execution, no LLM calls.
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


class HypothesisFormalizer:
    """Build a Lean skeleton and runnable assertion for a candidate link."""

    def formalize(
        self,
        candidate_link: dict,
        source_a_node: object,
        source_b_node: object,
    ) -> dict:
        source_a = _identifier(
            getattr(source_a_node, "node_id", candidate_link.get("source_a", "source_a")),
            "source_a",
        )
        source_b = _identifier(
            getattr(source_b_node, "node_id", candidate_link.get("source_b", "source_b")),
            "source_b",
        )
        domain_a = _identifier(getattr(source_a_node, "domain", "unknown"), "unknown")
        domain_b = _identifier(getattr(source_b_node, "domain", "unknown"), "unknown")

        lean_skeleton = (
            f"theorem analogy_{source_a}_to_{source_b} : "
            f"(Type {domain_a}) ≃ (Type {domain_b}) := by sorry"
        )
        python_assertion = (
            f"assert {source_a}.type_signature == {source_b}.type_signature"
        )

        shared = candidate_link.get(
            "shared_structure", candidate_link.get("wl_hash", "")
        )
        seed = f"{source_a}|{source_b}|{shared}"
        hypothesis_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()

        return {
            "hypothesis_id": hypothesis_id,
            "lean_skeleton": lean_skeleton,
            "python_assertion": python_assertion,
            "status": "unverified",
        }
