"""K07 internal academic metadata and original study drafts.

No PDF text, image, seed exposition or OCR excerpt is copied into the catalog.
Academic edges are teaching references. The Legal Corpus decides applicability.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import unicodedata

from .exclusions import grams, normalize
from .inventory import authorize, ensure_static_db, static_db, verify_sha
from .recovery import digest, git, load_json, no_links, publish, verify_plan


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE source (
 id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, revision TEXT NOT NULL,
 source_type TEXT NOT NULL CHECK(source_type IN ('academic','original_study','rubric')),
 review TEXT NOT NULL, rights_json TEXT NOT NULL
);
CREATE TABLE edition (
 id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES source,
 page_count INTEGER NOT NULL CHECK(page_count BETWEEN 1 AND 100000),
 pdf_sha256 TEXT NOT NULL
);
CREATE TABLE page (
 edition_id TEXT NOT NULL REFERENCES edition, pdf INTEGER NOT NULL CHECK(pdf > 0),
 printed TEXT, folio TEXT NOT NULL, width INTEGER NOT NULL CHECK(width > 0),
 height INTEGER NOT NULL CHECK(height > 0),
 PRIMARY KEY(edition_id,pdf)
);
CREATE TABLE node (
 id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES source,
 kind TEXT NOT NULL CHECK(kind IN ('chapter','section','family','concept','curriculum')),
 key TEXT NOT NULL, title TEXT NOT NULL, locator TEXT NOT NULL, row_sha256 TEXT NOT NULL,
 UNIQUE(source_id,kind,key)
);
CREATE TABLE semantic_edge (
 from_id TEXT NOT NULL REFERENCES node, to_id TEXT NOT NULL REFERENCES node,
 relation TEXT NOT NULL CHECK(relation IN ('contains','teaching_reference')),
 PRIMARY KEY(from_id,to_id,relation)
);
CREATE TABLE academic_law_edge (
 from_id TEXT NOT NULL REFERENCES node, target TEXT NOT NULL,
 relation TEXT NOT NULL CHECK(relation='teaching_reference'),
 status TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
 effective_from TEXT, effective_to TEXT, PRIMARY KEY(from_id,target)
);
CREATE TABLE draft_note (
 id TEXT PRIMARY KEY, document_json TEXT NOT NULL,
 review TEXT NOT NULL CHECK(review='PENDING')
);
CREATE TABLE draft_node_reference (
 note_id TEXT NOT NULL REFERENCES draft_note, node_id TEXT NOT NULL REFERENCES node,
 PRIMARY KEY(note_id,node_id)
);
CREATE TABLE draft_law_reference (
 note_id TEXT NOT NULL REFERENCES draft_note, target TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status='PENDING'), PRIMARY KEY(note_id,target)
);
CREATE INDEX note_ref_node ON draft_node_reference(node_id);
CREATE INDEX note_ref_law ON draft_law_reference(target);
CREATE VIRTUAL TABLE catalog_fts USING fts5(
 id UNINDEXED, title, tokenize='unicode61 remove_diacritics 2'
);
CREATE VIEW link_from_node AS SELECT * FROM semantic_edge;
CREATE VIEW link_to_node AS SELECT * FROM semantic_edge;
CREATE VIEW link_from_law AS SELECT * FROM academic_law_edge;
CREATE VIEW link_to_law AS SELECT * FROM academic_law_edge;
CREATE INDEX link_to_law_target ON academic_law_edge(target);
CREATE INDEX link_to_node_target ON semantic_edge(to_id);
"""

FOUNDATION = "44f2f5db6c670c2e6866373b7e626d57704a10b3"
SOURCE_FILES = {
    "F-LEARNING": "VietLawAssist_Cloud_V2/frontend/src/views/learning.json",
    "F-STUDY-CONCEPTS": "VietLawAssist_Cloud_V2/data/study_concepts.json",
    "F-CURRICULUM": "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_curriculum_2026.json",
}
POLICIES = "K07-academic/0.1"
OCR_FILE = Path("D:/VietLawData/textbook-c-20261213/release/textbook.sqlite")
REQUIRED_ACTIONS = ("read", "store")
TITLE_LIMIT = 500


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


def canonical_json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _hash(value):
    return sha256(canonical_json(value)).hexdigest()


def _is_sha(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


def _ids(items):
    by_id = {}
    for item in items:
        if not item["id"] or item["id"] in by_id:
            raise ValueError("duplicate or empty ID")
        by_id[item["id"]] = item
    return by_id


def _build_db(path, populate):
    no_links(path)
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".k07-", dir=path.parent) as directory:
        staged = Path(directory) / "database.sqlite"
        try:
            with closing(sqlite3.connect(staged)) as db, db:
                populate(db)
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("database foreign key check")
                if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise ValueError("database quick check")
        except sqlite3.IntegrityError as exc:
            raise ValueError("invalid catalog reference or row") from exc
        with staged.open("rb+") as file:
            os.fsync(file.fileno())
        if path.exists():
            raise FileExistsError(path)
        if os.name == "nt":
            staged.rename(path)
        else:
            os.link(staged, path)


def verify_projection(db):
    expected = Counter(map(tuple, db.execute("SELECT id,title FROM node")))
    observed = Counter(map(tuple, db.execute("SELECT id,title FROM catalog_fts")))
    if expected != observed or any(n != 1 for n in expected.values()):
        raise ValueError("FTS academic identity or title mismatch")
    return len(expected)


def metadata_permitted(row):
    rights = row.get("rights")
    if not isinstance(rights, dict):
        return False
    return authorize(rights, REQUIRED_ACTIONS, "inventory_metadata")


DRAFT_FIELDS = frozenset((
    "id", "title", "definition", "illustration", "counterexample", "study_guidance",
    "metadata_refs", "legal_refs", "origin", "language", "drafted_by", "review",
    "review_receipt", "training_permission", "rationale", "review_actions",
))


def build_catalog(path, payload):
    sources = _ids(payload["source"])
    editions = _ids(payload["edition"])
    nodes = _ids(payload["node"])
    note_ids = _ids(payload["note"])

    def populate(db):
        db.executescript(SCHEMA)
        for src in sorted(sources.values(), key=lambda item: item["id"]):
            if not metadata_permitted(src):
                raise ValueError("missing metadata permission")
            if not _is_sha(src["sha256"]):
                raise ValueError("invalid source digest")
            db.execute("INSERT INTO source VALUES (?, ?, ?, ?, ?, ?)",
                       (src["id"], src["sha256"], src["revision"], src["source_type"],
                        src["review"], canonical_json(src["rights"]).decode()))
        for ed in sorted(editions.values(), key=lambda item: item["id"]):
            if (type(ed["page_count"]) is not int
                    or sources.get(ed["source_id"],{}).get("source_type")!="academic"):
                raise ValueError("edition source")
            if not _is_sha(ed["pdf_sha256"]):
                raise ValueError("invalid PDF digest")
            db.execute("INSERT INTO edition VALUES (?, ?, ?, ?)",
                       (ed["id"], ed["source_id"], ed["page_count"], ed["pdf_sha256"]))
        for page in sorted(payload["page"], key=lambda row: (row["edition_id"], row["pdf"])):
            if (page["edition_id"] not in editions or type(page["pdf"]) is not int
                    or not 1 <= page["pdf"] <= editions[page["edition_id"]]["page_count"]
                    or any(type(page[k]) is not int or page[k]<=0 for k in ("width","height"))
                    or (page["printed"] is not None and
                        (not isinstance(page["printed"],str) or not page["printed"].strip()))):
                raise ValueError("invalid edition or page")
            db.execute("INSERT INTO page VALUES (?, ?, ?, ?, ?, ?)",
                       (page["edition_id"], page["pdf"], page["printed"], page["folio"],
                        page["width"], page["height"]))
        for node in sorted(nodes.values(), key=lambda item: item["id"]):
            if sources.get(node["source_id"],{}).get("source_type") not in ("academic","original_study"):
                raise ValueError("reference outside study namespace")
            if (not _is_sha(node["row_sha256"]) or not node["locator"].startswith("/")
                    or not 1 <= len(node["title"]) <= TITLE_LIMIT):
                raise ValueError("invalid metadata locator")
            record = (node["id"], node["source_id"], node["kind"], node["key"], _nfc(node["title"]),
                      node["locator"], node["row_sha256"])
            db.execute("INSERT INTO node VALUES (?, ?, ?, ?, ?, ?, ?)", record)
            db.execute("INSERT INTO catalog_fts VALUES (?, ?)", (node["id"], _nfc(node["title"])))
        for link in sorted(payload["edge"], key=lambda row: (row["from_id"], row["to_id"], row["relation"])):
            db.execute("INSERT INTO semantic_edge VALUES (?, ?, ?)",
                       (link["from_id"], link["to_id"], link["relation"]))
        for edge in sorted(payload["law"], key=lambda row: (row["from_id"], row["target"])):
            if not _is_sha(edge["evidence_sha256"]):
                raise ValueError("invalid law reference evidence")
            db.execute("INSERT INTO academic_law_edge VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (edge["from_id"], edge["target"], edge["relation"], edge["status"],
                        edge["evidence_sha256"], edge["effective_from"], edge["effective_to"]))
        for note in sorted(note_ids.values(), key=lambda item: item["id"]):
            if (set(note)-DRAFT_FIELDS or note.get("review_receipt") is not None
                    or note.get("training_permission","UNKNOWN")!="UNKNOWN"
                    or note["origin"] != "original_study"):
                raise ValueError("draft origin")
            db.execute("INSERT INTO draft_note VALUES (?, ?, ?)",
                       (note["id"], canonical_json(note).decode(), note["review"]))
            for target in sorted(note["metadata_refs"]):
                db.execute("INSERT INTO draft_node_reference VALUES (?, ?)", (note["id"], target))
            for target in sorted(note["legal_refs"]):
                if not re.fullmatch(r"[A-Z0-9]+:[0-9]+[a-z]?(?::[0-9]+[a-z]?)*", target):
                    raise ValueError("invalid law locator")
                db.execute("INSERT INTO draft_law_reference VALUES (?, ?, 'PENDING')",
                           (note["id"], target))
        db.execute("INSERT INTO catalog_fts(catalog_fts) VALUES ('integrity-check')")
        verify_projection(db)

    _build_db(path, populate)


@contextmanager
def open_catalog(path):
    ensure_static_db(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        yield db


def lookup(db, text, limit=10):
    """Return owner-local metadata. MATCH receives literal tokens only."""
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit")
    terms = re.findall(r"[^\W_]+", _nfc(text)[:500])
    if not terms:
        return []
    match = " AND ".join('"' + term + '"' for term in terms[:20])
    return [dict(row) for row in db.execute(
        """SELECT node.id,node.kind,node.title,node.source_id,node.locator
           FROM catalog_fts JOIN node ON node.id=catalog_fts.id
           WHERE catalog_fts MATCH ? ORDER BY bm25(catalog_fts),node.id LIMIT ?""",
        (match, limit))]


def check_citation(location, payload, *, confirmed=None):
    """Page output requires externally verified review, edition and scoped rights."""
    if location.get("source_type") not in {"academic", "original_study"}:
        return {"level": "none"}
    try:
        edition = _ids(payload["edition"]).get(location.get("edition_id"))
        source = _ids(payload["source"]).get(edition["source_id"]) if edition else None
    except (KeyError, TypeError, ValueError):
        return {"level": "none"}
    if (not source or source["source_type"]!=location["source_type"]
            or location.get("source_id",source["id"])!=source["id"]
            or not _is_sha(edition["pdf_sha256"]) or location.get("pdf_sha256")!=edition["pdf_sha256"]
            or type(edition["page_count"]) is not int or type(location.get("pdf")) is not int
            or not 1<=location["pdf"]<=edition["page_count"]):
        return {"level": "none"}
    pages = [p for p in payload["page"]
             if (p["edition_id"],p["pdf"])==(edition["id"],location["pdf"])]
    if len(pages)!=1:
        return {"level": "none"}
    page=pages[0]
    if (page["printed"]!=location.get("printed") or type(page["pdf"]) is not int
            or any(type(page[k]) is not int or page[k]<=0 for k in ("width","height"))
            or (page["printed"] is not None and
                (type(page["printed"]) is not str or not page["printed"].strip()))):
        return {"level": "none"}
    bbox = location.get("bbox")
    if bbox is not None and (not isinstance(bbox, (list, tuple)) or len(bbox) != 4
                             or not all(type(v) in {float, int} for v in bbox)
                             or not (0 <= bbox[0] < bbox[2] <= page["width"]
                                     and 0 <= bbox[1] < bbox[3] <= page["height"])):
        return {"level": "none"}
    if location.get("review") != "APPROVED" or not _confirmed(confirmed,location):
        return {"level": "section"}
    result = {"level": "page", "pdf": page["pdf"]}
    if page["printed"] is not None and page["folio"] == "visual_match":
        result["printed"] = page["printed"]
    return result


def _confirmed(verifier, record):
    if not callable(verifier):
        return False
    try:
        candidate = deepcopy(record)
        before = canonical_json(candidate)
        return verifier(candidate) is True and canonical_json(candidate)==before==canonical_json(record)
    except Exception:
        return False


def link_as_of(link, when, *, verified=None):
    from .legal import civil_date
    if (link.get("relation")!="teaching_reference" or link.get("status")!="VERIFIED"
            or type(when) is not date or "effective_to" not in link):
        return False
    try:
        start=civil_date(link["effective_from"])
        end=None if link["effective_to"] is None else civil_date(link["effective_to"])
        return start<=when and (end is None or when<end) and _confirmed(verified,link)
    except (KeyError, TypeError, ValueError):
        return False


def build_release_index(path, notes, *, verified=None):
    """Prepare a candidate index only from externally approved original study notes."""
    fields = ("definition", "illustration", "counterexample", "study_guidance")
    notes = tuple(deepcopy(item) for item in notes)
    if not notes:
        raise ValueError("empty approved set")
    for note in _ids(notes).values():
        if (note.get("origin") != "original_study" or note.get("review") != "APPROVED"
                or not _is_sha(note.get("review_receipt")) or not _confirmed(verified,note)
                or not all(isinstance(note.get(field), str) and note[field].strip()
                           and _nfc(note[field]) == note[field] for field in fields)):
            raise ValueError("rights or review missing")

    def populate(db):
        db.execute("CREATE VIRTUAL TABLE study USING fts5(id UNINDEXED, definition, illustration,"
                   "counterexample, study_guidance, tokenize='unicode61 remove_diacritics 2')")
        for note in sorted(notes, key=lambda row: row["id"]):
            db.execute("INSERT INTO study VALUES (?, ?, ?, ?, ?)",
                       (note["id"], *(note[field] for field in fields)))

        db.execute("INSERT INTO study(study) VALUES ('integrity-check')")
        actual = db.execute("SELECT id,definition,illustration,counterexample,study_guidance FROM study ORDER BY id")
        if list(actual)!=sorted((note["id"],*(note[field] for field in fields)) for note in notes):
            raise ValueError("approved study content mismatch")

    _build_db(path, populate)


def review_duplicate(text, authorized_comparison):
    """Exact and five-word similarity checks on already authorized text."""
    norm = normalize(text)
    left = grams(norm)
    flags = set()
    for entry in authorized_comparison:
        check = normalize(entry)
        if norm and norm == check:
            flags.add("EXACT")
        right = grams(check)
        if left and right and len(left & right) / len(left | right) >= .8:
            flags.add("NEAR")
    return sorted(flags)


def _make_node(group, kind, key, title, locator, source_row):
    identity = f"{group}:{kind}:{key}"
    return dict(id=identity, source_id=group, kind=kind, key=str(key), title=_nfc(title),
                locator=locator, row_sha256=_hash(source_row))


def _metadata_nodes(data):
    nodes, edges, laws = [], [], []
    group = "F-LEARNING"
    for c, ch in enumerate(data[group]["chapters"]):
        chap = _make_node(group, "chapter", ch["number"], ch["title"], f"/chapters/{c}", ch)
        nodes.append(chap)
        section_ids = {section["id"] for section in ch["sections"]}
        for i, section in enumerate(ch["sections"]):
            key = section["id"]
            row = _make_node(group, "section", key, section["title"],
                             f"/chapters/{c}/sections/{i}", section)
            nodes.append(row)
            prefix = key.rsplit(".", 1)[0] if "." in key else None
            parent = f"{group}:section:{prefix}" if prefix in section_ids else chap["id"]
            edges.append({"from_id": parent, "to_id": row["id"], "relation": "contains"})
    group = "F-CURRICULUM"
    units = {}
    for i, unit in enumerate(data[group]["units"]):
        code = unit["unit_code"]
        row = _make_node(group, "curriculum", code, unit["section_title"], f"/units/{i}", unit)
        units[code] = row["id"]
        nodes.append(row)
    group = "F-STUDY-CONCEPTS"
    concept_data = data[group]
    family_ids = {}
    for key, family in concept_data["families"].items():
        row = _make_node(group, "family", key, key, f"/families/{key}", family)
        family_ids[key] = row["id"]
        nodes.append(row)
    for i, concept in enumerate(concept_data["concepts"]):
        row = _make_node(group, "concept", concept["key"], concept["term"], f"/concepts/{i}", concept)
        nodes.append(row)
        edges.append({"from_id": family_ids[concept["family"]], "to_id": row["id"], "relation": "contains"})
        for ref in concept["refs"]:
            meta = concept_data["sources"][ref[0]]
            if "unit_code" in meta:
                edges.append({"from_id": row["id"], "to_id": units[meta["unit_code"]],
                              "relation": "teaching_reference"})
            elif meta.get("law") and len(ref) > 1 and type(ref[1]) is int:
                target = ":".join(str(value) for value in [meta["law"], *ref[1:]])
                laws.append(dict(from_id=row["id"], target=target, relation="teaching_reference",
                                 status="PENDING", evidence_sha256=row["row_sha256"],
                                 effective_from=None, effective_to=None))
    return nodes, edges, laws


OCR_METADATA_COLUMNS = {
    "edition": {"id", "source_sha256", "year", "isbn", "rights_status", "edition"},
    "pages": {"pdf", "printed", "folio_status", "width", "height", "edition_id"},
    "provenance": {"review", "chunk_id"},
    "spans": {"chunk_id", "pdf", "printed", "first_line", "last_line", "x0", "y0", "x1", "y1"},
    "chapters": {"chapter", "pdf_start", "pdf_end"},
    "sections": {"start_pdf"},
    "corpus_metadata": {"key", "value"},
    "concepts": set(),
    "articles": set(),
    "article_clauses": set(),
    "textbook_chunks": set(),
}


def metadata_authorizer(action, first, second, database, trigger):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if (action == sqlite3.SQLITE_READ and first in OCR_METADATA_COLUMNS
            and ((database in {None, "main"} and second == "")
                 or (database == "main" and second in OCR_METADATA_COLUMNS[first]))):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and second == "count":
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def span_errors(db):
    """A nullable printed folio is valid. Required coordinates and both joins must exist."""
    errors = {}
    errors["invalid_span"] = db.execute("""
        SELECT COUNT(*) FROM spans s LEFT JOIN pages p ON p.pdf=s.pdf
        WHERE p.pdf IS NULL OR s.printed IS NOT p.printed
           OR s.first_line IS NULL OR s.last_line IS NULL OR s.first_line<0 OR s.first_line>s.last_line
           OR s.x0 IS NULL OR s.x1 IS NULL OR s.y0 IS NULL OR s.y1 IS NULL
           OR p.width IS NULL OR p.height IS NULL
           OR NOT(s.x0>=0 AND s.y0>=0 AND s.x0<s.x1 AND s.y0<s.y1 AND s.x1<=p.width AND s.y1<=p.height)
    """).fetchone()[0]
    errors["orphan_span"] = db.execute("""
        SELECT COUNT(*) FROM spans s LEFT JOIN provenance v ON v.chunk_id=s.chunk_id
        WHERE v.chunk_id IS NULL
    """).fetchone()[0]
    errors["orphan_provenance"] = db.execute("""
        SELECT COUNT(*) FROM provenance v LEFT JOIN spans s ON v.chunk_id=s.chunk_id
        WHERE s.chunk_id IS NULL
    """).fetchone()[0]
    return errors


def _ocr_metadata(path, expected, pdf_sha):
    with static_db(path, expected) as (db, _):
        db.set_authorizer(metadata_authorizer)
        ed = db.execute("SELECT id,source_sha256,year,isbn,rights_status,edition FROM edition").fetchall()
        if len(ed) != 1 or ed[0][1] != pdf_sha:
            raise ValueError("edition mismatch")
        edition, observed_source_sha, year, isbn, original_status, statement = ed[0]
        rows = db.execute("""
            SELECT pdf,printed,folio_status,width,height,edition_id FROM pages ORDER BY pdf
        """).fetchall()
        if [row[0] for row in rows] != list(range(1, 299)) or any(row[-1] != edition for row in rows):
            raise ValueError("page continuity or edition mismatch")
        pages = [dict(pdf=r[0], printed=str(r[1]) if r[1] is not None else None, folio=r[2],
                      width=r[3], height=r[4], edition_id=edition) for r in rows]
        statuses = dict(db.execute("SELECT review,COUNT(*) FROM provenance GROUP BY review"))
        quarantined_ids = [r[0] for r in db.execute("SELECT chunk_id FROM provenance ORDER BY chunk_id")]
        counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
                  ("pages", "chapters", "sections", "spans", "provenance", "concepts",
                   "articles", "article_clauses", "textbook_chunks")}
        errors = span_errors(db)
        errors["provenance_count"] = counts["provenance"] - len(set(quarantined_ids))
        ranges = [list(v) for v in db.execute("SELECT chapter,pdf_start,pdf_end FROM chapters ORDER BY chapter")]
        section_count_linked = db.execute("""
            SELECT COUNT(*) FROM sections s JOIN pages p ON p.pdf=s.start_pdf
        """).fetchone()[0]
        errors["bad_section_page"] = counts["sections"] - section_count_linked
        agreement_metadata = dict(db.execute(
            "SELECT key,value FROM corpus_metadata WHERE key IN ('source_sha256','schema_version','corpus_sha256')"
        ).fetchall())
    if any(errors.values()):
        raise ValueError("invalid OCR location metadata")
    return (dict(id=edition, source_id="TEXTBOOK-OCR", pdf_sha256=observed_source_sha, page_count=len(pages)),
            pages,
            dict(year=year, isbn=isbn, edition_statement=statement, source_rights_status=original_status,
                 counts=counts, checked_technical_metadata=agreement_metadata, review_counts=statuses,
                 without_printed_number=sum(p["printed"] is None for p in pages),
                 raw_content_copied=0, errors=errors, chapter_ranges_pdf=ranges,
                 quarantined_segment_ids=quarantined_ids))


def _verified_dependencies(base, foundation):
    plan = base / "02-planning"
    verify_plan(plan)
    if git(foundation, "rev-parse", "HEAD") != FOUNDATION:
        raise ValueError("Foundation drift")
    state = load_json(base / "03-knowledge/STATE.json")
    if state["owner"] != "03" or state["foundation_sha"] != FOUNDATION:
        raise ValueError("owner drift")
    references = {}
    for k in ("K01", "K04", "K05"):
        item = state["tasks"][k]
        if item["state"] != "PASS" or not re.fullmatch(r"[0-9]{3,}", item.get("attempt", "")):
            raise ValueError("dependency missing")
        receipt = base / "coordination/03" / k / item["attempt"] / "receipt.json"
        no_links(receipt)
        if digest(receipt) != item["receipt_sha256"] or load_json(receipt)["state"] != "PASS":
            raise ValueError("dependency receipt drift")
        references[k] = load_json(receipt)
    return references


def build(base, foundation):
    refs = _verified_dependencies(base, foundation)
    owner = base / "03-knowledge"
    inventory = owner / "inventory-rights.json"
    inventory_sha = digest(inventory)
    inventory_receipt = [e for e in refs["K01"]["outputs"]
                         if e["path"] == "03-knowledge/inventory-rights.json"]
    if len(inventory_receipt) != 1 or inventory_receipt[0]["sha256"] != inventory_sha:
        raise ValueError("inventory drift")
    inventory_doc = load_json(inventory)
    pins = {item["source_id"]: item for item in inventory_doc["sources"]}
    data, sources = {}, []
    for group, filename in SOURCE_FILES.items():
        row = pins[group]
        if not authorize(row["rights"], REQUIRED_ACTIONS, "inventory_metadata"):
            raise ValueError("academic metadata rights")
        path = foundation / filename
        file_pin = row["sha256"]
        verify_sha(path, file_pin)
        with path.open("rb") as file:
            data[group] = json.load(file)
        verify_sha(path, file_pin)
        sources.append(dict(id=group, sha256=file_pin, revision=row["version"],
                            source_type="academic", review="PENDING", rights=row["rights"]))
    pdf = pins["TEXTBOOK-PDF"]
    ocr = pins["TEXTBOOK-OCR"]
    if not authorize(ocr["rights"], REQUIRED_ACTIONS, "inventory_metadata"):
        raise ValueError("OCR metadata rights")
    sources.append(dict(id="TEXTBOOK-OCR", sha256=ocr["sha256"], revision=ocr["version"],
                        source_type="academic", review="PENDING", rights=ocr["rights"]))
    edition, pages, audit = _ocr_metadata(OCR_FILE, ocr["sha256"], pdf["expected_sha256"])
    audit.update(pdf_reference_sha256=pdf["expected_sha256"], pdf_opened=False,
                 bibliography=pdf["bibliography"], approval="PENDING",
                 scope="local metadata only", inventory_sha256=inventory_sha)
    nodes, edges, laws = _metadata_nodes(data)
    counts = Counter(x["kind"] for x in nodes)
    if counts != {"chapter": 7, "section": 185, "family": 26, "concept": 57, "curriculum": 71}:
        raise ValueError("metadata counts")
    drafts_file = owner / "drafts/academic/notes.json"
    drafts_doc = load_json(drafts_file)
    notes = drafts_doc["notes"]
    for note in notes:
        if (note["review"] != "PENDING" or note["review_receipt"] is not None
                or note.get("training_permission") != "UNKNOWN"):
            raise ValueError("unexpected note approval")
    permitted_texts = [note[field] for note in notes for field in
                       ("definition", "illustration", "counterexample", "study_guidance")]
    audit["draft_only_overlap_signals"] = sum(bool(review_duplicate(x, permitted_texts[:i]))
                                               for i, x in enumerate(permitted_texts))
    audit["rights_evidence"] = inventory_doc["evidence"]["TEXTBOOK-RIGHTS"]
    audit["not_run"] = ["visual_page_review", "OCR similarity on actual content",
                        "reviewed mapping between print and F learning headings",
                        "independent human reviews and permissions"]
    audit["source_scope"] = {"foundation": "inventory metadata only",
                             "ocr": "metadata only", "original_study": "private pending draft"}
    audit["counts"]["eligible_for_pilot"] = 0
    if audit["counts"]["articles"] or audit["counts"]["article_clauses"]:
        raise ValueError("legal rows in OCR")
    draft_root = owner / "academic-snapshot"
    no_links(draft_root)
    if draft_root.exists() or (owner / "edition-audit.json").exists():
        raise FileExistsError("academic artifacts already present")
    with TemporaryDirectory(prefix=".K07-", dir=owner) as temporary:
        staging = Path(temporary) / "academic-snapshot"
        catalog_file = staging / "academic.sqlite"
        build_catalog(catalog_file, dict(source=sources, edition=[edition], page=pages, node=nodes,
                                         edge=edges, law=laws, note=notes))
        with open_catalog(catalog_file) as db:
            hits = len(lookup(db, "pháp luật", limit=50))
            if not hits:
                raise ValueError("Vietnamese index returned no academic metadata")
        manifest = dict(artifact="academic", scope="local metadata and original draft only",
                        status="DRAFT_BLOCKED_REVIEW_AND_RIGHTS", schema_version=POLICIES,
                        as_of_utc=datetime.now(timezone.utc).isoformat(), owner="03",
                        sqlite_version=sqlite3.sqlite_version, no_raw_ocr=True, no_release=True,
                        sources=[{k: v for k, v in s.items() if k != "rights"} for s in sources],
                        inventory_sha256=inventory_sha, original_drafts_sha256=digest(drafts_file),
                        counts=dict(counts, metadata_edges=len(edges),
                                    teaching_edges=sum(edge["relation"] == "teaching_reference"
                                                       for edge in edges),
                                    law_pointers=len(laws),
                                    private_draft_notes=len(notes), eligible_for_pilot=0),
                        fts=dict(engine="unicode61 remove_diacritics 2", coverage="metadata titles only",
                                 vietnamese_probe_matches=hits),
                        files={"academic.sqlite":{"bytes":catalog_file.stat().st_size,
                                                  "sha256":digest(catalog_file)}})
        publish(staging / "MANIFEST.json", manifest)
        staging.rename(draft_root)
    publish(owner / "edition-audit.json", audit)
    return {"counts": manifest["counts"], "audit_counts": audit["counts"],
            "review_counts": audit["review_counts"], "errors": audit["errors"],
            "manifest_sha256": digest(draft_root / "MANIFEST.json")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--foundation", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.foundation), ensure_ascii=False))


if __name__ == "__main__":
    main()
