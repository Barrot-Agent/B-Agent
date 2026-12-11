"""Structural math pattern miner using Weisfeiler-Lehman graph hashing.

Groups dependency-graph nodes with identical structural shape across
mathematical domains. Standard library only; safe for Termux/Android.
"""

import hashlib
from collections import defaultdict
from dataclasses import dataclass


@dataclass
class MathNode:
    node_id: str
    domain: str
    type_signature: str
    dependencies: list[str]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _initial_hashes(all_nodes: dict[str, MathNode]) -> dict[str, str]:
    return {nid: _sha(node.type_signature) for nid, node in all_nodes.items()}


def wl_hash(node: MathNode, all_nodes: dict[str, MathNode], depth: int = 2) -> str:
    """Return a SHA-256 Weisfeiler-Lehman fingerprint for ``node``.

    Each round hashes the node's current hash concatenated with the sorted
    hashes of its dependencies, so nodes with the same local structure and
    type signature converge to the same digest.
    """
    hashes = _initial_hashes(all_nodes)
    hashes.setdefault(node.node_id, _sha(node.type_signature))
    deps_by_id = {nid: n.dependencies for nid, n in all_nodes.items()}
    deps_by_id.setdefault(node.node_id, node.dependencies)

    for _ in range(max(0, depth)):
        updated: dict[str, str] = {}
        for nid, current in hashes.items():
            dep_hashes = sorted(hashes.get(dep, _sha(dep)) for dep in deps_by_id[nid])
            updated[nid] = _sha(current + "".join(dep_hashes))
        hashes = updated
    return hashes[node.node_id]


def mine_patterns(nodes: list[MathNode]) -> list[dict]:
    """Link nodes from different domains that share the same WL fingerprint."""
    graph = {node.node_id: node for node in nodes}
    groups: dict[str, list[MathNode]] = defaultdict(list)
    for node in graph.values():
        groups[wl_hash(node, graph)].append(node)

    links: list[dict] = []
    for digest, members in groups.items():
        for index, source_a in enumerate(members):
            for source_b in members[index + 1:]:
                if source_a.domain == source_b.domain:
                    continue
                links.append({
                    "source_a": source_a.node_id,
                    "source_b": source_b.node_id,
                    "shared_structure": digest,
                    "wl_hash": digest,
                })
    return links
