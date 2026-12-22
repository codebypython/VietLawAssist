"""Reproduce the K07 learning coverage audit using pinned metadata only."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from unicodedata import normalize

from .academic import SOURCE_FILES, _hash
from .academic_trace import CATALOG, CAT_PIN, SPEC_PIN, TOPICS, _pinned_json, _require_metadata
from .inventory import static_db
from .recovery import checked_path, finite, require, unique

MANIFEST = "academic-snapshot/MANIFEST.json"
TARGET_KINDS = ("section", "concept", "family", "curriculum")


def _label_index(records):
    index = defaultdict(dict)
    for node_id, labels in records.items():
        for label, locator in labels:
            key = normalize("NFC", " ".join(label.split()).casefold())
            if key:
                index[key].setdefault(node_id, locator)
    return index


def exact_pairs(left, right):
    """Find unique full-label correspondences without dropping Vietnamese accents."""
    left_index = _label_index(left)
    right_index = _label_index(right)
    pairs = {}
    for key in sorted(left_index.keys() & right_index.keys()):
        if len(left_index[key]) == len(right_index[key]) == 1:
            (from_id, from_locator), = left_index[key].items()
            (to_id, to_locator), = right_index[key].items()
            pairs.setdefault((from_id, to_id), (from_id, to_id, from_locator, to_locator))
    return sorted(pairs.values())


def _read_source(path, expected):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == expected, f"source digest differs: {path.name}")
    return json.loads(raw, object_pairs_hook=unique, parse_float=finite,
                      parse_constant=lambda _: require(False, "nonfinite number"))


def _metadata_labels(documents, nodes):
    learning, study, curriculum = (documents[key] for key in SOURCE_FILES)
    labels = defaultdict(dict)
    for chapter_index, chapter in enumerate(learning["chapters"]):
        for section_index, section in enumerate(chapter["sections"]):
            node_id = f"F-LEARNING:section:{section['id']}"
            node = nodes[node_id]
            locator = f"/chapters/{chapter_index}/sections/{section_index}"
            require(node["locator"] == locator and node["row_sha256"] == _hash(section),
                    f"section metadata drift: {node_id}")
            labels["section"][node_id] = [(section["title"], locator + "/title")]
    for index, concept in enumerate(study["concepts"]):
        node_id = f"F-STUDY-CONCEPTS:concept:{concept['key']}"
        node = nodes[node_id]
        locator = f"/concepts/{index}"
        require(node["locator"] == locator and node["row_sha256"] == _hash(concept),
                f"concept metadata drift: {node_id}")
        labels["concept"][node_id] = [(concept["term"], locator + "/term")] + [
            (alias, f"{locator}/aliases/{alias_index}")
            for alias_index, alias in enumerate(concept["aliases"])
        ]
    for index, unit in enumerate(curriculum["units"]):
        node_id = f"F-CURRICULUM:curriculum:{unit['unit_code']}"
        node = nodes[node_id]
        locator = f"/units/{index}"
        require(node["locator"] == locator and node["row_sha256"] == _hash(unit),
                f"curriculum metadata drift: {node_id}")
        labels["curriculum"][node_id] = [(unit["section_title"], locator + "/section_title")]
    return labels


def _link(from_id, to_id, basis, from_locator, to_locator):
    return {
        "from_id": from_id, "to_id": to_id, "basis": basis, "status": "PENDING_REVIEW",
        "from_locator": from_locator, "to_locator": to_locator,
    }


def _registered_references(study):
    references = {}
    for index, concept in enumerate(study["concepts"]):
        from_id = f"F-STUDY-CONCEPTS:concept:{concept['key']}"
        for ref_index, (source, *_) in enumerate(concept["refs"]):
            unit = study["sources"][source].get("unit_code")
            if unit is not None:
                to_id = f"F-CURRICULUM:curriculum:{unit}"
                require((from_id, to_id) not in references, "duplicate teaching reference")
                source_key = source.replace("~", "~0").replace("/", "~1")
                references[from_id, to_id] = (
                    f"/concepts/{index}/refs/{ref_index}/0", f"/sources/{source_key}/unit_code"
                )
    return references


def _existing_links(nodes, edges, references):
    links = []
    families = {}
    for from_id, to_id, relation in edges:
        kinds = (nodes[from_id]["kind"], nodes[to_id]["kind"])
        if kinds == ("family", "concept") and relation == "contains":
            require(to_id not in families, f"duplicate family: {to_id}")
            families[to_id] = from_id
        if relation == "teaching_reference":
            require(kinds == ("concept", "curriculum"), "unexpected teaching reference direction")
            ref_locator, source_locator = references[from_id, to_id]
            item = _link(from_id, to_id, "REGISTERED_TEACHING_REFERENCE",
                         ref_locator, nodes[to_id]["locator"] + "/unit_code")
            item["source_registry_locator"] = source_locator
            links.append(item)
    require({(link["from_id"], link["to_id"]) for link in links} == references.keys(),
            "teaching references differ from catalog")
    units = {node["locator"]: key for key, node in nodes.items() if node["kind"] == "curriculum"}
    for index, lesson_keys in sorted(TOPICS.items()):
        unit_id = units[f"/units/{index}"]
        for key in lesson_keys.split():
            lesson_id = f"F-LEARNING:section:{key}"
            item = _link(lesson_id, unit_id, "EXISTING_TOPIC_ROUTE",
                         nodes[lesson_id]["locator"] + "/id", nodes[unit_id]["locator"] + "/unit_code")
            item["topic_index"] = index
            links.append(item)
    return links, families


def _exact_candidates(labels, existing):
    existing_pairs = {(item["from_id"], item["to_id"]) for item in existing}
    relationships = (("section", "curriculum"), ("concept", "section"), ("concept", "curriculum"))
    return [
        _link(from_id, to_id, "EXACT_LABEL", from_locator, to_locator)
        for source, target in relationships
        for from_id, to_id, from_locator, to_locator in exact_pairs(labels[source], labels[target])
        if (from_id, to_id) not in existing_pairs
    ]


def _linked_ids(links, families):
    linked = {link[side] for link in links for side in ("from_id", "to_id")}
    return linked | {family for concept, family in families.items() if concept in linked}


def _coverage(ids, existing, with_candidates):
    return {
        "total": len(ids),
        "existing_linked": len(ids & existing),
        "existing_gaps": sorted(ids - existing),
        "linked_with_candidates": len(ids & with_candidates),
        "gaps": sorted(ids - with_candidates),
    }


def verify(home, workspace):
    """Return the stable audit, routing review by record ID and JSON pointer."""
    home, workspace = Path(home).absolute(), Path(workspace).absolute()
    manifest = _pinned_json(checked_path(home, MANIFEST), SPEC_PIN)
    require(manifest["files"]["academic.sqlite"]["sha256"] == CAT_PIN, "catalog pin differs")
    sources = {row["id"]: row for row in manifest["sources"]}
    with static_db(checked_path(home, CATALOG), CAT_PIN) as (db, _):
        _require_metadata(db)
        require(not db.execute("PRAGMA foreign_key_check").fetchone(), "invalid catalog links")
        nodes = {
            row[0]: dict(kind=row[1], source_id=row[2], locator=row[3], row_sha256=row[4])
            for row in db.execute("SELECT id,kind,source_id,locator,row_sha256 FROM node ORDER BY id")
        }
        edges = db.execute(
            "SELECT from_id,to_id,relation FROM semantic_edge ORDER BY from_id,to_id,relation"
        ).fetchall()
    documents = {
        source: _read_source(checked_path(workspace, location), sources[source]["sha256"])
        for source, location in SOURCE_FILES.items()
    }
    existing, families = _existing_links(
        nodes, edges, _registered_references(documents["F-STUDY-CONCEPTS"])
    )
    labels = _metadata_labels(documents, nodes)
    candidates = _exact_candidates(labels, existing)
    links = sorted(existing + candidates, key=lambda item: (item["from_id"], item["to_id"]))
    before = _linked_ids(existing, families)
    after = _linked_ids(links, families)
    coverage = {
        kind: _coverage({key for key, node in nodes.items() if node["kind"] == kind}, before, after)
        for kind in TARGET_KINDS
    }
    by_chapter = {}
    for index, chapter in enumerate(documents["F-LEARNING"]["chapters"]):
        prefix = f"/chapters/{index}/sections/"
        ids = {key for key, node in nodes.items()
               if node["kind"] == "section" and node["locator"].startswith(prefix)}
        by_chapter[str(chapter["number"])] = _coverage(ids, before, after)
    return {
        "schema": "K07-academic-coverage/1",
        "status": "PENDING_REVIEW",
        "citation_allowed": False,
        "release_eligible": False,
        "scope": "LOCAL_STUDY_METADATA",
        "coverage_rule": "Cross-inventory links only. Family coverage follows linked member concepts.",
        "inputs": {
            "owner": {MANIFEST: SPEC_PIN, CATALOG: CAT_PIN},
            "workspace": {path: sources[key]["sha256"] for key, path in SOURCE_FILES.items()},
        },
        "coverage": coverage,
        "sections_by_chapter": by_chapter,
        "section_review_order_by_gap_count": sorted(
            by_chapter, key=lambda chapter: (-len(by_chapter[chapter]["gaps"]), int(chapter))
        ),
        "links_by_basis": dict(sorted(Counter(row["basis"] for row in links).items())),
        "topic_routes": {
            "path": "research/v3/knowledge/academic_trace.py",
            "symbol": "TOPICS",
            "mapping_sha256": _hash(TOPICS),
        },
        "family_by_concept": dict(sorted(families.items())),
        "nodes": {key: node for key, node in nodes.items() if node["kind"] in TARGET_KINDS},
        "links": links,
    }
