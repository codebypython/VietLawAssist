"""Build and search the pinned V3 academic corpus independently of statutory law."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import unicodedata

STUDY = "F-LEARNING"
BOOK = "textbook_2023"
STUDY_SHA = "f53711c5a8010fef3656ca2e8c5b3d376dc1e7b893dfb7bf68c61e6e224ffd8a"
BOOK_DB_SHA = "89c1b3a598aa4243989600525a2c3f1b4f85af6139305c1792bf0095494e3cd7"
BOOK_PDF_SHA = "021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff"
STUDY_PATH = Path("VietLawAssist_Cloud_V2/frontend/src/views/learning.json")
EXPECTED = {"chapter": 7, "page": 298, "section": 185, "study": 185, "ocr": 1348, "span": 1534}
MIN_CONFIDENCE = 85
WORDS = re.compile(r"[^\W_]+")
KEY = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")
ENCODING_ERROR = re.compile(r"[\uFFFD\uFEFF]|(?:Ã|Â|Ä|Æ|á[º»])[\u0080-\u00BF]")
PII = {
    "possible_email": re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
    "possible_telephone": re.compile(r"(?<![A-Za-z0-9])(?:\+84|0)(?:[ .-]?\d){9}(?!\d)"),
    "possible_personal_id": re.compile(r"(?<!\d)\d{12}(?!\d)"),
}
STOP = set("ai anh ban bi bo cac cai cho co cua da dang de den do duoc em gi hay hoac khi "
           "la lam mot nao nay nen neu nhung qua ra rang roi sao se su tai theo thi toi tren trong "
           "tu va vao ve vi voi".split())
DDL = """
PRAGMA foreign_keys = ON;
PRAGMA user_version = 1;
CREATE TABLE source(
    source_id TEXT PRIMARY KEY, title TEXT NOT NULL, edition TEXT NOT NULL,
    input_sha256 TEXT NOT NULL, source_sha256 TEXT NOT NULL
);
CREATE TABLE chapter(
    chapter INTEGER PRIMARY KEY, title TEXT NOT NULL, pdf_start INTEGER NOT NULL,
    pdf_end INTEGER NOT NULL, overview TEXT NOT NULL
);
CREATE TABLE page(
    pdf INTEGER PRIMARY KEY, printed INTEGER, folio_status TEXT NOT NULL, kind TEXT NOT NULL,
    width INTEGER NOT NULL, height INTEGER NOT NULL, image_sha256 TEXT NOT NULL
);
CREATE TABLE section(
    section_id TEXT PRIMARY KEY, chapter INTEGER REFERENCES chapter(chapter),
    title TEXT NOT NULL, parent TEXT REFERENCES section(section_id) DEFERRABLE INITIALLY DEFERRED,
    toc_number TEXT, pdf_start INTEGER NOT NULL REFERENCES page(pdf), pdf_end INTEGER NOT NULL REFERENCES page(pdf)
);
CREATE TABLE document(
    rowid INTEGER PRIMARY KEY, doc_id TEXT UNIQUE NOT NULL, source_id TEXT NOT NULL REFERENCES source(source_id),
    section_id TEXT NOT NULL REFERENCES section(section_id), title TEXT NOT NULL,
    content TEXT NOT NULL, keywords TEXT NOT NULL, content_sha256 TEXT NOT NULL,
    review_status TEXT NOT NULL, ocr_confidence REAL, flags TEXT NOT NULL,
    eligible INTEGER NOT NULL CHECK(eligible IN (0,1))
);
CREATE INDEX entry_section ON document(section_id, source_id);
CREATE TABLE span(
    doc_id TEXT NOT NULL REFERENCES document(doc_id), seq INTEGER NOT NULL,
    pdf INTEGER NOT NULL REFERENCES page(pdf), first_line INTEGER NOT NULL, last_line INTEGER NOT NULL,
    x0 INTEGER NOT NULL, y0 INTEGER NOT NULL, x1 INTEGER NOT NULL, y1 INTEGER NOT NULL,
    PRIMARY KEY(doc_id, seq)
);
CREATE TABLE unverified_teaching_law_pointer(
    doc_id TEXT NOT NULL REFERENCES document(doc_id), char_offset INTEGER NOT NULL,
    phrase TEXT NOT NULL, article TEXT NOT NULL, instrument_hint TEXT,
    PRIMARY KEY(doc_id, char_offset, article)
);
CREATE VIRTUAL TABLE academic_fts USING fts5(
    title, content, keywords, tokenize='unicode61 remove_diacritics 2'
);
"""


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def text_sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _text(value):
    _require(isinstance(value, str) and bool(value.strip()), "Expected nonempty academic text")
    return unicodedata.normalize("NFC", value).strip()


def scan_text(value):
    problems = []
    if ENCODING_ERROR.search(value) or any(
        unicodedata.category(char) in {"Cc", "Cf", "Cs"} and char not in "\n\r\t" for char in value
    ):
        problems.append("invalid_or_corrupted_text")
    problems.extend(label for label, pattern in PII.items() if pattern.search(value))
    return problems


def _readonly(path):
    db = sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only = ON")
    return db


def _locations(db, book, study):
    chapters = {chapter["number"]: chapter for chapter in study["chapters"]}
    entries = [(section, chapter) for chapter, data in chapters.items() for section in data["sections"]]
    notes = {section["id"]: (section, chapter) for section, chapter in entries}
    _require(len(entries) == len(notes) and len(chapters) == len(study["chapters"]), "Duplicate study IDs")
    sections = {row["id"]: row for row in book.execute("SELECT * FROM sections ORDER BY id")}
    _require(notes.keys() == sections.keys(), "Study and edition section inventories differ")
    pages = {row["pdf"]: row for row in book.execute(
        "SELECT pdf,printed,folio_status,kind,width,height,jpeg_sha256 FROM pages ORDER BY pdf"
    )}
    _require(list(pages) == list(range(1, len(pages) + 1)), "Edition pages are not contiguous")
    db.executemany("INSERT INTO page VALUES (?,?,?,?,?,?,?)", map(tuple, pages.values()))
    source_chapters = {r["chapter"]: r for r in book.execute("SELECT * FROM chapters ORDER BY chapter")}
    _require(source_chapters.keys() == chapters.keys(), "Chapter inventory mismatch")
    for number, row in source_chapters.items():
        overview = _text(chapters[number]["overview"])
        _require(not scan_text(overview), f"Invalid chapter overview {number}")
        db.execute("INSERT INTO chapter VALUES (?,?,?,?,?)",
                   (number, _text(row["title"]), row["pdf_start"], row["pdf_end"], overview))
    for key, row in sections.items():
        note, number = notes[key]
        start, end = int(note["start_pdf"]), int(note["end_pdf"])
        _require(KEY.fullmatch(key) and start == row["start_pdf"] and start <= end <= len(pages),
                 f"Section pagination mismatch {key}")
        _require(row["chapter"] in (number, None), f"Section chapter mismatch {key}")
        db.execute("INSERT INTO section VALUES (?,?,?,?,?,?,?)",
                   (key, row["chapter"], _text(row["title"]), row["parent"], row["toc_number"], start, end))
    return sections, pages, notes


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).replace("đ", "d")


def _document(db, doc_id, source, section, title, content, *, review, flags=(), confidence=None, eligible=True,
              keywords=""):
    cursor = db.execute(
        """INSERT INTO document(
             doc_id,source_id,section_id,title,content,keywords,content_sha256,review_status,ocr_confidence,flags,eligible)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (doc_id, source, section, title, content, keywords, text_sha256(content), review, confidence,
         json.dumps(sorted(flags)), int(eligible)),
    )
    if eligible:
        db.execute("INSERT INTO academic_fts(rowid,title,content,keywords) VALUES (?,?,?,?)",
                   (cursor.lastrowid, _fold(title), _fold(content), _fold(keywords)))


def _add_notes(db, notes):
    for key, (note, _) in sorted(notes.items()):
        title, body, example = map(_text, (note["title"], note["study"], note["example"]))
        content = f"{body}\nVí dụ\n{example}"
        _require(not scan_text(title + "\n" + content), f"Unclean authored note {key}")
        _document(db, f"{STUDY}:section:{key}", STUDY, key, title, content, review="authored")



def _ocr_spans(db, pages, doc_id, spans):
    _require(bool(spans), f"No OCR page span for {doc_id}")
    for seq, span in enumerate(spans):
        page = pages[span["pdf"]]
        x0, y0, x1, y1 = (span[k] for k in ("x0", "y0", "x1", "y1"))
        _require(
            page["printed"] is not None and page["printed"] == span["printed"]
            and page["jpeg_sha256"] == span["jpeg_sha256"] and span["first_line"] <= span["last_line"]
            and 0 <= x0 < x1 <= page["width"] and 0 <= y0 < y1 <= page["height"],
            f"Invalid OCR folio or bounding box for {doc_id}",
        )
        db.execute("INSERT INTO span VALUES (?,?,?,?,?,?,?,?,?)",
                   (doc_id, seq, span["pdf"], span["first_line"], span["last_line"], x0, y0, x1, y1))


def _add_book(db, book, pages, sections):
    chunks = book.execute("""
        SELECT c.chunk_id,c.chapter_number,c.section_title,c.content,c.keywords,p.section,p.review,p.sha256
        FROM textbook_chunks c JOIN provenance p USING(chunk_id) ORDER BY c.chunk_id
    """)
    confidence = {
        chunk: (mean, valid == total) for chunk, mean, valid, total in book.execute("""
            SELECT u.chunk_id,avg(l.confidence),count(l.confidence),count(*)
            FROM unit_lines u LEFT JOIN lines l ON u.pdf=l.pdf AND u.num=l.num GROUP BY u.chunk_id
        """)
    }
    labels = defaultdict(list)
    for chunk, label in book.execute("""
        SELECT l.chunk_id,c.label FROM concept_links l JOIN concepts c ON l.concept=c.id ORDER BY l.chunk_id,c.id
    """):
        labels[chunk].append(_text(label))
    spans = defaultdict(list)
    for span in book.execute("SELECT * FROM spans ORDER BY chunk_id,pdf,first_line"):
        spans[span["chunk_id"]].append(span)
    statuses, audit_flags = Counter(), Counter()
    for row in chunks:
        chunk, section, raw, status = (row[k] for k in ("chunk_id", "section", "content", "review"))
        _require(KEY.fullmatch(chunk) and status in {"pending", "image_checked_by_C"}, "Unrecognized OCR metadata")
        _require(text_sha256(raw) == row["sha256"], f"OCR source digest differs for {chunk}")
        _require(sections[section]["chapter"] == row["chapter_number"], f"Wrong OCR chapter for {chunk}")
        mean, mapped = confidence.get(chunk, (None, False))
        _require(mapped and mean is not None and 0 <= mean <= 100, f"Incomplete OCR line provenance for {chunk}")
        content, title = _text(raw), _text(row["section_title"])
        keywords = unicodedata.normalize("NFC", " ".join(dict.fromkeys([row["keywords"], *labels[chunk]])).strip())
        flags = scan_text("\n".join((title, content, keywords)))
        if mean < MIN_CONFIDENCE:
            flags.append("low_mean_ocr_confidence")
        eligible = not flags
        if content != raw:
            flags.append("text_normalized")
        statuses[status] += 1
        audit_flags.update(flags)
        doc_id = f"{BOOK}:{chunk}"
        _document(db, doc_id, BOOK, section, title, content, review=status, flags=flags,
                  confidence=round(mean, 3), eligible=eligible, keywords=keywords)
        _ocr_spans(db, pages, doc_id, spans.pop(chunk))
    _require(not spans, "Unbound OCR page spans")
    db.executemany("INSERT INTO unverified_teaching_law_pointer VALUES (?,?,?,?,?)", (
        (f"{BOOK}:{chunk}", offset, _text(phrase), _text(article), hint)
        for chunk, offset, phrase, article, hint in book.execute(
            "SELECT chunk_id,offset,phrase,article,instrument_hint FROM article_mentions ORDER BY chunk_id,offset,article"
        )
    ))
    return dict(statuses), dict(audit_flags)


def _validate(db):
    _require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "Failed SQLite integrity check")
    _require(db.execute("PRAGMA foreign_key_check").fetchone() is None, "Failed SQLite foreign key check")
    db.execute("INSERT INTO academic_fts(academic_fts) VALUES('integrity-check')")
    counts = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
              for table in ("chapter", "page", "section", "span")}
    for label, source in (("study", STUDY), ("ocr", BOOK)):
        counts[label] = db.execute("SELECT count(*) FROM document WHERE source_id=?", (source,)).fetchone()[0]
    _require(counts == EXPECTED, f"Academic inventory mismatch {counts}")
    _require(db.execute("SELECT rowid FROM document WHERE eligible=1 EXCEPT SELECT rowid FROM academic_fts")
             .fetchone() is None, "Missing eligible FTS row")
    _require(db.execute("SELECT rowid FROM academic_fts EXCEPT SELECT rowid FROM document WHERE eligible=1")
             .fetchone() is None, "Unexpected FTS row")
    return counts


def build(study_path: Path, book_path: Path, destination: Path) -> dict:
    """Create a byte-reproducible projection of the two verified source files."""
    study_digest, book_digest = sha256(study_path), sha256(book_path)
    _require(study_digest == STUDY_SHA, "Unexpected authored study source digest")
    _require(book_digest == BOOK_DB_SHA, "Unexpected OCR SQLite source digest")
    study = json.loads(study_path.read_text(encoding="utf-8"))
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".academic-", dir=destination) as work:
        sqlite_path = Path(work) / "academic.sqlite"
        with closing(_readonly(book_path)) as book, closing(sqlite3.connect(sqlite_path)) as db:
            edition, = book.execute("SELECT * FROM edition").fetchall()
            _require(edition["id"] == BOOK and edition["source_sha256"] == BOOK_PDF_SHA, "Unexpected PDF edition")
            db.executescript(DDL)
            db.executemany("INSERT INTO source VALUES (?,?,?,?,?)", [
                (STUDY, "Học liệu tự biên soạn", "VietLawAssist", study_digest, study_digest),
                (BOOK, _text(edition["title"]), _text(edition["edition"]), book_digest, BOOK_PDF_SHA),
            ])
            sections, pages, notes = _locations(db, book, study)
            _add_notes(db, notes)
            statuses, flags = _add_book(db, book, pages, sections)
            counts = _validate(db)
            eligible = dict(db.execute("SELECT source_id,count(*) FROM document WHERE eligible=1 GROUP BY source_id"))
            pointers = db.execute("SELECT count(*) FROM unverified_teaching_law_pointer").fetchone()[0]
            db.commit()
        _require((sha256(study_path), sha256(book_path)) == (study_digest, book_digest),
                 "Academic input changed during the build")
        report = {
            "schema_version": 1, "sqlite_version": sqlite3.sqlite_version, "integrity_check": "ok",
            "counts": counts, "search_eligible": eligible, "ocr_review": statuses, "ocr_flags": flags,
            "unverified_teaching_law_pointers": pointers,
            "input_sha256": {"authored_study": study_digest, "ocr_sqlite": book_digest, "edition_pdf": BOOK_PDF_SHA},
            "academic_sqlite_sha256": sha256(sqlite_path),
            "quality_policy": {
                "min_line_mean_ocr_confidence": MIN_CONFIDENCE,
                "ocr_content_review": "status inherited from the pinned source",
                "data_scan": "controls, common mojibake, possible email, telephone and ID patterns",
                "academic_citations_only": True,
            },
        }
        audit_path = Path(work) / "audit.json"
        audit_path.write_bytes((json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode())
        for artifact in (sqlite_path, audit_path):
            final_path = destination / artifact.name
            if final_path.exists() and sha256(final_path) != sha256(artifact):
                raise FileExistsError(f"Existing artifact differs: {final_path}")
        for artifact in (sqlite_path, audit_path):
            artifact.replace(destination / artifact.name)
        return report



def _query_words(query: str) -> tuple[list[str], tuple[str, ...]]:
    words = WORDS.findall(_fold(query[:1200]))[:160]
    terms = tuple(dict.fromkeys(word for word in words if len(word) > 1 and word not in STOP))[:24]
    return words, terms


def _rank(rows, words, terms):
    """Prefer candidates covering the request and its phrases over a single rare token."""
    wanted = set(terms)
    phrases = {
        f"{first} {second}" for first, second in zip(words, words[1:])
        if first in wanted and second in wanted
    }

    def relevance(row):
        heading = WORDS.findall(_fold(row["title"]))
        body = WORDS.findall(_fold(row["content"]))
        text = " " + " ".join(body) + " "
        title = " " + " ".join(heading) + " "
        heading_terms, all_terms = wanted.intersection(heading), wanted.intersection(heading + body)
        heading_pairs = sum(f" {phrase} " in title for phrase in phrases)
        body_pairs = sum(f" {phrase} " in text for phrase in phrases)
        return (
            -len(all_terms),
            -(heading_pairs * 3 + body_pairs * 2 + len(heading_terms)),
            row["score"],
            row["doc_id"],
        )

    return sorted(rows, key=relevance)


PROJECTION = """
    d.doc_id,d.source_id,d.title,d.section_id,c.chapter,c.title AS chapter_title,s.toc_number,
    s.pdf_start AS section_pdf_start,s.pdf_end AS section_pdf_end,d.content,d.content_sha256,
    src.edition,src.source_sha256,d.review_status,d.flags,d.eligible,d.ocr_confidence,
    ps.printed AS section_printed_start,pe.printed AS section_printed_end
"""
JOIN_LOCATIONS = """
    JOIN section s ON s.section_id=d.section_id LEFT JOIN chapter c ON c.chapter=s.chapter
    JOIN source src ON src.source_id=d.source_id
    JOIN page ps ON ps.pdf=s.pdf_start JOIN page pe ON pe.pdf=s.pdf_end
"""


def _results(db, rows, *, location_only=False):
    if not rows:
        return []
    ids = [row["doc_id"] for row in rows]
    params = ",".join("?" for _ in ids)
    locations = defaultdict(list)
    for row in db.execute(f"""
        SELECT doc_id,p.pdf,p.printed,p.folio_status,first_line,last_line,x0,y0,x1,y1
        FROM span JOIN page p USING(pdf) WHERE doc_id IN ({params})
        ORDER BY doc_id,seq
    """, ids):
        span = dict(row)
        locations[span.pop("doc_id")].append(span)
    results = []
    for row in rows:
        hit = dict(row)
        spans = locations[hit["doc_id"]]
        hit["spans"] = spans
        hit["flags"] = json.loads(hit["flags"])
        hit["citation_role"] = "academic"
        hit["is_current_law"] = False
        hit["page_verified"] = bool(spans) and all(s["folio_status"] == "visual_match" for s in spans)
        hit["text_image_checked"] = hit["review_status"] == "image_checked_by_C"
        if location_only or not hit["eligible"]:
            hit.pop("content")
        results.append(hit)
    return results


class AcademicIndex:
    """Read-only local search and citation lookup. Initialize once per corpus pin."""

    def __init__(self, path: Path, *, expected_sha256: str | None = None):
        self.path = Path(path).resolve(strict=True)
        if expected_sha256 is not None:
            _require(sha256(self.path) == expected_sha256, "Academic index digest mismatch")
        with closing(_readonly(self.path)) as db:
            _require(db.execute("PRAGMA user_version").fetchone()[0] == 1, "Unsupported academic index schema")

    def search(self, query: str, *, limit: int = 5, include_pending_ocr: bool = True) -> list[dict]:
        _require(type(query) is str and type(limit) is int and 1 <= limit <= 50, "Invalid academic query or limit")
        words, terms = _query_words(query)
        if not terms:
            return []
        expr = " OR ".join(f'"{term}"' for term in terms)
        with closing(_readonly(self.path)) as db:
            rows = db.execute(f"""
                SELECT {PROJECTION}, bm25(academic_fts, 5.0, 1.0, 1.5) AS score
                FROM academic_fts JOIN document d ON d.rowid=academic_fts.rowid
                {JOIN_LOCATIONS}
                WHERE academic_fts MATCH ? AND d.eligible=1 AND (? OR d.review_status<>'pending')
                ORDER BY score,d.doc_id LIMIT ?
            """, (expr, int(include_pending_ocr), max(100, 2 * limit))).fetchall()
            ranked = _rank(rows, words, terms) if len(terms) > 1 else rows
            return _results(db, ranked[:limit])

    def get(self, doc_id: str, *, location_only: bool = False) -> dict | None:
        """Resolve a stable citation. Excluded OCR exposes provenance only."""
        with closing(_readonly(self.path)) as db:
            rows = db.execute(f"""
                SELECT {PROJECTION} FROM document d {JOIN_LOCATIONS} WHERE d.doc_id=?
            """, (doc_id,)).fetchall()
            hits = _results(db, rows, location_only=location_only)
            return hits[0] if hits else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, default=STUDY_PATH)
    parser.add_argument("--ocr-db", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.study, args.ocr_db, args.output_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
