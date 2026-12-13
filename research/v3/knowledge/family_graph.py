"""Canonical keys for small, labeled K08 relationship graphs."""

from collections import defaultdict
from hashlib import sha256
from itertools import combinations
import json
import unicodedata

_MAX_NODES = 12
_MAX_EDGES = 64
_MAX_ISSUES = 16
_MAX_LABEL_LENGTH = 128
_MAX_SEARCH_STATES = 8192


def _label(value):
    if type(value) is not str or len(value) > _MAX_LABEL_LENGTH or not value.strip():
        raise ValueError("expected a nonblank graph label of at most 128 characters")
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise ValueError("expected a valid Unicode graph label") from error
    return unicodedata.normalize("NFC", value)


def _parse(graph):
    limits = {"nodes": _MAX_NODES, "edges": _MAX_EDGES, "issues": _MAX_ISSUES}
    if type(graph) is not dict or graph.keys() != limits.keys():
        raise ValueError("expected graph nodes, edges and issues")
    for field, limit in limits.items():
        if type(graph[field]) is not list or len(graph[field]) > limit:
            raise ValueError(f"expected a graph {field} list of at most {limit} items")

    if not graph["nodes"]:
        raise ValueError("missing graph nodes")
    positions = {}
    roles = defaultdict(list)
    for node in graph["nodes"]:
        if type(node) is not dict or node.keys() != {"id", "role"}:
            raise ValueError("expected a graph node id and role")
        node_id, role = _label(node["id"]), _label(node["role"])
        if node_id in positions:
            raise ValueError("duplicate graph node id")
        roles[role].append(len(positions))
        positions[node_id] = len(positions)

    edges = set()
    for edge in graph["edges"]:
        if type(edge) is not dict or edge.keys() != {"src", "dst", "relation"}:
            raise ValueError("expected a graph edge source, destination and relation")
        src, dst = _label(edge["src"]), _label(edge["dst"])
        relation = _label(edge["relation"])
        if src not in positions or dst not in positions:
            raise ValueError("graph edge references an unknown node")
        link = (positions[src], positions[dst], relation)
        if link in edges:
            raise ValueError("duplicate graph edge")
        edges.add(link)

    issues = sorted(_label(issue) for issue in graph["issues"])
    if len(set(issues)) != len(issues):
        raise ValueError("duplicate decisive issue")
    return roles, edges, issues


def _refine(cells, links):
    """Split cells by directed, labeled links to the current cells."""
    while True:
        color = {node: index for index, cell in enumerate(cells) for node in cell}
        refined = []
        for cell in cells:
            groups = defaultdict(list)
            for node in cell:
                signature = tuple(sorted(
                    (direction, relation, color[neighbor])
                    for direction, relation, neighbor in links[node]
                ))
                groups[signature].append(node)
            refined.extend(tuple(groups[signature]) for signature in sorted(groups))
        if len(refined) == len(cells):
            return refined
        cells = refined


def _is_swap_automorphism(left, right, edges):
    swap = {left: right, right: left}
    return all((swap.get(src, src), swap.get(dst, dst), relation) in edges
               for src, dst, relation in edges)


def _canonical_edges(cells, edges):
    links = [[] for cell in cells for _ in cell]
    for src, dst, relation in edges:
        links[src].append((0, relation, dst))
        links[dst].append((1, relation, src))

    cells = _refine(cells, links)
    twins = set()
    for cell in cells:
        for left, right in combinations(cell, 2):
            if _is_swap_automorphism(left, right, edges):
                twins.update(((left, right), (right, left)))

    states = 0
    best = None

    def visit(partition):
        nonlocal states, best
        states += 1
        if states > _MAX_SEARCH_STATES:
            raise ValueError("graph canonicalization exceeded the search budget")

        for index, cell in enumerate(partition):
            if len(cell) > 1:
                break
        else:
            labels = {cell[0]: label for label, cell in enumerate(partition)}
            candidate = tuple(sorted((labels[src], labels[dst], relation)
                                     for src, dst, relation in edges))
            if best is None or candidate < best:
                best = candidate
            return

        # Each visited branch singles out one possible vertex in this cell.
        # An exact swap automorphism makes two such branches equivalent.
        representatives = []
        for node in cell:
            if any((node, other) in twins for other in representatives):
                continue
            representatives.append(node)
            rest = tuple(other for other in cell if other != node)
            child = partition[:index] + [(node,), rest] + partition[index + 1:]
            visit(_refine(child, links))

    visit(cells)
    return best


def graph_key(graph: dict) -> str:
    """Hash the canonical form of exact roles, relations and decisive issues.

    IDs and input list ordering carry no meaning. Encode temporal links as
    directed relation labels, for example `precedes`. Parallel edges with
    different labels and self-loops are supported. Invalid graphs, duplicate
    entries and graphs beyond the size or exact-search bounds raise ValueError.
    """
    roles, edges, issues = _parse(graph)
    role_order = sorted(roles)
    cells = [tuple(roles[role]) for role in role_order]
    labels = [role for role in role_order for _ in roles[role]]
    canonical = ("family-graph-v1", labels, _canonical_edges(cells, edges), issues)
    payload = json.dumps(canonical, ensure_ascii=False, separators=(",", ":"))
    return sha256(payload.encode("utf-8")).hexdigest()
