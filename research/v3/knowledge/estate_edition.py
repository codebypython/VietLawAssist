"""Add the verified Article 66 edition to a byte-pinned 037 legal snapshot."""

from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

from VietLawAssist_Cloud_V2.data.build_databases import (
    _split_article_rows, compute_corpus_sha256,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from research.v3.knowledge.legal import normal, parse_structure, verify_span
from research.v3.knowledge.official import decode_html
from research.v3.knowledge.special_laws import DOCUMENTS, capture
from research.v3.unified.law_family import (
    FAMILY_PDF, FAMILY_PUBLICATIONS, OCR_SHA256, _paragraph_body, _scan_locator,
)
from research.v3.unified.legal_corpus import LegalCorpus


BASE_SHA256 = "906d7f38e982b671e23fac3763ac27819b232e9dd0026b2164c904581e3adbc4"
CHECKED_THROUGH = "2026-12-14"
INSTRUMENT = "52/2014/QH13"
DATE_START = "2015-01-01"
FAMILY = "HNGD2014"
ARTICLE = 66
ARTICLE_ID = "HNGD2014_D66"
EDITION_ID = f"{ARTICLE_ID}@{DATE_START}"
HEADING_ID = "faf58f24-df57-11f0-88e1-c102b0546ec7"
TEXT_SHA256 = "1dbc00bbc6e3ebeca00e477da89fab506f3bf5838809ebb2f41990d8ea7e3691"
ARTICLE_URL = f"{DOCUMENTS[FAMILY].url}#{HEADING_ID}"
METHOD = "VBPL_MOJ_AND_SIGNED_SCAN"
EVIDENCE_REF = "research/v3/knowledge/estate_edition.md"
TRANSITION_NOTE = (
    "Đối chiếu Điều 131 nếu quan hệ hôn nhân và gia đình được xác lập trước ngày "
    "01/01/2015. Khoản 2 Điều 66 chỉ dùng mặc định chia đôi khi vợ chồng không có "
    "thỏa thuận về chế độ tài sản. Kiểm phạm vi tài sản chung trước khi chia."
)
SIDE_CARS = ("-wal", "-shm", "-journal")


def _encoded(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _expect_read(path: Path, expected: str, description: str) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular {description}: {path.name}")
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected {description} SHA-256: {path.name}")
    return data


def _verify_sources(source: Path) -> tuple[str, str, dict]:
    inputs = {
        key: _expect_read(source / doc.filename, doc.sha256, "official artifact")
        for key, doc in FAMILY_PUBLICATIONS.items()
    }
    if not inputs["family_signed"].startswith(b"%PDF-"):
        raise ValueError("Broken signed PDF")
    pages = json.loads(_expect_read(source / "family-scan-ocr.json", OCR_SHA256, "OCR"))
    if not isinstance(pages, list) or len(pages) != 43 or not all(isinstance(p, str) for p in pages):
        raise ValueError("Unexpected signed scan OCR page inventory")
    ministry = json.loads(inputs["family_moj"])["data"]
    if (ministry["id"] != "36870" or ministry["docNum"] != INSTRUMENT
            or ministry["agencyName"] != "Quốc hội"
            or ministry["issueDate"] != "2014-06-19T00:00:00"
            or ministry["effFrom"] != f"{DATE_START}T00:00:00"
            or ministry["effStatus"]["code"] != "CHL" or ministry.get("effTo")
            or ministry["documentRelatedList"] != [] or not ministry["hasOriginalPdf"]):
        raise ValueError("Unresolved publication status, end date or related instrument")
    government = decode_html(inputs["family_timeline"])
    if FAMILY_PDF not in government or not re.search(
        r"Ngày có hiệu lực</td>\s*<td>\s*01-01-2015", government
    ):
        raise ValueError("Government record has changed")
    document = DOCUMENTS[FAMILY]
    fragment, articles = capture(decode_html(inputs["family_vbpl"]), document.title, document.articles)
    ministry_html = ministry["documentContent"]["content"]
    locator = {}
    for article, page in ((ARTICLE, 22), (131, 43), (132, 43)):
        text = _paragraph_body(fragment, article)
        if text != _paragraph_body(ministry_html, article) or normal(text) != normal(articles[article].text):
            raise ValueError(f"Conflicting official text for Article {article}")
        scan = _scan_locator(pages, article, text)
        if (scan["first_page"], scan["next_heading_page"]) != (page, page):
            raise ValueError(f"Unexpected signed scan location for Article {article}")
        locator[str(article)] = scan
    article = articles[ARTICLE]
    body = _paragraph_body(fragment, ARTICLE)
    effective = _paragraph_body(fragment, 132)
    if article.heading.id != HEADING_ID or _digest(normal(body)) != TEXT_SHA256:
        raise ValueError("Article 66 differs from the reviewed article-level text")
    if "từ ngày 01 tháng 01 năm 2015" not in effective:
        raise ValueError("Article 132 does not confirm the effective date")
    return article.heading.text, body, {
        "article": ARTICLE,
        "heading_id": HEADING_ID,
        "paragraph_ordinals": [317, 318, 319, 320],
        "signed_pdf_article_pages": locator,
        "transitional_article": 131,
        "effective_date_article": 132,
        "ministry_status": ministry["effStatus"]["code"],
        "ministry_declared_related_instruments": len(ministry["documentRelatedList"]),
        "ocr_sha256": OCR_SHA256,
        "sources": {
            key: {"url": doc.url, "sha256": doc.sha256}
            for key, doc in FAMILY_PUBLICATIONS.items()
        },
    }


def _append(db: sqlite3.Connection, title: str, body: str, location: dict) -> dict[str, int]:
    data = db.execute("SELECT law_name,chapter FROM articles WHERE id='HNGD2014_D65'").fetchone()
    if data is None:
        raise ValueError("Pinned base lacks family law catalogue")
    law_name, chapter = data
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("""
        INSERT INTO articles (
            id, law_code, law_name, article_number, title, content, content_norm,
            chapter, is_active, effective_date, source_doc, verification_status, verification_source
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (ARTICLE_ID, FAMILY, law_name, ARTICLE, title, body, normalize_for_search(body),
          chapter, 1, DATE_START, INSTRUMENT, "verified_official", ARTICLE_URL))
    db.executemany("""
        INSERT INTO article_clauses (clause_id, article_id, law_code, article_number,
            clause_number, content, content_norm)
        VALUES (:clause_id,:article_id,:law_code,:article_number,:clause_number,:content,:content_norm)
    """, _split_article_rows({
        "id": ARTICLE_ID, "law_code": FAMILY, "article_number": ARTICLE,
        "title": title, "content": body,
    }))
    coordinate = _encoded(location)
    db.execute("""
        INSERT INTO legal_article_audit (
            master_id, key_status, relationship, inherited_dates, p18_units, source_selection,
            source_locator, candidate_url, official_text_check, disposition, content_sha256, notes
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, (ARTICLE_ID, "OFFICIAL_EXPANSION", "OUTSIDE_SEED", "NOT_COMPARABLE", 0,
          "ADDITIONAL_OFFICIAL_PUBLICATION", coordinate, ARTICLE_URL, METHOD,
          "DATED_TEXT_MATCH", _digest(body), _encoded([TRANSITION_NOTE])))
    db.execute("""
        INSERT INTO legal_editions (
            edition_id, master_id, instrument, valid_from, valid_until_exclusive, source_url,
            content, normalization_sha256, evidence_ref, source_locator, applicability_note
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, (EDITION_ID, ARTICLE_ID, INSTRUMENT, DATE_START, None, ARTICLE_URL,
          body, TEXT_SHA256, EVIDENCE_REF, coordinate, TRANSITION_NOTE))
    db.execute("INSERT INTO legal_editions_fts VALUES (?,?,?)", (
        EDITION_ID, normalize_for_search(f"{FAMILY} {title}"), normalize_for_search(body),
    ))
    spans = list(parse_structure(body))
    if [span.clause for span in spans if span.kind == "clause"] != ["1", "2", "3", "4"]:
        raise ValueError("Article 66 clause boundaries changed")
    units = []
    for span in spans:
        if not verify_span(body, span):
            raise ValueError("Article 66 unit offsets do not match text")
        suffix = ".".join(filter(None, (span.kind, span.clause, span.point)))
        units.append((f"{EDITION_ID}:{suffix}", EDITION_ID, span.kind, span.clause,
                      span.point, body[span.start:span.end], span.start, span.end, span.raw_sha256))
    db.executemany("INSERT INTO legal_units VALUES (?,?,?,?,?,?,?,?,?)", units)
    db.row_factory = sqlite3.Row
    articles = db.execute("SELECT * FROM articles").fetchall()
    clauses = db.execute("SELECT * FROM article_clauses").fetchall()
    chunks = db.execute("SELECT * FROM textbook_chunks").fetchall()
    db.row_factory = None
    counts = {
        "article_count": len(articles),
        "active_article_count": sum(a["is_active"] == 1 for a in articles),
        "clause_count": len(clauses),
        "dated_editions": db.execute("SELECT count(*) FROM legal_editions").fetchone()[0],
        "dated_units": db.execute("SELECT count(*) FROM legal_units").fetchone()[0],
    }
    changes = {key: counts[key] for key in ("article_count", "active_article_count", "clause_count")}
    changes["corpus_sha256"] = compute_corpus_sha256(articles, chunks, clauses)
    db.executemany("UPDATE corpus_metadata SET value=? WHERE key=?", [(value, key) for key, value in changes.items()])
    if db.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("Foreign-key violation in augmented corpus")
    db.commit()
    for table in ("articles_fts", "legal_editions_fts"):
        db.execute(f"INSERT INTO {table}({table}) VALUES ('integrity-check')")
    db.commit()
    db.execute("VACUUM")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Augmented SQLite snapshot failed integrity check")
    return counts


def build(base: Path, sources: Path, output: Path) -> dict:
    """Copy immutable 037 bytes and publish a verified candidate directory."""
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    if any(base.with_name(base.name + suffix).exists() for suffix in SIDE_CARS):
        raise ValueError("Base is not an immutable SQLite snapshot")
    original = _expect_read(base, BASE_SHA256, "base")
    title, body, location = _verify_sources(sources)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".estate-edition-", dir=output.parent) as path:
        staged = Path(path) / "candidate"
        staged.mkdir()
        db_path = staged / "vietlaw_legal.db"
        db_path.write_bytes(original)
        with closing(sqlite3.connect(db_path)) as db:
            vintage = db.execute(
                "SELECT value FROM corpus_metadata WHERE key='legal_checked_through'"
            ).fetchone()
            if vintage != (CHECKED_THROUGH,):
                raise ValueError("Base and supplement law checking dates differ")
            counts = _append(db, title, body, location)
        candidate = sha256(db_path.read_bytes()).hexdigest()
        corpus = LegalCorpus(db_path, expected_sha256=candidate)
        lookup = corpus.lookup(ARTICLE_ID, corpus.checked_through, clause="2")
        if not lookup or lookup["source_url"] != ARTICLE_URL:
            raise ValueError("Clause 2 did not round-trip through dated lookup")
        receipt = {
            "schema": 1,
            "base_sha256": BASE_SHA256,
            "candidate_sha256": candidate,
            "sqlite_sha256": candidate,
            "checked_through": CHECKED_THROUGH,
            "article_id": ARTICLE_ID,
            "added_editions": 1,
            "valid_from": DATE_START,
            "valid_until_exclusive": None,
            "location": location,
            "source_url": ARTICLE_URL,
            "normalized_sha256": TEXT_SHA256,
            "sqlite_version": sqlite3.sqlite_version,
            "counts": counts,
        }
        (staged / "audit.json").write_text(
            json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        staged.rename(output)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--sources", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(args.base, args.sources, args.output)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
