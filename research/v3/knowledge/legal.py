"""Build the K06 local metadata catalogue from the locked P18 and F snapshots.

Body text is used in memory for reconciliation. The draft database holds only
source identifiers, bibliographic labels, hashes and locators. It grants no
citation, training or distribution permission.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from uuid import uuid4

from .inventory import file_digest, safe_source, verify_sha
from .recovery import BASE, PLAN, git, require, verify_plan

P18 = "rebuilt-v18/webroot/civil.db"
P18_SHA = "15a9a2c3674db69ff1c85fab6bfc3776356a4cdd3ac2611c5242487f368297ef"
SEED = "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_statutes_2026.json"
SEED_SHA = "9ef3871bea0ac02fd86535b564cf92d643ff04f0c7259595841d547d506356dd"
MODES = {
    "QPPL_STRUCTURE": ("VBQPPL2025", "VBQPPL2015", "HP2013"),
    "QHPL_STRUCTURE": ("BLDS2015", "HNGD2014", "BLLD2019"),
    "VPPL_ELEMENTS": ("BLHS2015", "BLDS2015", "XLVPHC2012", "ND2822025"),
    "CIVIL_INHERIT": ("BLDS2015", "HNGD2014"),
    "CRIMINAL_AGE": ("BLHS2015", "BLTTHS2015"),
    "TRUE_FALSE": ("HP2013", "BLDS2015", "VBQPPL2025", "XLVPHC2012"),
    "GENERAL_THEORY": ("HP2013", "VBQPPL2025"),
    "FREE_CHAT": ("HP2013", "BLDS2015", "BLHS2015", "VBQPPL2025"),
}
SCOPE = {
    "BLDS2015": "civil", "BLHS2015": "criminal", "BLTTHS2015": "criminal_procedure",
    "HNGD2014": "family", "BLLD2019": "labor", "HP2013": "constitutional",
    "VBQPPL2015": "legislation", "VBQPPL2025": "legislation", "LDD2013": "land",
    "LDD2024": "land", "ND1442021": "administrative", "ND2822025": "administrative",
    "XLVPHC2012": "administrative", "ND1682024": "traffic", "TTATGTDB2024": "traffic",
    "PCTN2018": "anti_corruption", "TCTAND2024": "judicial_organization",
}
TRANSITION_CANDIDATES = (
    ("BLDS2015", "688", "2017-01-01", "transaction_formed_before_effective_date",
     ["performance_stage", "content_and_form", "transaction_amendment", "limitation_period"],
     "91/2015/QH13", "https://vanban.chinhphu.vn/?pageid=27160&docid=183188"),
    ("BLHS2015", "7", "2025-07-01", "act_before_amendment",
     ["conduct_date", "favorable_or_adverse_effect", "procedural_stage"],
     "86/2025/QH15 Điều 4", "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/7/86-2025-qh15.pdf"),
    ("BLHS2015", "12", "2026-01-01", "juvenile_procedural_transition",
     ["conduct_date", "stage_at_effective_date", "rule_and_exception"],
     "59/2024/QH15 Điều 177–179", "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/01/luat59_tiep.pdf"),
)
TOKENIZER = "unicode61 remove_diacritics 0"
DATE_POLICY = "civil Asia/Ho_Chi_Minh, [valid_from, valid_until_exclusive), no default as-of day"
CLAUSE = re.compile(r"(?m)^[ \t\u00a0\u202f]*(\d+[a-z]?)\.(?=[ \t\u00a0\u202f])")
POINT = re.compile(r"(?m)^[ \t\u00a0\u202f]*([a-zđ])\)(?=[ \t\u00a0\u202f])")
LABEL = re.compile(r"[0-9]+[a-z]?", re.ASCII | re.IGNORECASE)
DIACRITIC_TONES = frozenset("\u0300\u0301\u0303\u0309\u0323")


def _hex(text: str) -> str:
    return sha256(text.encode("utf8")).hexdigest()


def _json(value, *, pretty=False) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       indent=2 if pretty else None,
                       separators=None if pretty else (",", ":")) + ("\n" if pretty else "")).encode("utf8")


def normal(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def _tone_word(text: str) -> tuple[str, tuple[str, ...]]:
    """Ignore position of tone marks within a word while retaining tone type."""
    expanded = unicodedata.normalize("NFD", text)
    return ("".join(c for c in expanded if c not in DIACRITIC_TONES),
            tuple(sorted(c for c in expanded if c in DIACRITIC_TONES)))


def _tone_signature(text: str):
    return [_tone_word(word) for word in normal(text).split(" ")]


def civil_date(text: str) -> date:
    if not isinstance(text, str):
        raise ValueError("date must be an ISO calendar day")
    value = date.fromisoformat(text)
    if value.isoformat() != text:
        raise ValueError("date must be an ISO calendar day")
    return value


def inclusive_to_exclusive(text: str) -> date:
    try:
        return civil_date(text) + timedelta(days=1)
    except OverflowError as exc:
        raise ValueError("date outside representable interval") from exc


@dataclass(frozen=True)
class ArticleVersion:
    id: str
    law_code: str
    article_number: str
    clause: str | None
    point: str | None
    valid_from: str | None
    valid_until_exclusive: str | None
    review: str
    rights: str
    locator: str
    scope: str
    transition: str | None = None


@dataclass(frozen=True)
class Decision:
    reason: str
    version: ArticleVersion | None = None


def approved_decision(versions, *, law_code, article_number, scope, day,
                      clause=None, point=None, facts=None) -> Decision:
    """Select a unique eligible exact locator from pre-validated proof inputs.

    Callers own the proof that a version's review is official and its rights
    permit citation. This function performs no promotion or source inference.
    """
    if day is None:
        return Decision("AS_OF_REQUIRED")
    try:
        event = civil_date(day)
    except ValueError:
        return Decision("AS_OF_INVALID")
    selected = []
    unknown_interval = False
    missing_transition = False
    identity = (law_code, article_number, clause, point, scope)
    for candidate in versions:
        if (candidate.law_code, candidate.article_number, candidate.clause,
                candidate.point, candidate.scope) != identity:
            continue
        if candidate.valid_from is None:
            unknown_interval = True
            continue
        try:
            start = civil_date(candidate.valid_from)
            end = (None if candidate.valid_until_exclusive is None
                   else civil_date(candidate.valid_until_exclusive))
        except ValueError:
            return Decision("INTERVAL_INVALID")
        if end is not None and end <= start:
            return Decision("INTERVAL_INVALID")
        if event < start or (end is not None and event >= end):
            continue
        if candidate.transition:
            qualifies = (facts or {}).get(candidate.transition)
            if type(qualifies) is not bool:
                missing_transition = True
                continue
            if not qualifies:
                continue
        selected.append(candidate)

    if unknown_interval:
        return Decision("EFFECTIVE_INTERVAL_UNVERIFIED")
    if missing_transition:
        return Decision("TRANSITION_FACTS_REQUIRED")
    if not selected:
        return Decision("NO_EFFECTIVE_VERSION")
    if len(selected) != 1:
        return Decision("OVERLAPPING_VERSIONS")
    version = selected[0]
    if version.review != "official_verified":
        return Decision("REVIEW_REQUIRED")
    if version.rights != "ALLOWED":
        return Decision("RIGHTS_REQUIRED")
    if not version.locator:
        return Decision("LOCATOR_REQUIRED")
    return Decision("APPROVED", version)


@dataclass(frozen=True)
class PointSpan:
    kind: str
    clause: str | None
    point: str | None
    start: int
    end: int
    raw_sha256: str
    canonical_sha256: str


def _span(raw, kind, clause, point, begin, end):
    if kind != "article":
        while end > begin and raw[end - 1].isspace():
            end -= 1
    value = raw[begin:end]
    return PointSpan(kind, clause, point, begin, end, _hex(value), _hex(normal(value)))


def verify_span(raw: str, span: PointSpan) -> bool:
    return (0 <= span.start < span.end <= len(raw)
            and span.raw_sha256 == _hex(raw[span.start:span.end])
            and span.canonical_sha256 == _hex(normal(raw[span.start:span.end])))


def parse_structure(raw: str) -> list[PointSpan]:
    """Extract explicit line-start units. Offsets are half-open Unicode codepoints.

    No label is invented for a heading, intro, continuation or whole article.
    Inline labels and metadata-only clause rows are reconciled independently.
    """
    require(isinstance(raw, str) and bool(raw.strip()), "missing article text")
    spans = [_span(raw, "article", None, None, 0, len(raw))]
    marks = [(m.start(), "clause", m.group(1).lower()) for m in CLAUSE.finditer(raw)]
    marks += [(m.start(), "point", m.group(1)) for m in POINT.finditer(raw)]
    marks.sort()
    if marks and raw[:marks[0][0]].strip():
        spans.append(_span(raw, "lead", None, None, 0, marks[0][0]))
    clause = None
    seen = set()
    clause_ends = iter([pos for pos, kind, _ in marks if kind == "clause"] + [len(raw)])
    if any(kind == "clause" for _, kind, _ in marks):
        next(clause_ends)
    for i, (start, kind, label) in enumerate(marks):
        if kind == "clause":
            clause, point = label, None
            end = next(clause_ends)
        else:
            point = label
            end = marks[i + 1][0] if i + 1 < len(marks) else len(raw)
        coord = (kind, clause, point)
        require(coord not in seen, "duplicate structure label")
        seen.add(coord)
        spans.append(_span(raw, kind, clause, point, start, end))
    return spans


def _identifier(value) -> str:
    result = str(value)
    require(bool(LABEL.fullmatch(result)), "unexpected article or clause label")
    return result.lower()


def _original_dates(start, end):
    if start is not None:
        civil_date(start)
    exclusive = inclusive_to_exclusive(end).isoformat() if end is not None else None
    require(start is None or exclusive is None or start < exclusive, "invalid inherited interval")
    return start, end, exclusive


@dataclass
class Catalogue:
    name: str
    locator: str
    expected_sha256: str
    documents: dict
    articles: dict
    units: list
    checks: dict


def _article(catalog, law, number, raw, title, chapter, source_locator, dates, inherited_review,
             verification_source):
    try:
        spans = parse_structure(raw)
        quality = "EXPLICIT_LINE_LABELS"
    except ValueError:
        require(isinstance(raw, str) and bool(raw.strip()), "missing article text")
        spans = [_span(raw, "article", None, None, 0, len(raw))]
        quality = "AMBIGUOUS_STRUCTURE"
    start, through, end = dates
    version_id = f"{catalog}:{law}:{number}"
    return dict(id=version_id, law_code=law, article_number=number, metadata_title=normal(title),
                chapter_label=normal(chapter or ""), source_locator=source_locator,
                valid_from_inherited=start, valid_through_inherited=through,
                valid_until_exclusive_candidate=end, raw_sha256=spans[0].raw_sha256,
                canonical_sha256=spans[0].canonical_sha256, codepoints=len(raw),
                bytes=len(raw.encode("utf8")), unicode_nfc=unicodedata.is_normalized("NFC", raw),
                metadata_review=inherited_review, metadata_source=verification_source,
                structure=quality, spans=spans, raw=raw)


def _trim_extent(raw, start, end):
    while start < end and raw[start].isspace():
        start += 1
    while end > start and raw[end - 1].isspace():
        end -= 1
    return (start, end)


def _body_extent(raw, start, end, label_pattern):
    label = label_pattern.match(raw, start, end)
    if label:
        start = label.end()
    return _trim_extent(raw, start, end)


def _unit_span(raw, start, end, kind):
    return dict(kind=kind, start=start, end=end, raw_sha256=_hex(raw[start:end]),
                canonical_sha256=_hex(normal(raw[start:end])))


def align_unit(raw, spans, value, law, number, clause, point):
    """Map generated P18 chunks to original article spans, without inventing coordinates.

    P18 points can repeat clause lead-in text. Represent their proof as two
    half-open spans rather than fabricating a single raw range for the chunk.
    """
    if clause == "0" and point is None:
        header = re.match(r"\[" + re.escape(f"{law} - Điều {number}") + r"(?:\. [^\]\r\n]+)?\]", value)
        if not header:
            return "HEADER_MISMATCH", []
        payload = normal(value[header.end():])
        if payload == normal(raw):
            return "UNNUMBERED_ARTICLE_EQUIVALENT", [_unit_span(raw, 0, len(raw), "article")]
        lead = next((span for span in spans if span.kind == "lead"), None)
        if lead and payload == normal(raw[lead.start:lead.end]):
            return "ARTICLE_LEAD_EQUIVALENT", [_unit_span(raw, lead.start, lead.end, "lead")]
        return "LABEL_MATCH_BODY_DIFF", []
    label = f"[{law} - Điều {number} - Khoản {clause}"
    if point:
        label += f" - Điểm {point}"
    label += "]"
    if not value.startswith(label):
        return "HEADER_MISMATCH", []
    chunk = normal(value[len(label):])
    if not chunk:
        return "EMPTY_UNIT", []
    parent = next((s for s in spans if s.kind == "clause" and s.clause == clause), None)
    if parent is None and (clause != "1" or any(s.kind == "clause" for s in spans)):
        return "CLAUSE_NOT_LOCATED", []
    points = [s for s in spans if s.kind == "point" and
              s.clause == (clause if parent is not None else None)]
    lead = None
    if parent:
        stop = points[0].start if points else parent.end
        lo, hi = _body_extent(raw, parent.start, stop, CLAUSE)
        if lo < hi:
            lead = _unit_span(raw, lo, hi, "clause_lead" if points else "clause")
    elif clause == "1" and not any(s.kind == "clause" for s in spans):
        stop = points[0].start if points else len(raw)
        lo, hi = _trim_extent(raw, 0, stop)
        if lo < hi:
            lead = _unit_span(raw, lo, hi, "article_lead" if points else "article")

    target = next((s for s in points if s.point == point), None)
    if point and not target:
        return "POINT_NOT_LOCATED", []
    if target:
        lo, hi = _body_extent(raw, target.start, target.end, POINT)
        unit = _unit_span(raw, lo, hi, "point")
        candidates = [([unit], "BODY_EQUIVALENT")]
        if lead:
            candidates.append(([lead, unit], "CONTEXT_AND_POINT_EQUIVALENT"))
    elif lead:
        candidates = [([lead], "BODY_EQUIVALENT")]
    else:
        return "CLAUSE_NOT_LOCATED", []
    for pieces, category in candidates:
        expected = normal(" ".join(raw[s["start"]:s["end"]] for s in pieces))
        if expected == chunk:
            return category, pieces
    return "LABEL_MATCH_BODY_DIFF", candidates[-1][0]


def _safe_db(path: Path, pin: str) -> sqlite3.Connection:
    verify_sha(path, pin)
    for suffix in ("-wal", "-shm", "-journal"):
        require(not os.path.lexists(path.with_name(path.name + suffix)), "source sidecar present")
    return sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)


def _p18(path: Path) -> Catalogue:
    with closing(_safe_db(path, P18_SHA)) as db:
        db.row_factory = sqlite3.Row
        quick = db.execute("pragma quick_check").fetchall()
        fk = db.execute("pragma foreign_key_check").fetchall()
        require(len(quick) == 1 and quick[0][0] == "ok" and not fk, "damaged P18 SQLite")
        docs, articles, units = {}, {}, []
        by_id = {}
        for row in db.execute("""
            select id,law_code,law_name,article_number,title,chapter,content,effective_date,
                   verification_status,verification_source,source_doc
              from articles order by law_code,article_number,id
        """):
            law, number = row["law_code"], _identifier(row["article_number"])
            docs.setdefault(law, dict(law_code=law, title=row["law_name"], official_number=None,
                                      doc_type=None, issuing_body=None, issued_date=None, government_uri=None,
                                      declared_status=None, source_locator=f"articles.law_code={law}"))
            key = (law, number)
            require(key not in articles and row["id"] not in by_id, "duplicate P18 article")
            articles[key] = _article("P18", law, number, row["content"], row["title"], row["chapter"],
                                     f"articles[id={row['id']}].content",
                                     _original_dates(row["effective_date"], None), row["verification_status"],
                                     row["verification_source"] or row["source_doc"])
            by_id[row["id"]] = articles[key]
        for sequence, row in enumerate(db.execute("""
            select rowid,clause_id,article_id,law_code,article_number,clause_number,content
              from article_clauses order by article_id,rowid
        """)):
            article = by_id[row["article_id"]]
            require((row["law_code"], _identifier(row["article_number"])) ==
                    (article["law_code"], article["article_number"]), "P18 inconsistent unit key")
            raw, content = article["raw"], row["content"]
            clause = _identifier(row["clause_number"])
            # The SQLite source column groups numbered clauses and their points.
            # Use labels in the IDs only as hints and full text for offset agreement.
            suffix = re.search(r"_K\d+[a-z]?_P([a-zđ])$", row["clause_id"], re.I)
            point = suffix.group(1).lower() if suffix else None
            alignment, proof = align_unit(raw, article["spans"], content, row["law_code"],
                                          article["article_number"], clause, point)
            units.append(dict(sequence=sequence, article_id=article["id"], clause=clause,
                              point_hint=point, source_unit_id=row["clause_id"],
                              source_locator=f"article_clauses[clause_id={row['clause_id']}].content",
                              byte_sha256=_hex(content), canonical_sha256=_hex(normal(content)),
                              article_proof_spans_json=_json(proof).decode("utf8"),
                              alignment=alignment))
    verify_sha(path, P18_SHA)
    require(len(articles) == 714 and len(units) == 2280 and len(docs) == 4, "P18 inventory changed")
    return Catalogue("P18", P18, P18_SHA, docs, articles, units,
                     dict(quick_check="ok", foreign_key_violations=0))


def _seed(path: Path) -> Catalogue:
    verify_sha(path, SEED_SHA)
    data = json.loads(path.read_bytes().decode("utf8"))
    docs, articles = {}, {}
    require(data["schema_version"] == "2026.1", "unexpected F seed schema")
    for i, d in enumerate(data["documents"]):
        law = d["code"]
        require(law in SCOPE and law not in docs, "duplicate or unknown F document")
        docs[law] = dict(law_code=law, title=d["title"], official_number=d["official_number"],
                         doc_type=d["doc_type"], issuing_body=d["issuing_body"],
                         issued_date=d.get("issued_date"), government_uri=d.get("source_url"),
                         declared_status=d["status"], superseded_by=d["superseded_by_code"],
                         source_locator=f"/documents/{i}",
                         valid_from_inherited=d["effective_from"], valid_through_inherited=d["effective_to"])
        for j, row in enumerate(d["articles"]):
            number = _identifier(row["article_number"])
            require((law, number) not in articles, "duplicate F article")
            articles[law, number] = _article(
                "F-STATUTES", law, number, row["full_text"], row["title"], row["chapter_title"],
                f"/documents/{i}/articles/{j}/full_text",
                _original_dates(row.get("effective_from", d["effective_from"]),
                                row.get("effective_to", d["effective_to"])),
                row.get("verification_status"), row.get("verification_source"),
            )
    verify_sha(path, SEED_SHA)
    require(len(docs) == 17 and len(articles) == 882, "F seed inventory changed")
    return Catalogue("F-STATUTES", SEED, SEED_SHA, docs, articles, [], dict(schema=data["schema_version"]))


def _labels(article):
    return [span.clause for span in article["spans"] if span.kind == "clause"]


def _date_comparison(left, right):
    keys = ("valid_from_inherited", "valid_until_exclusive_candidate")
    if not left or not right:
        return "NOT_COMPARABLE"
    if any(left[k] != right[k] for k in keys):
        return "DIFFERENT_INHERITED_FIELDS"
    if left["valid_from_inherited"] is None:
        return "MISSING"
    return "SAME_INHERITED_FIELDS"


def _content_comparison(left, right):
    if left is None:
        return "F_ONLY"
    if right is None:
        return "P18_ONLY"
    if left["raw_sha256"] == right["raw_sha256"]:
        return "IDENTICAL_BYTES"
    if left["canonical_sha256"] == right["canonical_sha256"]:
        return "NFC_OR_WHITESPACE_ONLY"
    if _tone_signature(left["raw"]) == _tone_signature(right["raw"]):
        return "TONE_PLACEMENT_CANDIDATE"
    if set(_labels(left)) - set(_labels(right)):
        return "F_MISSING_CLAUSE"
    if set(_labels(right)) - set(_labels(left)):
        return "P18_MISSING_CLAUSE"
    return "CONTENT_DIFF"


def _verified_prerequisites(base, foundation):
    plan = base / "02-planning"
    verify_plan(plan)
    output = base / "03-knowledge"
    state_path = output / "STATE.json"
    safe_source(state_path)
    state = json.loads(state_path.read_bytes())
    require(state["owner"] == "03" and state["plan_manifest_sha256"] == PLAN, "invalid owner state")
    require(git(foundation, "rev-parse", "HEAD") == BASE, "wrong foundation")
    dependencies = {}
    for identifier in ("K04", "P0.3"):
        reference = state["tasks"][identifier]
        require(reference["state"] == "PASS" and str(reference["attempt"]).isdigit(),
                f"{identifier} prerequisite")
        receipt_path = base / "coordination/03" / identifier / reference["attempt"] / "receipt.json"
        verify_sha(receipt_path, reference["receipt_sha256"])
        receipt = json.loads(receipt_path.read_bytes())
        require((receipt["state"], receipt["id"], receipt["owner"], receipt["plan_manifest_sha256"])
                == ("PASS", identifier, "03", PLAN), "wrong receipt")
        dependencies[identifier] = reference["receipt_sha256"]
        if identifier == "P0.3":
            profile = next(row for row in receipt["outputs"] if row["path"] == "03-knowledge/profiles.json")
            verify_sha(output / "profiles.json", profile["sha256"])
    return dependencies


def compare(base: Path, foundation: Path | None = None):
    """Return pinned data and safe findings. No source body is printed."""
    if foundation is None:
        foundation = base.parent / "worktrees/vla-v3-foundation/PBL6_VietLawAssist_Unified"
    _verified_prerequisites(base, foundation)
    left, right = _p18(base / P18), _seed(foundation / SEED)
    findings = []
    p18_units = Counter(row["article_id"] for row in left.units)
    for law, number in sorted(left.articles.keys() | right.articles.keys()):
        before, after = left.articles.get((law, number)), right.articles.get((law, number))
        findings.append(dict(
            law_code=law, article_number=number, scope=SCOPE[law],
            key_status="SHARED" if before and after else "P18_ONLY" if before else "F_ONLY",
            comparison=_content_comparison(before, after),
            inherited_dates=_date_comparison(before, after), gate="PENDING_REVIEW",
            p18_id=before["id"] if before else None, seed_id=after["id"] if after else None,
            p18_clause_labels=_labels(before) if before else [],
            seed_clause_labels=_labels(after) if after else [],
            p18_source_units=p18_units[before["id"]] if before else 0,
            requires=["independent_official_source_comparison", "applicable_date_and_transition",
                      "reviewer_identity_and_rights"],
        ))
    require(Counter(r["key_status"] for r in findings) == {"SHARED": 714, "F_ONLY": 168},
            "unexpected key overlap")
    return left, right, findings


DDL = """
create table source(
    id text primary key, locator text not null, sha256 text not null
);
create table document(
    source_id text not null references source(id),
    law_code text not null,
    title text not null,
    metadata_json text not null,
    primary key(source_id, law_code)
);
create table article_version(
    id text primary key,
    source_id text not null,
    law_code text not null,
    article_number text not null,
    title text not null,
    chapter text not null,
    locator text not null,
    observed_date text,
    observed_through text,
    candidate_end_exclusive text,
    raw_sha256 text not null,
    canonical_sha256 text not null,
    codepoints integer not null,
    bytes integer not null,
    unicode_nfc integer not null,
    inherited_review text,
    inherited_source_ref text,
    structure_status text not null,
    gate text not null check(gate='PENDING_REVIEW'),
    unique(source_id,law_code,article_number),
    foreign key(source_id,law_code) references document(source_id,law_code)
);
create table source_span(
    article_id text not null references article_version(id),
    ordinal integer not null,
    unit_kind text not null,
    clause text,
    point text,
    start_cp integer not null check(start_cp >= 0),
    end_cp integer not null check(end_cp > start_cp),
    raw_sha256 text not null,
    canonical_sha256 text not null,
    primary key(article_id,ordinal)
);
create table p18_source_unit(
    ordinal integer primary key,
    article_id text not null references article_version(id),
    clause text not null,
    point_hint text,
    source_id text not null unique,
    locator text not null,
    raw_sha256 text not null,
    canonical_sha256 text not null,
    article_proof_spans_json text not null,
    alignment text not null
);
create table comparison(
    law_code text not null,
    article_number text not null,
    scope text not null,
    key_status text not null,
    relationship text not null,
    inherited_dates text not null,
    p18_id text references article_version(id),
    seed_id text references article_version(id),
    findings_json text not null,
    primary key(law_code,article_number)
);
create table version_edge(
    from_law text not null,
    to_law text not null,
    event_day text,
    relationship text not null,
    evidence text not null,
    review text not null check(review='PENDING_REVIEW'),
    primary key(from_law,to_law)
);
create table transition_candidate(
    law_code text not null,
    article_number text not null,
    effective_day text not null,
    trigger_label text not null,
    needed_facts_json text not null,
    legal_locator text not null,
    official_url text not null,
    review text not null check(review='PENDING_REVIEW'),
    foreign key(law_code,article_number) references comparison(law_code,article_number),
    primary key(law_code,article_number,trigger_label)
);
create virtual table catalogue_fts using fts5(
    article_id UNINDEXED, law_code, article_number, law_title, article_title,
    tokenize='unicode61 remove_diacritics 0'
);
"""
_SQL_TABLES = ("source", "document", "article_version", "source_span", "p18_source_unit",
               "comparison", "version_edge", "transition_candidate",
               "catalogue_fts_data", "catalogue_fts_idx", "catalogue_fts_content",
               "catalogue_fts_docsize", "catalogue_fts_config")


def _digest_rows(db, tables):
    info = {}
    for table in tables:
        rows = db.execute(f"select * from {table}").fetchall()
        row_bytes = sorted(_json([v.hex() if isinstance(v, bytes) else v for v in row]) for row in rows)
        info[table] = dict(rows=len(rows), sha256=sha256(b"\n".join(row_bytes)).hexdigest())
    return dict(tables=info, sha256=sha256(_json(info)).hexdigest())


def _populate(db, p18, seed, findings):
    db.executescript("pragma foreign_keys=on; pragma journal_mode=delete; " + DDL)
    for catalog in (p18, seed):
        db.execute("insert into source values(?,?,?)", (catalog.name, catalog.locator, catalog.expected_sha256))
        for law, doc in sorted(catalog.documents.items()):
            db.execute("insert into document values(?,?,?,?)",
                       (catalog.name, law, doc["title"], _json(doc).decode("utf8")))
        for (law, number), row in sorted(catalog.articles.items()):
            keys = ("law_code", "article_number", "metadata_title", "chapter_label", "source_locator",
                    "valid_from_inherited", "valid_through_inherited",
                    "valid_until_exclusive_candidate", "raw_sha256", "canonical_sha256", "codepoints",
                    "bytes", "unicode_nfc", "metadata_review", "metadata_source", "structure")
            db.execute("insert into article_version values(" + ",".join(["?"] * 19) + ")",
                       (row["id"], catalog.name, *(row[k] for k in keys), "PENDING_REVIEW"))
            db.execute("insert into catalogue_fts values(?,?,?,?,?)",
                       (row["id"], law, number, catalog.documents[law]["title"], row["metadata_title"]))
            for i, span in enumerate(row["spans"]):
                require(verify_span(row["raw"], span), "source span disagreement")
                db.execute("insert into source_span values(?,?,?,?,?,?,?,?,?)",
                           (row["id"], i, span.kind, span.clause, span.point, span.start, span.end,
                            span.raw_sha256, span.canonical_sha256))
        for item in catalog.units:
            keys = ("sequence", "article_id", "clause", "point_hint", "source_unit_id", "source_locator",
                    "byte_sha256", "canonical_sha256", "article_proof_spans_json", "alignment")
            db.execute("insert into p18_source_unit values(?,?,?,?,?,?,?,?,?,?)", tuple(item[k] for k in keys))
    for row in findings:
        keys = ("law_code", "article_number", "scope", "key_status", "comparison", "inherited_dates",
                "p18_id", "seed_id")
        db.execute("insert into comparison values(?,?,?,?,?,?,?,?,?)",
                   (*(row[k] for k in keys), _json(row).decode("utf8")))
    for law, doc in sorted(seed.documents.items()):
        if doc["superseded_by"]:
            target = seed.documents[doc["superseded_by"]]
            db.execute("insert into version_edge values(?,?,?,?,?,?)",
                       (law, doc["superseded_by"], target["valid_from_inherited"],
                        "SUPERSESSION_CANDIDATE", doc["source_locator"], "PENDING_REVIEW"))
    for law, number, day, trigger, facts, locator, url in TRANSITION_CANDIDATES:
        db.execute("insert into transition_candidate values(?,?,?,?,?,?,?,?)",
                   (law, number, day, trigger, _json(facts).decode("utf8"), locator, url, "PENDING_REVIEW"))


def verify_projection(db):
    """Require the full multiset, including labels, to match the source projection."""
    expected = Counter(map(tuple, db.execute("""
        SELECT a.id, a.law_code, a.article_number, d.title, a.title
        FROM article_version AS a JOIN document AS d
        ON d.source_id=a.source_id AND d.law_code=a.law_code
    """)))
    observed = Counter(map(tuple, db.execute("""
        SELECT article_id,law_code,article_number,law_title,article_title FROM catalogue_fts
    """)))
    count = db.execute("SELECT count(*) FROM article_version").fetchone()[0]
    require(len(expected)==count and sum(expected.values())==count and observed==expected,
            "FTS law identity or label mismatch")
    return count


def _checks(db):
    quick = db.execute("pragma quick_check").fetchall()
    integrity = db.execute("pragma integrity_check").fetchall()
    fks = db.execute("pragma foreign_key_check").fetchall()
    spans = db.execute("""
        select count(*) from source_span s join article_version a on a.id=s.article_id
        where s.end_cp>a.codepoints
    """).fetchone()[0]
    bad_proof = db.execute("""
      select count(*) from p18_source_unit as u
      join article_version as a on u.article_id=a.id
      join json_each(u.article_proof_spans_json) as proof
      where json_extract(proof.value,'$.start') < 0
         or json_extract(proof.value,'$.end') > a.codepoints
         or json_extract(proof.value,'$.end') <= json_extract(proof.value,'$.start')
    """).fetchone()[0]
    require(quick == [("ok",)] and integrity == [("ok",)] and not fks
            and spans == 0 and bad_proof == 0, "failed database audit")
    ft = verify_projection(db)
    return dict(quick_check="ok", integrity_check="ok", foreign_key_violations=0,
                invalid_spans=0, fts_metadata_rows=ft)


def create_snapshot(path: Path, p18, seed, findings):
    safe_source(path, existing=False)
    if os.path.lexists(path):
        raise FileExistsError(path)
    tmp = path.with_name(f".{uuid4().hex}.sqlite")
    try:
        with tmp.open("xb"):
            pass
        with closing(sqlite3.connect(tmp)) as db, db:
            db.execute("pragma application_id=1447846198")
            db.execute("pragma user_version=1")
            _populate(db, p18, seed, findings)
            db.execute("insert into catalogue_fts(catalogue_fts) values('integrity-check')")
            db.commit()
            checks = _checks(db)
            content = _digest_rows(db, _SQL_TABLES[:-5])
            index = _digest_rows(db, _SQL_TABLES[-5:])
            results = dict(checks=checks, logical_sha256=content["sha256"],
                           logical_tables=content["tables"], index_sha256=index["sha256"],
                           index_tables=index["tables"])
        with tmp.open("rb+") as fp:
            fp.flush()
            os.fsync(fp.fileno())
        expected = file_digest(tmp)
        tmp.rename(path)
        with closing(_safe_db(path, expected)) as db:
            require(_checks(db) == checks, "database readback changed")
            require(_digest_rows(db, _SQL_TABLES[:-5]) == content, "logical readback changed")
            require(_digest_rows(db, _SQL_TABLES[-5:]) == index, "index readback changed")
    finally:
        tmp.unlink(missing_ok=True)
    return dict(results, sqlite_file_sha256=expected, sqlite_file_bytes=path.stat().st_size,
                sqlite_version=sqlite3.sqlite_version, fts_tokenizer=TOKENIZER,
                counts=dict(comparison_rows=len(findings), p18_source_units=len(p18.units),
                            inherited_articles=len(p18.articles) + len(seed.articles),
                            distinct_documents=len(seed.documents), officially_verified=0),
                comparison_counts=dict(Counter(row["comparison"] for row in findings)),
                key_status_counts=dict(Counter(row["key_status"] for row in findings)),
                inherited_date_counts=dict(Counter(row["inherited_dates"] for row in findings)),
                article_unit_alignment=dict(Counter(row["alignment"] for row in p18.units)))


def find_topics(db, query: str, limit=10):
    """Return metadata cards only. Scope and temporal authority are not inferred."""
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFC", query), flags=re.UNICODE)
    require(0 < limit <= 100 and len(words) <= 32, "invalid metadata query")
    if not words or all(w.upper() in {"OR", "NOT", "AND", "NEAR"} for w in words):
        return []
    expression = " ".join(f'"{token}"' for token in words)
    rows = db.execute("""
        select v.id,v.law_code,v.article_number,v.title,v.gate
        from catalogue_fts as f join article_version as v on v.id=f.article_id
        where catalogue_fts match ? order by bm25(catalogue_fts),v.id limit ?
    """, (expression, limit)).fetchall()
    return [dict(zip(("id", "law_code", "article_number", "title", "gate"), row)) for row in rows]


def coverage(db):
    groups = dict(db.execute("select law_code,count(*) from comparison group by law_code"))
    return dict(snapshot_status="PENDING_REVIEW", authoritative_rows=0,
                counts_are="distinct inherited candidate article keys by scope; not legal coverage",
                modes={mode: dict(source_candidates={law: groups.get(law, 0) for law in laws},
                                  verified_sources=[], gate="INSUFFICIENT_APPROVED_EVIDENCE")
                       for mode, laws in MODES.items()})


def _new_bytes(path, value):
    tmp = path.with_name(f".{uuid4().hex}.tmp")
    try:
        with tmp.open("xb") as fp:
            fp.write(value)
            fp.flush()
            os.fsync(fp.fileno())
        tmp.rename(path)
    finally:
        tmp.unlink(missing_ok=True)


def build(base: Path, workspace: Path):
    require(git(workspace, "branch", "--show-current") == "codex/vla-v3-knowledge", "wrong branch")
    foundation = workspace.parent.parent / "vla-v3-foundation" / workspace.name
    left, right, findings = compare(base, foundation)
    out = base / "03-knowledge"
    destination = out / "legal-snapshot"
    coverage_path = out / "coverage-8.json"
    for path in (destination, coverage_path):
        safe_source(path, existing=False)
    if destination.exists() or coverage_path.exists():
        raise FileExistsError("Use the existing K06 draft or reconcile the interrupted write")
    staging = out / "evidence/K06" / (".legal-snapshot." + uuid4().hex)
    safe_source(staging, existing=False)
    staging.mkdir(parents=True)
    db_path = staging / "legal.sqlite"
    try:
        actual = create_snapshot(db_path, left, right, findings)
        with closing(_safe_db(db_path, actual["sqlite_file_sha256"])) as db:
            bounds = coverage(db)
        audit = dict(version="3.0-plan.2", schema_version=1, status="PENDING_HUMAN_REVIEW",
                     rights_scope="owner 03 local metadata and technical reconciliation",
                     byte_offsets="Source locators are SQLite logical row/column or JSON Pointer."
                                  " Spans use half-open Unicode codepoint offsets in that decoded field.",
                     cutoff_date=None, tokenizer=TOKENIZER, date_policy=DATE_POLICY,
                     candidates_are_not_authority=True, verified_for_citation=False,
                     code_sha=git(workspace, "rev-parse", "HEAD"),
                     module_sha256=file_digest(Path(__file__)), plan_manifest_sha256=PLAN,
                     checked_at_utc=datetime.now(timezone.utc).isoformat(),
                     normalizer="NFC then Python str.split whitespace collapse for comparison; no content rewrite",
                     logical_hash="JSON compact ordered rows per table with LF joining, UTF-8 and SHA-256",
                     inputs={x.name: dict(locator=x.locator, sha256=x.expected_sha256,
                                          metrics=x.checks) for x in (left, right)},
                     prerequisite_receipts=_verified_prerequisites(base, foundation),
                     limitations=["FTS5 indexes legal document and article labels only.",
                                  "No article, clause or point text is copied into the draft.",
                                  "Candidate intervals are copied mechanically and are not inferred as law.",
                                  "No subject-matter signing, citation, training or distribution clearance.",
                                  "Explicit line-start segmentation is partial and occasionally ambiguous."],
                     **actual)
        _new_bytes(staging / "comparison.jsonl", b"".join(_json(row) + b"\n" for row in findings))
        _new_bytes(staging / "coverage-8.json", _json(bounds, pretty=True))
        for name in ("comparison.jsonl", "coverage-8.json"):
            path = staging / name
            audit.setdefault("artifacts", {})[name] = dict(sha256=file_digest(path), bytes=path.stat().st_size)
        _new_bytes(staging / "MANIFEST.json", _json(audit, pretty=True))
        staging.rename(destination)
        verify_sha(destination / "legal.sqlite", audit["sqlite_file_sha256"])
        verify_sha(destination / "comparison.jsonl", audit["artifacts"]["comparison.jsonl"]["sha256"])
        _new_bytes(coverage_path, (destination / "coverage-8.json").read_bytes())
        verify_sha(coverage_path, audit["artifacts"]["coverage-8.json"]["sha256"])
    finally:
        if staging.is_dir():
            for file in staging.iterdir():
                file.unlink()
            staging.rmdir()
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path.home() / ".codex/vietlaw-v3")
    parser.add_argument("--build-draft", action="store_true", required=True)
    args = parser.parse_args()
    report = build(args.base, Path.cwd())
    print(json.dumps({"state": report["status"], "counts": report["counts"],
                      "comparisons": report["comparison_counts"],
                      "integrity": report["checks"], "logical_sha256": report["logical_sha256"],
                      "sqlite_file_sha256": report["sqlite_file_sha256"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
