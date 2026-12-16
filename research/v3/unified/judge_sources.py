"""Read-only source verification for authored answers and quoted evidence."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date
from hashlib import sha256
from pathlib import Path
import re
import sqlite3

from VietLawAssist_Cloud_V2.backend.citation_points import cited_points
from VietLawAssist_Cloud_V2.data.text_norm import fix_vietnamese_diphthong_tones, normalize_nfc
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.rag.effective_text import edition_end

from .judge_schema import Citation, source_key, strict_json

COURSE_CHUNK_ID = re.compile(r"(?:pr|tb|th)_[a-z0-9][a-z0-9_.-]*")
# Capture the full token, including an invented section or page suffix. Matching
# only a valid prefix could turn an unknown reference into a verified one.
STUDY_TOKEN = re.compile(
    r"(?<![\w:.-])(?:F-LEARNING:section:|textbook_2023:|(?:TH|TB)_CH|PR_)[\w:.-]*",
    re.IGNORECASE,
)
POINT_PATTERN = re.compile(r"(?m)^[ \t]*([a-zđ])\)[ \t]+", re.IGNORECASE)
ARTICLE_ALIAS = re.compile(
    r"(?i)([a-z0-9-]+)(?:_d|:)([0-9]+[a-z]?)(?:(?:_k|:)([0-9]+))?(?:(?:_p|:)([a-zđ]))?"
)


def reference_id(law: str, article: str | int, clause=None, point=None) -> str:
    result = f"{law.upper()}_D{article}"
    if clause is not None:
        result += f"_K{clause}"
    if point is not None:
        result += f"_P{point.casefold()}"
    return result


def canonical(source_id: str) -> str:
    match = ARTICLE_ALIAS.fullmatch(source_id)
    if match:
        law, article, clause, point = match.groups()
        return source_key(reference_id(law, article, clause, point))
    return source_key(source_id)


def iso_date(text) -> date | None:
    return date.fromisoformat(text) if text is not None and text != "" else None


def normalized_excerpt(value: str) -> str:
    return " ".join(value.split())


@dataclass(frozen=True)
class Source:
    source_id: str
    kind: str
    text: str
    effective_from: date | None
    effective_until: date | None
    interval_verified: bool
    verified_through: date | None = None

    def is_applicable(self, as_of: date | None) -> bool | None:
        if self.kind == "academic":
            return True if self.interval_verified else None
        if as_of is None:
            return None
        if self.effective_from is not None and self.effective_from > as_of:
            return False
        if self.effective_until is not None and self.effective_until <= as_of:
            return False
        if not self.interval_verified or self.effective_from is None:
            return None
        # verified_through is the audit date. Only the edition interval governs applicability.
        return True


@dataclass(frozen=True)
class CitationResult:
    source_id: str
    status: str
    source: Source | None = None


class SourceCatalog:
    """Combine frozen catalogues while retaining edition ambiguity as an error."""

    def __init__(self, sources=()):
        self._index: dict[str, list[Source]] = {}
        for item in sources:
            key = canonical(item.source_id)
            bucket = self._index.setdefault(key, [])
            if item in bucket:
                continue
            if item.kind == "academic" and COURSE_CHUNK_ID.fullmatch(key):
                # The SQLite builder relocates tone marks in the pinned course
                # JSON. Merge only copies with identical ID and audit metadata.
                # Keep source text verbatim, preferring the actual normalized
                # copy if both are supplied. Never normalize statutes or quotes.
                for index, previous in enumerate(bucket):
                    if replace(previous, text=item.text) != item:
                        continue
                    normalized = normalize_nfc(fix_vietnamese_diphthong_tones(previous.text))
                    if normalized == normalize_nfc(fix_vietnamese_diphthong_tones(item.text)):
                        if item.text == normalized:
                            bucket[index] = item
                        break
                else:
                    bucket.append(item)
            else:
                bucket.append(item)

    @classmethod
    def load(cls, files: list[Path]) -> SourceCatalog:
        sources = []
        for path in files:
            if path.suffix.casefold() in {".db", ".sqlite", ".sqlite3"}:
                sources.extend(sqlite_sources(path))
            elif path.suffix.casefold() == ".json":
                payload = strict_json(path.read_text(encoding="utf-8"))
                for item in payload["units"]:
                    sources.append(Source(item["unit_code"], "academic", item["content"], None, None, True))
            else:
                with path.open(encoding="utf8") as handle:
                    for line in handle:
                        row = strict_json(line)
                        if (row["kind"] not in {"legal", "academic"}
                                or type(row["interval_verified"]) is not bool):
                            raise ValueError("Schema danh mục nguồn không hợp lệ.")
                        sources.append(Source(
                            row["source_id"], row["kind"], row["text"],
                            iso_date(row.get("effective_from")), iso_date(row.get("effective_until")),
                            row["interval_verified"],
                        ))
        return cls(sources)

    def candidate_ids(self, article: int, clause=None, point=None) -> list[str]:
        tail = canonical(reference_id("law", article, clause, point)).removeprefix("law")
        return [
            key for key, rows in sorted(self._index.items())
            if key.endswith(tail) and any(row.kind == "legal" for row in rows)
        ]

    def check(self, citation: Citation, as_of: date | None) -> CitationResult:
        key = canonical(citation.source_id)
        available = self._index.get(key, ())
        if not available:
            return CitationResult(key, "unresolved_reference" if key.startswith("unresolved:") else "unknown")
        if citation.effective_from:
            matching = tuple(row for row in available if row.effective_from == citation.effective_from)
            if not matching:
                return CitationResult(key, "wrong_edition")
        else:
            matching = available
        applicable = tuple(row for row in matching if row.is_applicable(as_of) is True)
        uncertain = tuple(row for row in matching if row.is_applicable(as_of) is None)
        candidates = (*applicable, *uncertain)
        if len(candidates) > 1:
            return CitationResult(key, "ambiguous_edition")
        if not candidates:
            return CitationResult(key, "wrong_edition")
        row = candidates[0]
        if citation.quote and normalized_excerpt(citation.quote) not in normalized_excerpt(row.text):
            return CitationResult(key, "misquoted", row)
        return CitationResult(key, "verified" if applicable else "unverified_effectivity", row)


def sqlite_sources(path: Path):
    uri = path.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        names = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
        if "source_catalog" in names:
            for row in db.execute(
                "SELECT source_id, kind, text, effective_from, effective_until, interval_verified "
                "FROM source_catalog"
            ):
                yield Source(row[0], row[1], row[2], iso_date(row[3]), iso_date(row[4]), row[5] == 1)
            return
        if "legal_editions" in names:
            yield from versioned_sources(db)
            if "textbook_chunks" in names:
                # The pinned law snapshot also carries the curated course material.
                # Keep it in its own namespace so it cannot supply legal citations.
                for id_, body in db.execute("SELECT chunk_id, content FROM textbook_chunks"):
                    key = source_key(id_)
                    if COURSE_CHUNK_ID.fullmatch(key) and not ARTICLE_ALIAS.fullmatch(key):
                        yield Source(id_, "academic", body, None, None, True)
            return
        if {"document", "source", "span"}.issubset(names):
            for id_, body, eligible in db.execute("SELECT doc_id,content,eligible FROM document"):
                yield Source(id_, "academic", body, None, None, eligible == 1)
            return
        if not names.intersection({"articles", "textbook_chunks"}):
            raise ValueError("SQLite cần bảng source_catalog hoặc các bảng kho học liệu/luật cũ.")
        if "articles" in names:
            # A legacy snapshot carries a lower bound and current active flag.
            # Only a verified official active edition provides a confirmed bound.
            legal_fields = {}
            for id_, body, start, active, review, ref in db.execute(
                "SELECT id, content, effective_date, is_active, verification_status, verification_source "
                "FROM articles"
            ):
                try:
                    effective = iso_date(start)
                except ValueError:
                    effective = None
                confirmed = active == 1 and review == "verified_official" and bool(ref)
                legal_fields[id_] = (effective, confirmed)
                yield Source(id_, "legal", body, effective, None, confirmed)
            if "article_clauses" in names:
                for id_, parent, body in db.execute("SELECT clause_id, article_id, content FROM article_clauses"):
                    if parent not in legal_fields:
                        raise ValueError("Kho thiếu điều cho một khoản.")
                    effective, confirmed = legal_fields[parent]
                    yield Source(id_, "legal", body, effective, None, confirmed)
                    markers = list(POINT_PATTERN.finditer(body))
                    for index, marker in enumerate(markers):
                        end = markers[index + 1].start() if index + 1 < len(markers) else len(body)
                        point_id = f"{id_}_P{marker.group(1).casefold()}"
                        yield Source(point_id, "legal", body[marker.start():end], effective, None, confirmed)
        if "textbook_chunks" in names:
            for id_, body in db.execute("SELECT chunk_id, content FROM textbook_chunks"):
                yield Source(id_, "academic", body, None, None, True)


def versioned_sources(db: sqlite3.Connection):
    checked = db.execute("SELECT value FROM corpus_metadata WHERE key='legal_checked_through'").fetchone()
    cutoff = iso_date(checked[0]) if checked is not None else None
    for edition_id, master_id, body, start, end in db.execute(
        "SELECT edition_id,master_id,content,valid_from,valid_until_exclusive FROM legal_editions"
    ):
        for id_ in (master_id, edition_id):
            yield Source(id_, "legal", body, iso_date(start), edition_end(master_id, iso_date(end)), True, cutoff)
    confirmed_ids = set()
    for unit_id, master_id, kind, clause, point, body, start, end in db.execute(
        """SELECT u.unit_id,e.master_id,u.kind,u.clause,u.point,u.content,e.valid_from,e.valid_until_exclusive
           FROM legal_units AS u JOIN legal_editions AS e USING (edition_id)
           WHERE u.kind IN ('clause','point')"""
    ):
        coordinate = f"{master_id}_K{clause}" + (f"_P{point}" if kind == "point" else "")
        confirmed_ids.add(coordinate)
        for id_ in (coordinate, unit_id):
            yield Source(id_, "legal", body, iso_date(start), edition_end(master_id, iso_date(end)), True, cutoff)
    # Keep known research-only articles distinguishable from invented IDs.
    for id_, body, start in db.execute(
        """SELECT a.id,a.content,a.effective_date FROM articles a
           WHERE NOT EXISTS (SELECT 1 FROM legal_editions e WHERE e.master_id=a.id)"""
    ):
        try:
            effective = iso_date(start)
        except ValueError:
            effective = None
        yield Source(id_, "legal", body, effective, None, False)
    for id_, body in db.execute("SELECT clause_id,content FROM article_clauses"):
        if id_ not in confirmed_ids:
            yield Source(id_, "legal", body, None, None, False)
        for index, marker in enumerate(markers := list(POINT_PATTERN.finditer(body))):
            point_id = f"{id_}_P{marker.group(1).casefold()}"
            if point_id not in confirmed_ids:
                end = markers[index + 1].start() if index + 1 < len(markers) else len(body)
                yield Source(point_id, "legal", body[marker.start():end], None, None, False)


def claimed_citations(answer: str, provided, required: list[str], catalog: SourceCatalog):
    """Read displayed source links and statutory references in the prose itself."""
    for item in provided:
        yield Citation(source_id=item) if isinstance(item, str) else item

    # Predictions archived from the draft and repair stages can omit link
    # metadata. Always verify the source labels the student can actually see.
    for match in STUDY_TOKEN.finditer(answer):
        label = match[0].rstrip(".")
        if len(label) > 200:
            # Bound the identifier without accepting a truncated known prefix.
            label = "invalid-study-id:" + sha256(label.encode("utf-8")).hexdigest()
        yield Citation(source_id=label)

    for match in re.finditer(r"\b[A-Z][A-Z0-9-]*_D[0-9]+[a-z]?(?:_K[0-9]+)?(?:_P[a-zđ])?\b", answer):
        yield Citation(source_id=match[0])

    parsed = parse_legal_query(answer)
    point_map = cited_points(parsed)
    required = {canonical(item) for item in required}
    for ref in parsed.citations:
        point_keys = point_map.get((ref.law_code, ref.article_number, ref.clause_number), ()) or (None,)
        for point in point_keys:
            if ref.law_code is not None:
                yield Citation(source_id=reference_id(ref.law_code, ref.article_number, ref.clause_number, point))
                continue
            options = catalog.candidate_ids(ref.article_number, ref.clause_number, point)
            evidence = required.intersection(options)
            if len(evidence) == 1:
                yield Citation(source_id=evidence.pop())
            elif len(options) == 1:
                yield Citation(source_id=options[0])
            else:
                yield Citation(source_id=f"unresolved:{ref.label()}:{point or ''}")
