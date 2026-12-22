"""Build and query a source-pinned, date-aware Vietnamese legal corpus.

The compatibility tables contain the full research inventory. Only dated
lookup in legal_editions proves that a text matches an official source and
its recorded publication interval. Application to a fact pattern is separate.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unicodedata

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.data.text_norm import escape_fts5_query, normalize_for_search
from VietLawAssist_Cloud_V2.rag.effective_text import VBQPPL_END, bind_edition, edition_end
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from research.v3.knowledge.legal import (
    P18_SHA, SEED, SEED_SHA, TRANSITION_CANDIDATES, _p18, _seed, normal, parse_structure, verify_span,
)

from research.v3.unified.legal_publication import LABOR_BODY, LABOR_GAZETTE, LABOR_GAZETTE_SHA256

CHECKED_THROUGH = date(2026, 12, 14)
OFFICIAL = "evidence/official-recheck/official-evidence.json"
PENAL = "evidence/penal-audit/audit.json"
DATES = "evidence/time-matrix-002/audit.json"
SPECIAL = "evidence/special-laws/audit.json"
LABOR = "evidence/labor-history-029/original.json"
LABOR_AMENDMENTS = "evidence/labor-history-029/changes.json"
SNAPSHOT = "legal-snapshot/legal.sqlite"
UNITS = "evidence/source-units-003/audit.json"
EVIDENCE_PINS = {
    OFFICIAL: "3741bedac8367cf1b5e49a7377c1c7feff438665e58f4278309109f86b6a0ff5",
    PENAL: "d480dc6b9a91ea80e23dd647c3498b3243518361c16d7be6fa2ba05f4f24fc94",
    DATES: "639e629015d6d46a10ef411f24ec6f70f5f86985b8fb74c8e1a1d66cb07e2567",
    SPECIAL: "227c8447a4fac9e144d896a34639de0011af90d092e156232b8088a7246a9635",
    LABOR: "b5b5bf3ea304f074aedb478b8cf337b27c281a2841b6e11f656c758d99582bad",
    LABOR_AMENDMENTS: "e7bac3b6a1ff6d626c46dfdfabffbe46a12ed03d02c12ddf8aa3377e4c93a7e5",
    SNAPSHOT: "69be6cfd717ba82544bcf5dee790c6e73b6b05aa8c1f04fa4b16ba7eac26dd92",
    UNITS: "f5d390254428a7e8c3449a8e44c563d11771fc8112f8e42f33cdb42bdad899c1",
}
COURSE = "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_curriculum_2026.json"
COURSE_SHA256 = "045baefa097fcd732a22b678f9ea0f5adb9cd8c1add52215670dd68b5b3ecd19"
COURSE_SIZE = 71
MATCH = "MATCH_NFC_WHITESPACE"
PRODUCTION_DB = "vietlaw_legal.db"
AUDIT_NAME = "audit.json"
LAW64_ORIGIN = date(2025, 4, 1)
LAW87_AMENDED = date(2025, 7, 1)
LAW87_URL = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/7/87-2025-qh15.pdf"
LAW87_PDF_SHA256 = "9611ab855396f3bf198578f5df9f162c8a23b46cdca6b4db604ea7f498174ea9"
# Article 1, clauses 20–22. The three marked replacement clauses were compared
# visually with pages 9–10 of the pinned scan. OCR cannot preserve all labels.
LEGISLATION_AMENDED = {
    "54": ("2", 20, 9, "09999ec1fb3cd2540128e919b38411b81807eb8202cc0de298d49f40c6f2f138"),
    "55": ("3", 21, 10, "2976c73e3fd9f9889b0ddb430a3a339b3d06af5ca3e0fc7a99ce962a1d95316c"),
    "57": ("2", 22, 10, "c44ff04251347f80f20640e4e5e1d8f17a67a2d7b9d178d305d09a375ab68052"),
}

SCHEMA = """
CREATE TABLE legal_article_audit(
    master_id TEXT PRIMARY KEY REFERENCES articles(id),
    key_status TEXT NOT NULL, relationship TEXT NOT NULL, inherited_dates TEXT NOT NULL,
    p18_start TEXT, p18_end_exclusive TEXT, seed_start TEXT, seed_end_exclusive TEXT,
    p18_units INTEGER NOT NULL CHECK(p18_units >= 0),
    source_selection TEXT NOT NULL, source_locator TEXT NOT NULL, candidate_url TEXT,
    official_text_check TEXT NOT NULL, disposition TEXT NOT NULL,
    content_sha256 TEXT NOT NULL, notes TEXT NOT NULL
);
CREATE TABLE legal_editions(
    edition_id TEXT PRIMARY KEY, master_id TEXT NOT NULL REFERENCES articles(id),
    instrument TEXT NOT NULL, valid_from TEXT NOT NULL, valid_until_exclusive TEXT,
    source_url TEXT NOT NULL, content TEXT NOT NULL, normalization_sha256 TEXT NOT NULL,
    evidence_ref TEXT NOT NULL, source_locator TEXT NOT NULL, applicability_note TEXT NOT NULL,
    CHECK (valid_until_exclusive IS NULL OR valid_from < valid_until_exclusive),
    UNIQUE(master_id, valid_from)
);
CREATE INDEX legal_editions_article ON legal_editions(master_id, valid_from);
CREATE TABLE legal_units(
    unit_id TEXT PRIMARY KEY, edition_id TEXT NOT NULL REFERENCES legal_editions(edition_id),
    kind TEXT NOT NULL CHECK(kind IN ('article','lead','clause','point')),
    clause TEXT, point TEXT, content TEXT NOT NULL, start_cp INTEGER NOT NULL,
    end_cp INTEGER NOT NULL CHECK(end_cp > start_cp), raw_sha256 TEXT NOT NULL,
    UNIQUE(edition_id, start_cp, kind)
);
CREATE INDEX legal_units_coordinate ON legal_units(edition_id, kind, clause, point);
CREATE TABLE legal_transition(
    transition_id TEXT PRIMARY KEY, master_id TEXT NOT NULL REFERENCES articles(id),
    boundary_date TEXT NOT NULL, trigger TEXT NOT NULL, required_facts TEXT NOT NULL,
    instrument TEXT NOT NULL, source_url TEXT NOT NULL
);
CREATE VIRTUAL TABLE legal_editions_fts USING fts5(
    edition_id UNINDEXED, title, content, tokenize="unicode61 remove_diacritics 0"
);
"""


def _hash(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _pinned_bytes(path: Path, expected: str) -> bytes:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Expected a regular input file: {path.name}")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"Input SHA256 changed: {path.name}")
    return raw


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _official_url(url: str) -> bool:
    from re import fullmatch
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return False
    if parsed.netloc == "vbpl-bientap-gateway.moj.gov.vn":
        return (
            not (parsed.query or parsed.fragment)
            and fullmatch(r"/api/qtdc/public/doc/[0-9]+", parsed.path) is not None
        )
    return parsed.netloc in {
        "vbpl.vn", "vanban.chinhphu.vn", "xaydungchinhsach.chinhphu.vn",
        "datafiles.chinhphu.vn", "congbao.chinhphu.vn", "congbaocdn.chinhphu.vn",
    }


def _clean(value: str) -> str:
    value = unicodedata.normalize("NFC", value)
    if "\ufffd" in value or any(
        unicodedata.category(ch) in {"Cc", "Cs"} and ch not in "\r\n\t" for ch in value
    ):
        raise ValueError("Corpus text has control or replacement characters")
    return value.strip()


@dataclass(frozen=True)
class Verification:
    method: str
    url: str
    reference: str
    location: dict
    text_sha256: str

    def matches(self, text: str) -> bool:
        return self.text_sha256 == _hash(normal(text))


@dataclass(frozen=True)
class Edition:
    instrument: str
    start: date
    through_exclusive: date | None
    content: str
    proof: Verification
    applicability_note: str = ""


def _read_comparison(path: Path) -> dict:
    _pinned_bytes(path, EVIDENCE_PINS[SNAPSHOT])
    if any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("Snapshot must have no SQLite sidecar")
    uri = path.absolute().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Comparison database failed SQLite integrity check")
        rows = db.execute(
            "SELECT law_code, article_number, findings_json FROM comparison ORDER BY law_code, article_number"
        ).fetchall()
    _pinned_bytes(path, EVIDENCE_PINS[SNAPSHOT])
    return {(law, number): json.loads(findings) for law, number, findings in rows}


def _verification_index(evidence: dict) -> dict[tuple[str, str], list[tuple[str, Verification]]]:
    """Preserve all available official comparisons and their source coordinates."""
    index = defaultdict(list)
    original = evidence[OFFICIAL]
    for row in original["rows"]:
        code, number = row["code"], row["article"]
        source = row["official_source"]
        link = original["official_html"].get(source) or original["official_pdf"][source]
        for candidate, check in row["comparisons"].items():
            index[code, number].append((candidate, Verification(
                check["comparison"], link["url"], OFFICIAL, row["location"],
                row["official_normalized_sha256"],
            )))
    penal = evidence[PENAL]
    for row in penal["rows"]:
        index[row["code"], row["article"]].append(("F-STATUTES", Verification(
            row["body_comparison"]["comparison"], penal["source"]["url"], PENAL,
            row.get("location") or {}, row.get("official_normalized_body_sha256") or "",
        )))
    for document in evidence[SPECIAL]["documents"]:
        for row in document.get("rows", []):
            index[document["code"], str(row["article"])].append(("F-STATUTES", Verification(
                row["body_comparison"], document["official_url"], SPECIAL,
                {"heading_html_id": row.get("official_heading_id"), "article": row["article"]},
                row.get("official_body_sha256") or "",
            )))
    labor = evidence[LABOR]
    for row in labor["articles"]:
        index["BLLD2019", str(row["article"])].append(("F-STATUTES", Verification(
            row["comparison"], labor["url"], LABOR,
            {"heading_html_id": row["heading_id"], "article": row["article"]}, row["sha256"],
        )))
    return index


def _best_match(body, sources, comparisons):
    for candidate, proof in comparisons:
        if sources.get(candidate) and proof.method == MATCH and proof.matches(body):
            if not _official_url(proof.url):
                raise ValueError("Invalid official-source domain in pinned evidence")
            return proof
    return None


def _begin_for_penal(number: str) -> tuple[date, str] | None:
    if number in {"7", "9", "12"}:
        return date(2018, 1, 1), "100/2015/QH13, 12/2017/QH14"
    if number in {"250", "252"}:
        return date(2025, 7, 1), "100/2015/QH13, 86/2025/QH15"
    return None


def _clause_digests(body: str) -> dict[str, str]:
    return {span.clause: span.canonical_sha256
            for span in parse_structure(body) if span.kind == "clause"}


def _rationalized_legislation(number: str, body: str, original: str) -> Verification:
    clause, amendment, page, amended_sha = LEGISLATION_AMENDED[number]
    changed = _clause_digests(body)
    previous = _clause_digests(original)
    if changed.get(clause) != amended_sha or changed.keys() != previous.keys() or any(
        changed[key] != previous[key] for key in changed if key != clause
    ):
        raise ValueError(f"Law 87 replacement or unchanged original wording drifted: Article {number}")
    return Verification(
        "SIGNED_SCAN_VISUAL_AND_ORIGINAL", LAW87_URL, DATES,
        {"pdf_sha256": LAW87_PDF_SHA256, "pdf_page": page, "article": 1,
         "clause": amendment, "target_clause_sha256": amended_sha},
        _hash(normal(body)),
    )


def _editions(key, article, doc, proof, boundaries) -> list[Edition]:
    law, number = key
    body = article["content"]
    instrument = doc["official_number"]
    if law == "BLDS2015" and proof:
        return [Edition(
            instrument, date(2017, 1, 1), None, body, proof,
            "Giao dịch xác lập trước ngày 01/01/2017 cần đối chiếu Điều 688.",
        )]
    if law == "BLHS2015" and proof and (penal_date := _begin_for_penal(number)):
        start, instrument = penal_date
        return [Edition(
            instrument, start, None, body, proof,
            "Xét riêng ngày hành vi, quy định có lợi và điều khoản chuyển tiếp áp dụng.",
        )]
    if law == "BLLD2019" and number in LABOR_BODY and proof:
        return [Edition(
            "45/2019/QH14", date(2021, 1, 1), date(2027, 3, 1), body, proof,
            "Đối chiếu lịch nghỉ và hiệu lực phần sửa đổi với Luật 52/2026/QH16.",
        )]
    if law == "VBQPPL2025":
        bound = boundaries.get(key)
        if number in LEGISLATION_AMENDED and bound:
            article_number = int(number)
            row = RetrievedDoc(
                doc_id=f"{law}_D{number}", doc_type="article", title=article["title"],
                content=body, law_code=law, article_number=article_number,
            )
            original = bind_edition(row, LAW64_ORIGIN)
            if original is None or _hash(normal(original.content)) != bound["official_sha256"]:
                raise ValueError(f"Historical wording does not match the official hash: {law} {number}")
            original_proof = Verification(
                MATCH, bound["url"], DATES, bound["location"], bound["official_sha256"],
            )
            amended_proof = _rationalized_legislation(number, body, original.content)
            return [
                Edition(instrument, LAW64_ORIGIN, LAW87_AMENDED, _clean(original.content), original_proof),
                Edition(
                    "64/2025/QH15, 87/2025/QH15", LAW87_AMENDED, None, body, amended_proof,
                    "Điều 3 Luật 87/2025/QH15 quy định chuyển tiếp riêng cho văn bản cấp huyện.",
                ),
            ]
        if proof and number in {"53", "58", "71", "72"}:
            return [Edition(
                instrument, LAW64_ORIGIN, None, body, proof,
                "Điều 72 quy định các trường hợp chuyển tiếp cần xét riêng.",
            )]
    return []


@dataclass(frozen=True)
class PublishedAddition:
    title: str
    editions: tuple[Edition, ...]


_ADDITIONAL_SOURCE_LAWS = {
    "law_public": frozenset(("HP2013", "XLVPHC2012")),
    "law_family": frozenset(("HNGD2014", "BLLD2019")),
    "law_procedure": frozenset(("VBQPPL2015", "VBQPPL2025", "BLTTHS2015", "BLHS2015", "TCTAND2024")),
    "law_traffic": frozenset(("TTATGTDB2024",)),
    "law_special": frozenset(("ND1442021", "ND2822025", "ND1682024", "TTATGTDB2024",
                              "PCTN2018", "LDD2013", "LDD2024")),
}


# Exact source IDs this receipt may add to the inventory outside the pinned seed.
_OFFICIAL_EXPANSIONS = {"law_traffic": {("TTATGTDB2024", "11"): "Chương II: Quy tắc giao thông đường bộ"}}


def _publication_addition(rows: list[dict]) -> PublishedAddition:
    editions = []
    for row in rows:
        proof = Verification(
            row["method"], row["url"], row["evidence_journal"],
            row["locator"], row["text_sha256"],
        )
        editions.append(Edition(
            row["instrument"], date.fromisoformat(row["start"]),
            date.fromisoformat(row["end"]) if row["end"] else None,
            _clean(row["content"]), proof, row.get("applicability_note", ""),
        ))
    return PublishedAddition(rows[-1].get("title", ""), tuple(editions))


def _load_additional_editions(
    paths: Mapping[str, Path], seed_keys: set[tuple[str, str]], occupied: set[tuple[str, str]],
) -> tuple[dict[tuple[str, str], PublishedAddition], dict[str, str]]:
    unknown = paths.keys() - _ADDITIONAL_SOURCE_LAWS.keys()
    if unknown:
        raise ValueError(f"Unknown official receipt provider: {', '.join(sorted(unknown))}")
    additions = {}
    pins = {}
    for provider, path in sorted(paths.items()):
        path = Path(path).resolve(strict=True)
        digest_before = sha256(path.read_bytes()).hexdigest()
        module = import_module(f"{__package__}.{provider}")
        rows_by_key = module.load_editions(path)
        if not rows_by_key or sha256(path.read_bytes()).hexdigest() != digest_before:
            raise ValueError(f"{provider}: official receipt is empty or changed while reading")
        pins[f"{provider}/verified.json"] = digest_before
        for (law, number), rows in rows_by_key.items():
            key = law, str(number)
            expansion = _OFFICIAL_EXPANSIONS.get(provider, {})
            if (law not in _ADDITIONAL_SOURCE_LAWS[provider] or not rows
                    or (expansion and key not in expansion)
                    or (key not in seed_keys and key not in expansion)):
                raise ValueError(f"{provider}: unexpected article in official receipt: {law}:{number}")
            if key in occupied or key in additions:
                raise ValueError(f"{provider}: duplicate official receipt for {law}:{number}")
            if any(row["law"] != law or str(row["article"]) != key[1] for row in rows):
                raise ValueError(f"{provider}: mismatched edition identity for {law}:{number}")
            addition = _publication_addition(rows)
            list(_checked_editions(f"{law}_D{number}", list(addition.editions)))
            additions[key] = addition
    return additions, pins


def _external_editions(criminal_sources: Path | None, social_evidence: Path | None) -> dict:
    external = {}
    if criminal_sources is not None:
        from research.v3.unified.law_criminal import verified_criminal_editions

        for number, rows in verified_criminal_editions(criminal_sources).items():
            if not rows:
                raise ValueError("No edition in the criminal source record")
            editions = []
            for row in rows:
                proof = Verification(
                    "OFFICIAL_CONSOLIDATED_AND_AMENDMENTS", row.url, "law_criminal",
                    row.location, row.text_sha256,
                )
                editions.append(Edition(
                    row.instrument, row.start, row.through_exclusive, _clean(row.content), proof,
                    getattr(row, "applicability_note", "Đối chiếu Điều 7 và các điều khoản chuyển tiếp."),
                ))
            external["BLHS2015", str(number)] = PublishedAddition(rows[-1].title, tuple(editions))
    if social_evidence is not None:
        from research.v3.unified.law_social import load_social_editions

        for (law, number), rows in load_social_editions(social_evidence).items():
            if law not in {"BLLD2019", "HP2013", "XLVPHC2012", "HNGD2014", "VBQPPL2015"} or not rows:
                raise ValueError("Unexpected social corpus expansion key")
            external[law, str(number)] = _publication_addition(rows)
    return external


def _reconcile_extension(existing: list[Edition], updates: tuple[Edition, ...]) -> list[Edition]:
    """Overlay better-dated official editions and preserve earlier verified text."""
    result = list(updates)
    for old in existing:
        survivors = [old]
        for new in updates:
            next_survivors = []
            for segment in survivors:
                if (segment.through_exclusive and segment.through_exclusive <= new.start) or (
                    new.through_exclusive and new.through_exclusive <= segment.start
                ):
                    next_survivors.append(segment)
                    continue
                if segment.proof.text_sha256 != new.proof.text_sha256:
                    raise ValueError("Independent dated statutory text conflicts over the same day")
                if segment.start < new.start:
                    next_survivors.append(replace(segment, through_exclusive=new.start))
                if new.through_exclusive and (
                    not segment.through_exclusive or new.through_exclusive < segment.through_exclusive
                ):
                    next_survivors.append(replace(segment, start=new.through_exclusive))
            survivors = next_survivors
        result.extend(survivors)
    return sorted(result, key=lambda row: row.start)


def _checked_editions(master_id: str, editions: list[Edition]):
    previous: Edition | None = None
    for edition in sorted(editions, key=lambda row: row.start):
        if edition.through_exclusive is not None and edition.through_exclusive <= edition.start:
            raise ValueError(f"Invalid edition interval for {master_id}")
        if not edition.proof.matches(edition.content) or not _official_url(edition.proof.url):
            raise ValueError(f"Edition integrity check failed for {master_id}")
        if previous and (previous.through_exclusive is None or previous.through_exclusive > edition.start):
            raise ValueError(f"Overlapping editions for {master_id}")
        yield f"{master_id}@{edition.start.isoformat()}", edition
        previous = edition


def _populate(db, articles, selected, transitions, metadata):
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    totals = Counter()
    for article in articles:
        master_id, stage, editions = selected[article["law_code"], str(article["article_number"])]
        db.execute("INSERT INTO legal_article_audit VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", stage)
        for edition_id, edition in _checked_editions(master_id, editions):
            db.execute("INSERT INTO legal_editions VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                edition_id, master_id, edition.instrument, edition.start.isoformat(),
                edition.through_exclusive.isoformat() if edition.through_exclusive else None,
                edition.proof.url, edition.content, edition.proof.text_sha256, edition.proof.reference,
                _json(edition.proof.location), edition.applicability_note,
            ))
            totals["editions"] += 1
            db.execute("INSERT INTO legal_editions_fts VALUES (?,?,?)", (
                edition_id, normalize_for_search(f"{article['law_code']} {article['title']}"),
                normalize_for_search(edition.content),
            ))
            try:
                spans = parse_structure(edition.content)
            except ValueError:
                spans = []
                unit_id = f"{edition_id}:article"
                db.execute("INSERT INTO legal_units VALUES (?,?,?,?,?,?,?,?,?)", (
                    unit_id, edition_id, "article", None, None, edition.content,
                    0, len(edition.content), _hash(edition.content),
                ))
                totals["ambiguous_structure"] += 1
                totals["article"] += 1
            for span in spans:
                if not verify_span(edition.content, span):
                    raise ValueError(f"Unit offset integrity check failed for {edition_id}")
                key = ".".join(filter(None, (span.kind, span.clause, span.point)))
                db.execute("INSERT INTO legal_units VALUES (?,?,?,?,?,?,?,?,?)", (
                    f"{edition_id}:{key}", edition_id, span.kind, span.clause, span.point,
                    edition.content[span.start:span.end], span.start, span.end, span.raw_sha256,
                ))
                totals[span.kind] += 1
    db.executemany("INSERT INTO legal_transition VALUES (?,?,?,?,?,?,?)", transitions)
    db.executemany("INSERT INTO corpus_metadata(key,value) VALUES (?,?)", metadata.items())
    if db.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("Foreign-key violations in legal corpus")
    db.commit()
    db.execute("VACUUM")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Final corpus failed SQLite integrity check")
    return dict(totals)


def build(
    workspace: Path, knowledge: Path, p18_path: Path, output: Path, *, include_course: bool = False,
    criminal_sources: Path | None = None, social_evidence: Path | None = None,
    additional_evidence: Mapping[str, Path] | None = None,
) -> dict:
    """Publish a new directory only after all pins, hashes, and SQL checks pass."""
    workspace, knowledge, p18_path, output = map(
        lambda path: Path(path).resolve(), (workspace, knowledge, p18_path, output)
    )
    if output.exists():
        raise FileExistsError(output)
    p18, seed = _p18(p18_path), _seed(workspace / SEED)
    evidence = {
        rel: json.loads(_pinned_bytes(knowledge / rel, digest).decode("utf-8"))
        for rel, digest in EVIDENCE_PINS.items() if rel != SNAPSHOT
    }
    comparison = _read_comparison(knowledge / SNAPSHOT)
    if set(comparison) != set(seed.articles) or set(p18.articles) - set(seed.articles):
        raise ValueError("Snapshot keys do not match candidate sources")
    unit_audit = evidence[UNITS]["counts"]
    if unit_audit["units"] != len(p18.units):
        raise ValueError("Expected source unit audit is incomplete")

    fixture = json.loads(_pinned_bytes(workspace / SEED, SEED_SHA).decode("utf-8"))
    extensions = _external_editions(criminal_sources, social_evidence)
    additions, additional_pins = _load_additional_editions(
        additional_evidence or {}, set(seed.articles), set(extensions),
    )
    extensions.update(additions)
    outside_seed = set(extensions) - set(seed.articles)
    official_chapters = {
        key: chapter for provider in (additional_evidence or {})
        for key, chapter in _OFFICIAL_EXPANSIONS.get(provider, {}).items()
    }
    opt_in_articles = outside_seed & official_chapters.keys()
    documents_by_law = {doc["code"]: doc for doc in fixture["documents"]}
    for law, number in sorted(outside_seed):
        addition = extensions[law, number]
        if law not in documents_by_law or not number.isdecimal() or not addition.title:
            raise ValueError(f"External article lacks catalogue metadata: {law}:{number}")
        documents_by_law[law]["articles"].append({
            "article_number": int(number), "title": addition.title,
            "chapter_title": official_chapters.get((law, number), ""),
        })
    verification = _verification_index(evidence)
    boundaries = {(r["code"], r["article"]): r for r in evidence[DATES]["rows"]}
    labor_changes = evidence[LABOR_AMENDMENTS]
    if (labor_changes["bulletin"] != LABOR_GAZETTE
            or labor_changes["bulletin_sha256"] != LABOR_GAZETTE_SHA256
            or labor_changes["printed_effective"] != "2027-03-01"):
        raise ValueError("Unexpected Labor Code consolidation or amendment date")
    labor_original = {str(row["article"]): row for row in evidence[LABOR]["articles"]}
    articles = []
    stages = {}
    audit = []
    for doc in fixture["documents"]:
        law = doc["code"]
        for row in doc["articles"]:
            number = str(row["article_number"])
            key = (law, number)
            master = f"{law}_D{number}"
            source_seed, source_p18 = seed.articles.get(key), p18.articles.get(key)
            addition = extensions.get(key)
            candidates = {"F-STATUTES": source_seed, "P18": source_p18}
            source_name = "P18" if key == ("BLHS2015", "9") else "F-STATUTES"
            source = candidates[source_name]
            if source is None and not addition:
                raise ValueError(f"Selected source missing for {master}")
            content = _clean(source["raw"]) if source else ""
            source_locator = source["source_locator"] if source else ""
            title = _clean(source["metadata_title"] if source else addition.title)
            proof = _best_match(content, candidates, verification.get(key, ())) if source else None
            if law == "BLLD2019" and number in LABOR_BODY:
                content = LABOR_BODY[number]
                baseline = labor_original[number]
                consolidated = labor_changes["consolidated"][number]
                source_name = "VBPL_AND_OFFICIAL_GAZETTE"
                source_locator = f"BLLD2019:{number}#" + baseline["heading_id"]
                proof = Verification(
                    MATCH, LABOR_GAZETTE, LABOR_AMENDMENTS, consolidated, baseline["sha256"],
                )
                if not proof.matches(content):
                    raise ValueError(f"Official Labor Code article changed: {number}")
            editions = _editions(key, {"content": content, "title": title}, doc, proof, boundaries)
            if addition:
                editions = _reconcile_extension(editions, addition.editions)
                for _ in _checked_editions(master, editions):
                    pass
            current = next((e for e in editions if e.start <= CHECKED_THROUGH
                            and (not e.through_exclusive or CHECKED_THROUGH < e.through_exclusive)), None)
            if addition:
                # Keep the compatibility index on the snapshot's known wording.
                # Future editions are available only through date-bound lookup.
                chosen = current or next((e for e in reversed(editions) if e.start <= CHECKED_THROUGH), None)
                title = _clean(addition.title or title)
                if chosen is not None:
                    content, proof = chosen.content, chosen.proof
                    source_locator = _json(chosen.proof.location)
                    source_name = "ADDITIONAL_OFFICIAL_PUBLICATION"
            if key == ("BLHS2015", "9") and not current:
                raise ValueError("Officially verified BLHS Article 9 repair required")
            row["title"] = title
            row["full_text"] = content
            row["verification_status"] = "verified_official" if current else "curated_unverified"
            row["verification_source"] = current.proof.url if current else ""
            relationship = comparison.get(key) or {
                "key_status": "OFFICIAL_EXPANSION", "comparison": "OUTSIDE_SEED", "inherited_dates": "NOT_COMPARABLE",
            }
            boundary = boundaries.get(key)
            held = current is None
            reasons = []
            future_only = bool(editions and editions[0].start > CHECKED_THROUGH)
            if held:
                if future_only:
                    reasons.append("official_future_edition_only")
                elif key in additions and editions:
                    reasons.append("official_historical_edition_only")
                else:
                    reasons.append("publication_interval_unverified" if proof else "official_text_unverified")
            if relationship["inherited_dates"] == "DIFFERENT_INHERITED_FIELDS" and not current:
                reasons.append("inherited_date_disagreement")
            if boundary and not current:
                reasons.append(boundary["boundary"])
            if key == ("BLHS2015", "9"):
                reasons.append("p18_restores_second_clause")
            if law == "BLLD2019" and number in LABOR_BODY:
                reasons.append("official_consolidation_restores_full_article_and_labels")
            if key == ("BLHS2015", "91") or key == ("BLHS2015", "101"):
                reasons.append("juvenile_chapter_repealed_2026-01-01")
            observed_comparisons = [{"source": label, "check": item.method, "url": item.url}
                                    for label, item in verification.get(key, ())]
            candidate_url = proof.url if proof else next(
                (item["url"] for item in observed_comparisons if _official_url(item["url"])), ""
            )
            stage = (
                master, relationship["key_status"], relationship["comparison"], relationship["inherited_dates"],
                source_p18["valid_from_inherited"] if source_p18 else None,
                source_p18["valid_until_exclusive_candidate"] if source_p18 else None,
                source_seed["valid_from_inherited"] if source_seed else None,
                source_seed["valid_until_exclusive_candidate"] if source_seed else None,
                relationship.get("p18_source_units") or 0, source_name, source_locator,
                current.proof.url if current else candidate_url,
                current.proof.method if current else proof.method if proof else "UNCONFIRMED",
                ("DATED_TEXT_MATCH" if current else "FUTURE_EDITION_ONLY" if future_only
                 else "HISTORICAL_EDITION_ONLY" if editions else "RESEARCH_ONLY"),
                _hash(content), _json(reasons),
            )
            stages[key] = (master, stage, editions)
            articles.append({"law_code": law, "article_number": number, "title": title})
            audit.append({
                "source_id": master, "law_code": law, "article": number, "added": source_p18 is None,
                "disposition": stage[13], "research_source": source_name, "reasons": reasons,
                "official_comparisons": observed_comparisons, "dates": {
                    "p18_start": stage[4], "p18_end_exclusive": stage[5],
                    "seed_start": stage[6], "seed_end_exclusive": stage[7],
                }, "comparison": relationship["comparison"], "sha256": stage[14],
                "date_disagreement": relationship["inherited_dates"] == "DIFFERENT_INHERITED_FIELDS",
                "editions": [
                    {"from": e.start.isoformat(), "until_exclusive": e.through_exclusive.isoformat()
                     if e.through_exclusive else None, "source": e.proof.url,
                     "sha256": e.proof.text_sha256, "instrument": e.instrument} for e in editions
                ],
            })
    transitions = [
        (trigger, f"{law}_D{article}", day, trigger, _json(facts), instrument, url)
        for law, article, day, trigger, facts, instrument, url in TRANSITION_CANDIDATES
    ]
    totals = Counter(row["disposition"] for row in audit)
    report = {
        "schema": 1, "candidate_articles": len(seed.articles) + len(opt_in_articles),
        "candidate_documents": len(seed.documents),
        "p18_articles": len(p18.articles), "p18_subunits": len(p18.units),
        "added_articles": len(seed.articles) - len(p18.articles) + len(opt_in_articles),
        "article_status": dict(totals),
        "added_by_status": dict(Counter(row["disposition"] for row in audit
                                        if row["added"] and (
                                            row["comparison"] != "OUTSIDE_SEED"
                                            or (row["law_code"], row["article"]) in opt_in_articles))),
        "articles": audit, "checked_through": CHECKED_THROUGH.isoformat(),
        "p18_subunit_reconciliation": unit_audit["counts"],
        "p18_clause_and_point_notes": "Comparison counts refer to source rows. The versions table uses full article text.",
        "transition_rules": "Dates select a publication interval. Applicability to concrete facts can require transitional rules.",
        "official_text_review": (
            "Normalized comparison of official texts, with a visual check of the signed Law 87 scan. "
            "No human review implied."
        ),
        "input_sha256": {"P18": P18_SHA, "F-STATUTES": SEED_SHA, **EVIDENCE_PINS},
    }
    if criminal_sources is not None:
        from research.v3.unified.law_criminal import PINS

        for filename in sorted((*PINS.values(), "vbpl-96122.html", "86-2025.html")):
            report["input_sha256"][f"law_criminal/{filename}"] = sha256(
                (criminal_sources / filename).read_bytes()
            ).hexdigest()
    if social_evidence is not None:
        report["input_sha256"]["law_social/verified.json"] = sha256(social_evidence.read_bytes()).hexdigest()
    report["input_sha256"].update(additional_pins)
    if extensions:
        report["official_expansion"] = {
            "new_articles": len(outside_seed),
            "seed_articles_with_additional_evidence": len(extensions) - len(outside_seed),
            "additional_edition_rows": sum(len(row.editions) for row in extensions.values()),
        }
    course_material = b'{"units":[]}'
    if include_course:
        course_material = _pinned_bytes(workspace / COURSE, COURSE_SHA256)
        units = json.loads(course_material.decode("utf-8"))["units"]
        if len(units) != COURSE_SIZE or len({record["unit_code"] for record in units}) != COURSE_SIZE:
            raise ValueError("Curriculum inventory mismatch")
        report["course_chunks"] = COURSE_SIZE
        report["input_sha256"][COURSE] = COURSE_SHA256
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".legal-build-", dir=output.parent) as temp:
        staging = Path(temp) / "validated"
        staging.mkdir()
        amended = Path(temp) / "normalized_candidates.json"
        amended.write_text(_json(fixture), encoding="utf-8")
        curriculum_path = Path(temp) / "curriculum.json"
        curriculum_path.write_bytes(course_material)
        db_path = staging / PRODUCTION_DB
        build_vietlaw_db(
            db_path, source_db_path=p18_path, canonical_statutes_path=amended,
            canonical_curriculum_path=curriculum_path, schema_path=workspace / "VietLawAssist_Cloud_V2/contracts/corpus_schema.sql",
        )
        with closing(sqlite3.connect(db_path)) as db:
            db.execute("UPDATE corpus_metadata SET value=? WHERE key='built_at_utc'", ("reproducible-build",))
            db.commit()
            report["edition_unit_counts"] = _populate(db, articles, stages, transitions, {
                "legal_schema_version": "1",
                "legal_checked_through": CHECKED_THROUGH.isoformat(),
                "legal_p18_sha256": P18_SHA,
                "legal_seed_sha256": SEED_SHA,
            })
        report["sqlite_sha256"] = sha256(db_path.read_bytes()).hexdigest()
        (staging / AUDIT_NAME).write_text(
            json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
        if output.exists():
            raise FileExistsError(output)
        staging.rename(output)
    return report


class LegalCorpus:
    """Read-only publication-interval lookup for use by a retriever or scorer."""

    def __init__(self, path: Path, *, expected_sha256: str | None = None):
        path = Path(path).absolute()
        if expected_sha256 is not None:
            _pinned_bytes(path, expected_sha256.lower())
        if any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError("Dated legal corpus must be an immutable snapshot without sidecar files")
        self._uri = path.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(self._uri, uri=True)) as db:
            row = db.execute("SELECT value FROM corpus_metadata WHERE key='legal_checked_through'").fetchone()
        if not row:
            raise ValueError("Missing legal corpus reference date")
        self.checked_through = date.fromisoformat(row[0])

    def _day(self, as_of: date) -> str:
        if type(as_of) is not date:
            raise ValueError("as_of must be a date")
        return as_of.isoformat()

    def _rows(self, sql: str, params: tuple) -> list[dict]:
        with closing(sqlite3.connect(self._uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, params)]

    def lookup(self, article_id: str, as_of: date, *, clause: str | None = None,
               point: str | None = None, allow_repealed: bool = False) -> dict | None:
        start = self._day(as_of)
        if (until := edition_end(article_id, None)) and as_of >= until:
            return None
        rows = self._rows("""
          SELECT e.*, u.unit_id, u.content AS unit_content, u.raw_sha256 AS unit_sha256
          FROM legal_editions e JOIN legal_units u ON u.edition_id=e.edition_id
          WHERE e.master_id=? AND e.valid_from<=?
            AND (e.valid_until_exclusive IS NULL OR ?<e.valid_until_exclusive)
            AND u.clause IS ? AND u.point IS ? AND u.kind=?
        """, (article_id, start, start, clause, point, "point" if point else "clause" if clause else "article"))
        if len(rows) != 1:
            return None
        if not allow_repealed and (clause or point):
            terms = normalize_for_search(rows[0]["unit_content"]).split()
            if terms[1:] in (["duoc", "bai", "bo"], ["bai", "bo"]):
                return None
        return rows[0]

    def resolve(self, doc: RetrievedDoc, as_of: date) -> RetrievedDoc | None:
        if doc.doc_type != "article":
            return doc
        try:
            edition = self.lookup(doc.doc_id, as_of)
        except ValueError:
            return None
        if edition is None:
            return None
        return doc.model_copy(update={
            "content": edition["content"], "effective_date": edition["valid_from"],
            "source_doc": edition["instrument"], "verification_source": edition["source_url"],
            "verification_status": "verified_official", "is_active": True,
            "deprecation_warning": None, "comparison_content": None,
            "applicability_note": edition["applicability_note"] or None,
        })

    def get_article(self, article_id: str, as_of: date) -> RetrievedDoc | None:
        """Load one vetted edition for exact or program-required evidence."""
        from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

        try:
            day = self._day(as_of)
            if (until := edition_end(article_id, None)) and as_of >= until:
                return None
        except ValueError:
            return None
        with closing(sqlite3.connect(self._uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""
              SELECT a.id, a.law_code, a.law_name, a.article_number, a.title, a.chapter,
                     e.content, e.valid_from AS effective_date,
                     e.instrument AS source_doc, e.source_url AS verification_source,
                     1 AS is_active, 'verified_official' AS verification_status, e.applicability_note
              FROM legal_editions e JOIN articles a ON a.id=e.master_id
              WHERE e.master_id=? AND e.valid_from<=?
                AND (e.valid_until_exclusive IS NULL OR ?<e.valid_until_exclusive)
            """, (article_id, day, day)).fetchall()
        return CorpusStore._row_to_article(rows[0]) if len(rows) == 1 else None

    def search(self, query: str, as_of: date, *, limit: int = 5) -> list[dict]:
        day = self._day(as_of)
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        tokens = normalize_for_search(query).split()[:32]
        if not tokens:
            return []
        fts = escape_fts5_query(" ".join(tokens))
        if not fts:
            return []
        return self._rows("""
          SELECT e.master_id, e.edition_id, e.content, e.valid_from, e.valid_until_exclusive,
                 e.source_url, e.instrument
          FROM legal_editions_fts JOIN legal_editions e ON e.edition_id=legal_editions_fts.edition_id
          WHERE legal_editions_fts MATCH ? AND e.valid_from<=?
            AND (e.valid_until_exclusive IS NULL OR ?<e.valid_until_exclusive)
            AND (? < ? OR e.master_id NOT GLOB 'VBQPPL2025_D*')
          ORDER BY bm25(legal_editions_fts,0.0,2.0,1.0), e.edition_id LIMIT ?
        """, (fts, day, day, day, VBQPPL_END.isoformat(), limit))

    def list_articles(
        self, as_of: date, *, law_code: str | None = None, q: str | None = None,
        limit: int = 40, offset: int = 0,
    ) -> tuple[int, list[dict]]:
        """Filter and paginate the verified editions in force on one day."""
        day = self._day(as_of)
        params = [day, day, day, VBQPPL_END.isoformat()]
        where = []
        if law_code and (lc := law_code.strip().upper()):
            where.append("a.law_code = ?")
            params.append(lc)
        if q and (term := q.strip()):
            pattern = f"%{term}%"
            if term.isascii() and term.isdecimal() and len(term) <= 4:
                where.append("(a.article_number = ? OR a.title LIKE ? OR e.content LIKE ?)")
                params.extend((int(term), pattern, pattern))
            else:
                where.append("(a.title LIKE ? OR e.content LIKE ? OR a.id LIKE ? OR a.law_name LIKE ?)")
                params.extend((pattern, pattern, pattern, pattern))
        predicates = "WHERE " + " AND ".join(where) if where else ""
        # Omit ambiguous intervals consistently with the exact edition lookup.
        active_editions = """
            WITH active_edition AS (
                SELECT edition_id FROM legal_editions
                WHERE valid_from <= ? AND (valid_until_exclusive IS NULL OR ? < valid_until_exclusive)
                  AND (? < ? OR master_id NOT GLOB 'VBQPPL2025_D*')
                GROUP BY master_id HAVING COUNT(*) = 1
            )
        """
        tables = """FROM active_edition
                    JOIN legal_editions e USING (edition_id)
                    JOIN articles a ON a.id = e.master_id"""
        with closing(sqlite3.connect(self._uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            total = db.execute(f"{active_editions} SELECT COUNT(*) {tables} {predicates}", params).fetchone()[0]
            rows = db.execute(f"""
                {active_editions}
                SELECT a.id, a.law_code, a.law_name, a.article_number, a.title, a.chapter,
                       e.content, e.valid_from AS effective_date,
                       e.instrument AS source_doc, e.source_url AS verification_source,
                       1 AS is_active, 'verified_official' AS verification_status, e.applicability_note,
                       e.edition_id
                {tables} {predicates}
                ORDER BY a.law_code, a.article_number, a.id
                LIMIT ? OFFSET ?
            """, (*params, limit, offset)).fetchall()
        return total, [dict(row) for row in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--knowledge", type=Path, required=True)
    parser.add_argument("--p18", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--include-course", action="store_true", help="Include the 71 legacy course chunks")
    parser.add_argument("--criminal-sources", type=Path)
    parser.add_argument("--social-evidence", type=Path)
    args = parser.parse_args(argv)
    result = build(
        args.workspace, args.knowledge, args.p18, args.output, include_course=args.include_course,
        criminal_sources=args.criminal_sources, social_evidence=args.social_evidence,
    )
    print(json.dumps({k: v for k, v in result.items() if k != "articles"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
