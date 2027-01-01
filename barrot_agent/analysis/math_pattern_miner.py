"""Structural math pattern miner using Weisfeiler-Lehman graph hashing.

Finds cross-domain analogies in dependency graphs. Exact ``wl_hash`` equality
is still computed, and ``structural_similarity`` adds approximate matching so
identical dependency structure is recognised even when concrete type names
differ. Standard library only; safe for Termux/Android.
"""

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass


DEPENDENCY_WEIGHT = 0.20
DEPENDENCY_HASH_WEIGHT = 0.30
TYPE_SHAPE_WEIGHT = 0.50
EMPTY_DEPENDENCY_PENALTY = 0.50
SIMILARITY_THRESHOLD = 0.40

_STRUCTURAL_SYMBOLS = ("×", "∀", "∃", "=", "∧", "∨", "¬", "∈", "⊆", "≤", "≥", "≃")
_STRUCTURAL_WORDS = ("Prop", "Type")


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


def wl_hash(node: MathNode, all_nodes: dict[str, MathNode], depth: int = 3) -> str:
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


def _jaccard(left: set[str], right: set[str]) -> float:
    """Return Jaccard similarity; two empty sets count as identical."""
    if not left and not right:
        return 1.0
    union = left | right
    return len(left & right) / len(union)


def _structural_tokens(type_signature: str) -> set[str]:
    """Return structural type tokens, ignoring concrete identifiers.

    ``Nat``, ``Int``, and other identifiers are deliberately excluded; only
    tokens such as ``->``, ``×``, ``∀``, ``∃``, ``=``, ``Prop``, and ``Type``
    describe shape.
    """
    tokens: set[str] = set()
    if "->" in type_signature or "→" in type_signature:
        tokens.add("->")
    for symbol in _STRUCTURAL_SYMBOLS:
        if symbol in type_signature:
            tokens.add(symbol)
    for word in _STRUCTURAL_WORDS:
        if re.search(rf"\b{word}\b", type_signature):
            tokens.add(word)
    return tokens


def _dependency_hashes(
    node: MathNode,
    all_nodes: dict[str, MathNode],
    hash_cache: dict[str, str] | None = None,
) -> set[str]:
    """Return WL hashes for dependencies that resolve in ``all_nodes``.

    Unresolved dependency ids are skipped and never raise. Neighborhood depth
    is one hop: each dependency's own ``wl_hash``.
    """
    hashes: set[str] = set()
    for dep in node.dependencies:
        if dep not in all_nodes:
            continue
        if hash_cache is not None and dep in hash_cache:
            hashes.add(hash_cache[dep])
        else:
            hashes.add(wl_hash(all_nodes[dep], all_nodes))
    return hashes


def _similarity(
    node_a: MathNode,
    node_b: MathNode,
    all_nodes: dict[str, MathNode],
    hash_cache: dict[str, str] | None = None,
) -> float:
    deps_a = set(node_a.dependencies)
    deps_b = set(node_b.dependencies)

    if not deps_a or not deps_b:
        # A leaf has no dependency evidence; only the type-shape term remains.
        dep_jaccard = 0.0
        dep_hash_overlap = 0.0
    else:
        dep_jaccard = _jaccard(deps_a, deps_b)
        dep_hash_overlap = _jaccard(
            _dependency_hashes(node_a, all_nodes, hash_cache),
            _dependency_hashes(node_b, all_nodes, hash_cache),
        )

    tokens_a = _structural_tokens(node_a.type_signature)
    tokens_b = _structural_tokens(node_b.type_signature)
    type_shape = _jaccard(tokens_a, tokens_b) if tokens_a or tokens_b else 0.0

    type_component = TYPE_SHAPE_WEIGHT * type_shape
    if dep_jaccard == 0.0 and dep_hash_overlap == 0.0:
        # No dependency evidence at all: shared type tokens alone must never
        # look like a full-strength analogy. This caps the attainable score at
        # 0.25, below SIMILARITY_THRESHOLD, so shape-only pairs cannot match.
        type_component *= EMPTY_DEPENDENCY_PENALTY

    score = (
        DEPENDENCY_WEIGHT * dep_jaccard
        + DEPENDENCY_HASH_WEIGHT * dep_hash_overlap
        + type_component
    )
    return min(1.0, max(0.0, score))


def structural_similarity(
    node_a: MathNode,
    node_b: MathNode,
    all_nodes: dict[str, MathNode],
) -> float:
    """Return approximate structural similarity in ``[0.0, 1.0]``.

    Weighted sum of dependency-id Jaccard (0.20), one-hop dependency WL-hash
    Jaccard (0.30), and structural type-token Jaccard (0.50). Unresolved
    dependency ids are skipped when hashing. When both dependency components
    are zero — empty dependencies, or no shared dependency evidence — the type
    term is halved, capping the score at 0.25 so shape alone cannot match.
    """
    return _similarity(node_a, node_b, all_nodes)


def _shared_structure(shared_deps: set[str], shared_tokens: set[str]) -> str:
    """Render shared dependency ids and structural tokens as a stable string."""
    return (
        f"deps:{','.join(sorted(shared_deps))}"
        f"|tokens:{','.join(sorted(shared_tokens))}"
    )


def _candidate_pairs(
    graph: dict[str, MathNode],
    ordered_ids: list[str],
) -> set[tuple[str, str]]:
    """Return cross-domain pairs sharing a dependency id or a type-shape token.

    Two indices are merged because filtered corpora can be dependency-free while
    still sharing structural shape. Both are inverted, so no n² scan is needed;
    the same pair reached through several deps or tokens is stored once.
    """
    dependency_index: dict[str, set[str]] = defaultdict(set)
    token_index: dict[str, set[str]] = defaultdict(set)
    for nid in ordered_ids:
        node = graph[nid]
        for dep in set(node.dependencies):
            dependency_index[dep].add(nid)
        for token in _structural_tokens(node.type_signature):
            token_index[token].add(nid)

    candidate_pairs: set[tuple[str, str]] = set()
    for index in (dependency_index, token_index):
        for dependent_ids in index.values():
            ordered = sorted(dependent_ids)
            for position, source_a in enumerate(ordered):
                for source_b in ordered[position + 1:]:
                    if graph[source_a].domain == graph[source_b].domain:
                        continue
                    candidate_pairs.add((source_a, source_b))
    return candidate_pairs


def mine_patterns(
    nodes: list[MathNode],
    threshold: float = SIMILARITY_THRESHOLD,
) -> list[dict]:
    """Link cross-domain nodes whose structural similarity reaches ``threshold``.

    Candidate pairs share at least one dependency id or one structural type
    token; both inverted indices avoid an n² scan. Each unordered pair is scored
    once. The emitted ``wl_hash`` is the exact WL fingerprint of ``source_a``,
    while ``shared_structure`` lists the shared dependency ids and structural
    tokens. Results are sorted by score descending, then by ids.
    """
    graph = {node.node_id: node for node in nodes}
    ordered_ids = sorted(graph)
    hash_cache = {nid: wl_hash(graph[nid], graph) for nid in ordered_ids}
    candidate_pairs = _candidate_pairs(graph, ordered_ids)

    links: list[dict] = []
    for source_a, source_b in sorted(candidate_pairs):
        node_a = graph[source_a]
        node_b = graph[source_b]
        score = _similarity(node_a, node_b, graph, hash_cache)
        if score < threshold:
            continue
        shared_deps = set(node_a.dependencies) & set(node_b.dependencies)
        shared_tokens = (
            _structural_tokens(node_a.type_signature)
            & _structural_tokens(node_b.type_signature)
        )
        links.append({
            "source_a": source_a,
            "source_b": source_b,
            "shared_structure": _shared_structure(shared_deps, shared_tokens),
            "wl_hash": hash_cache[source_a],
            "similarity_score": round(score, 4),
        })

    links.sort(
        key=lambda link: (
            -link["similarity_score"],
            link["source_a"],
            link["source_b"],
        )
    )
    return links


def adaptive_wl_hash(nodes: dict[str, MathNode], fast_depth: int = 2, deep_depth: int = 3) -> dict[str, str]:
    """Two-tier WL cascade: run fast_depth first, escalating only colliding buckets to deep_depth."""
    coarse = {nid: wl_hash(node, nodes, depth=fast_depth) for nid, node in nodes.items()}
    buckets: dict[str, list[str]] = defaultdict(list)
    for nid, digest in coarse.items():
        buckets[digest].append(nid)
    resolved = dict(coarse)
    for colliding_ids in buckets.values():
        if len(colliding_ids) > 1:
            for nid in colliding_ids:
                resolved[nid] = wl_hash(nodes[nid], nodes, depth=deep_depth)
    return resolved
