from copy import deepcopy
import re

import pytest

from research.v3.knowledge.family_graph import graph_key


def _graph(roles, edges=(), issues=()):
    return {
        "nodes": [{"id": str(i), "role": role} for i, role in enumerate(roles)],
        "edges": [
            {"src": str(src), "dst": str(dst), "relation": relation}
            for src, dst, relation in edges
        ],
        "issues": list(issues),
    }


def _renamed(graph, order):
    graph = deepcopy(graph)
    names = {str(i): f"entity-{j}" for j, i in enumerate(order)}
    graph["nodes"] = [graph["nodes"][i] for i in order]
    for node in graph["nodes"]:
        node["id"] = names[node["id"]]
    for edge in graph["edges"]:
        edge["src"] = names[edge["src"]]
        edge["dst"] = names[edge["dst"]]
    graph["edges"].reverse()
    graph["issues"].reverse()
    return graph


def test_renaming_and_reordering_keep_the_key():
    graph = _graph(
        ["person", "person", "person", "event", "event"],
        [(0, 1, "parent_of"), (0, 2, "parent_of"), (1, 3, "participates_in"),
         (2, 4, "participates_in"), (3, 4, "precedes"), (4, 4, "same_event")],
        ["substitution", "eligibility"],
    )
    snapshot = deepcopy(graph)
    key = graph_key(graph)
    assert re.fullmatch(r"[0-9a-f]{64}", key)
    assert key == graph_key(_renamed(graph, [4, 2, 0, 3, 1]))
    assert graph == snapshot


@pytest.mark.parametrize("feature", ["direction", "relation", "temporal", "role", "issue", "parallel"])
def test_decisive_feature_changes_the_key(feature):
    graph = _graph(["person", "event"], [(0, 1, "participates_in"), (0, 1, "precedes")],
                   ["eligibility"])
    changed = deepcopy(graph)
    if feature == "direction":
        changed["edges"][0].update(src="1", dst="0")
    elif feature == "relation":
        changed["edges"][0]["relation"] = "witnesses"
    elif feature == "temporal":
        changed["edges"][1]["relation"] = "follows"
    elif feature == "role":
        changed["nodes"][0]["role"] = "organization"
    elif feature == "issue":
        changed["issues"][0] = "priority"
    else:
        changed["edges"].pop()
    assert graph_key(graph) != graph_key(changed)


def test_symmetric_graphs_with_identical_local_counts_stay_distinct():
    cycle = _graph(["person"] * 6, [(i, (i + 1) % 6, "knows") for i in range(6)])
    triangles = _graph(["person"] * 6, [(0, 1, "knows"), (1, 2, "knows"), (2, 0, "knows"),
                                      (3, 4, "knows"), (4, 5, "knows"), (5, 3, "knows")])
    assert graph_key(cycle) == graph_key(_renamed(cycle, [1, 4, 5, 0, 3, 2]))
    assert graph_key(cycle) != graph_key(triangles)


def test_12_interchangeable_vertices_fit_the_search_budget():
    graph = _graph(["person"] * 12)
    assert graph_key(graph) == graph_key(_renamed(graph, list(reversed(range(12)))))


@pytest.mark.parametrize("graph", [
    {},
    _graph(["person"], [(0, 1, "knows")]),
    _graph(["person"], [(0, 0, "knows"), (0, 0, "knows")]),
    _graph(["person"] * 13),
    _graph(["person"], [(0, 0, f"relation-{i}") for i in range(65)]),
    _graph(["person"], issues=[f"issue-{i}" for i in range(17)]),
    _graph(["person"], issues=["issue", "issue"]),
    _graph(["person"], issues=[" "]),
    _graph(["person"], issues=["a" * 129]),
    _graph(["person"], issues=["\ud800"]),
    {"nodes": [{"id": "a", "role": "person"}, {"id": "a", "role": "event"}],
     "edges": [], "issues": []},
    {"nodes": [{"id": "a", "role": "person", "extra": "x"}], "edges": [], "issues": []},
    {"nodes": [], "edges": [{"src": "a", "dst": "a", "relation": True}], "issues": []},
])
def test_unsupported_graph_fails_closed(graph):
    with pytest.raises(ValueError):
        graph_key(graph)


def test_exhausted_canonical_search_fails_closed(monkeypatch):
    monkeypatch.setattr("research.v3.knowledge.family_graph._MAX_SEARCH_STATES", 1)
    graph = _graph(["person"] * 4, [(i, (i + 1) % 4, "knows") for i in range(4)])
    with pytest.raises(ValueError, match="search budget"):
        graph_key(graph)
