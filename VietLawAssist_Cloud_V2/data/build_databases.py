"""Data Pipeline for VietLawAssist Cloud V2.

Builds:
  1. vietlaw_v2.db (Read-only legal corpus + article_clauses + FTS5 + deterministic corpus_sha256)
  2. sessions.db   (Read-write WAL sessions, turns, and feedback_flywheel)
  3. Optional BGE-M3 exact dense index (--build-dense)
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from VietLawAssist_Cloud_V2.data.text_norm import (
    CLAUSE_LINE_RE,
    fix_vietnamese_diphthong_tones,
    normalize_for_search,
    normalize_nfc,
)

V2_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = V2_ROOT.parent
DEFAULT_SCHEMA_PATH = V2_ROOT / "contracts" / "corpus_schema.sql"
DEFAULT_CANONICAL_DIR = Path(__file__).resolve().parent / "canonical_2026"
DEFAULT_CANONICAL_STATUTES_PATH = DEFAULT_CANONICAL_DIR / "canonical_statutes_2026.json"
DEFAULT_CANONICAL_CURRICULUM_PATH = DEFAULT_CANONICAL_DIR / "canonical_curriculum_2026.json"
DEFAULT_SOURCE_DB = REPO_ROOT / "engine" / "data" / "db" / "law_corpus.db"
DEFAULT_SUPPLEMENTAL_PATH = Path(__file__).resolve().parent / "supplemental_articles.json"
DEFAULT_OUT_DIR = V2_ROOT / "runtime_data"

_CHAPTER_NUM_RE = re.compile(r"Chương\s+(\d+)", flags=re.IGNORECASE)
_POINT_LINE_RE = re.compile(r"(?:^|\n)\s*([a-zđ])\)\s+", flags=re.IGNORECASE)

_CANONICAL_BLDS_D661_TITLE = "Điều 661. Hạn chế phân chia di sản"
_CANONICAL_BLDS_D661_CHAPTER = "Chương XXIV: Thanh toán và phân chia di sản"
_CANONICAL_BLDS_D661_CONTENT = (
    "Trường hợp theo ý chí của người lập di chúc hoặc theo thỏa thuận của tất cả những người thừa kế, "
    "di sản chỉ được phân chia sau một thời hạn nhất định thì chỉ khi đã hết thời hạn đó di sản mới được đem chia.\n"
    "Trường hợp yêu cầu chia di sản thừa kế mà việc chia di sản ảnh hưởng nghiêm trọng đến đời sống của bên vợ "
    "hoặc chồng còn sống và gia đình thì bên còn sống có quyền yêu cầu Tòa án xác định phần di sản mà những người "
    "thừa kế được hưởng nhưng chưa cho chia di sản trong một thời hạn nhất định. Thời hạn này không quá 03 năm, "
    "kể từ thời điểm mở thừa kế. Hết thời hạn 03 năm mà bên còn sống chứng minh được việc chia di sản vẫn ảnh hưởng "
    "nghiêm trọng đến đời sống của gia đình họ thì có quyền yêu cầu Tòa án gia hạn một lần nhưng không quá 03 năm."
)


@dataclass(frozen=True)
class CanonicalLawSpec:
    law_code: str
    law_name: str
    effective_date: str
    is_active: int
    source_doc: str


CANONICAL_LAWS: Dict[str, CanonicalLawSpec] = {
    "HP2013": CanonicalLawSpec(
        law_code="HP2013",
        law_name="Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        effective_date="2014-01-01",
        is_active=1,
        source_doc="Hiến pháp năm 2013",
    ),
    "BLDS2015": CanonicalLawSpec(
        law_code="BLDS2015",
        law_name="Bộ luật Dân sự năm 2015",
        effective_date="2017-01-01",
        is_active=1,
        source_doc="Bộ luật Dân sự số 91/2015/QH13",
    ),
    "BLHS2015": CanonicalLawSpec(
        law_code="BLHS2015",
        law_name="Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017 và Luật số 86/2025/QH15)",
        effective_date="2018-01-01",
        is_active=1,
        source_doc="Bộ luật Hình sự số 100/2015/QH13 (sửa đổi, bổ sung 2017, 2025)",
    ),
    "BLTTHS2015": CanonicalLawSpec(
        law_code="BLTTHS2015",
        law_name="Bộ luật Tố tụng hình sự năm 2015",
        effective_date="2018-01-01",
        is_active=1,
        source_doc="Bộ luật Tố tụng hình sự số 101/2015/QH13",
    ),
    "BLTTDS2015": CanonicalLawSpec(
        law_code="BLTTDS2015",
        law_name="Bộ luật Tố tụng dân sự năm 2015",
        effective_date="2016-07-01",
        is_active=1,
        source_doc="Bộ luật Tố tụng dân sự số 92/2015/QH13",
    ),
    "BLLD2019": CanonicalLawSpec(
        law_code="BLLD2019",
        law_name="Bộ luật Lao động năm 2019",
        effective_date="2021-01-01",
        is_active=1,
        source_doc="Bộ luật Lao động số 45/2019/QH14",
    ),
    "HNGD2014": CanonicalLawSpec(
        law_code="HNGD2014",
        law_name="Luật Hôn nhân và Gia đình năm 2014",
        effective_date="2015-01-01",
        is_active=1,
        source_doc="Luật Hôn nhân và Gia đình số 52/2014/QH13",
    ),
    "XLVPHC2012": CanonicalLawSpec(
        law_code="XLVPHC2012",
        law_name="Luật Xử lý vi phạm hành chính năm 2012 (sửa đổi, bổ sung năm 2020)",
        effective_date="2013-07-01",
        is_active=1,
        source_doc="Luật Xử lý vi phạm hành chính số 15/2012/QH13 (sửa đổi 2020)",
    ),
    "PCTN2018": CanonicalLawSpec(
        law_code="PCTN2018",
        law_name="Luật Phòng, chống tham nhũng năm 2018",
        effective_date="2019-07-01",
        is_active=1,
        source_doc="Luật Phòng, chống tham nhũng số 36/2018/QH14",
    ),
    "VBQPPL2015": CanonicalLawSpec(
        law_code="VBQPPL2015",
        law_name="Luật Ban hành văn bản quy phạm pháp luật năm 2015 (đã hết hiệu lực bởi Luật số 64/2025/QH15)",
        effective_date="2016-07-01",
        is_active=0,
        source_doc="Luật Ban hành VBQPPL số 80/2015/QH13 (hết hiệu lực)",
    ),
    "ND1442021": CanonicalLawSpec(
        law_code="ND1442021",
        law_name="Nghị định 144/2021/NĐ-CP (đã hết hiệu lực bởi Nghị định 282/2025/NĐ-CP)",
        effective_date="2022-01-01",
        is_active=0,
        source_doc="Nghị định 144/2021/NĐ-CP (hết hiệu lực)",
    ),
    "LDD2013": CanonicalLawSpec(
        law_code="LDD2013",
        law_name="Luật Đất đai năm 2013 (đã hết hiệu lực bởi Luật Đất đai 2024)",
        effective_date="2014-07-01",
        is_active=0,
        source_doc="Luật Đất đai số 45/2013/QH13 (hết hiệu lực)",
    ),
    "ND2822025": CanonicalLawSpec(
        law_code="ND2822025",
        law_name="Nghị định 282/2025/NĐ-CP quy định xử phạt vi phạm hành chính trong lĩnh vực an ninh, trật tự, an toàn xã hội; phòng, chống tệ nạn xã hội; phòng, chống bạo lực gia đình",
        effective_date="2025-12-15",
        is_active=1,
        source_doc="Nghị định 282/2025/NĐ-CP",
    ),
    "VBQPPL2025": CanonicalLawSpec(
        law_code="VBQPPL2025",
        law_name="Luật Ban hành văn bản quy phạm pháp luật năm 2025 (sửa đổi, bổ sung bởi Luật số 87/2025/QH15)",
        effective_date="2025-04-01",
        is_active=1,
        source_doc="Luật Ban hành VBQPPL số 64/2025/QH15",
    ),
    "LDD2024": CanonicalLawSpec(
        law_code="LDD2024",
        law_name="Luật Đất đai năm 2024",
        effective_date="2024-08-01",
        is_active=1,
        source_doc="Luật Đất đai số 31/2024/QH15",
    ),
    "TTATGTDB2024": CanonicalLawSpec(
        law_code="TTATGTDB2024",
        law_name="Luật Trật tự, an toàn giao thông đường bộ năm 2024",
        effective_date="2025-01-01",
        is_active=1,
        source_doc="Luật Trật tự, an toàn giao thông đường bộ số 36/2024/QH15",
    ),
    "ND1682024": CanonicalLawSpec(
        law_code="ND1682024",
        law_name="Nghị định 168/2024/NĐ-CP quy định xử phạt vi phạm hành chính về trật tự, an toàn giao thông trong lĩnh vực giao thông đường bộ",
        effective_date="2025-01-01",
        is_active=1,
        source_doc="Nghị định 168/2024/NĐ-CP",
    ),
    "TCTAND2024": CanonicalLawSpec(
        law_code="TCTAND2024",
        law_name="Luật Tổ chức Tòa án nhân dân năm 2024 (sửa đổi, bổ sung năm 2025 theo Luật số 81/2025/QH15)",
        effective_date="2025-01-01",
        is_active=1,
        source_doc="Luật Tổ chức TAND số 34/2024/QH15 (sửa đổi bởi Luật số 81/2025/QH15)",
    ),
}


def _clean_text(text: Optional[str]) -> str:
    return normalize_nfc(fix_vietnamese_diphthong_tones(text or ""))


def load_schema_sections(schema_path: Path = DEFAULT_SCHEMA_PATH) -> Tuple[str, str]:
    """Split frozen corpus_schema.sql into Section 1 (vietlaw_v2) and Section 2 (sessions)."""
    raw = schema_path.read_text(encoding="utf-8")
    marker = "-- SECTION 2:"
    idx = raw.find(marker)
    if idx == -1:
        raise ValueError(f"Missing '{marker}' marker in {schema_path}")
    return raw[:idx].strip(), raw[idx:].strip()


def _parse_chapter_number(chapter_text: str) -> int:
    match = _CHAPTER_NUM_RE.search(chapter_text or "")
    return int(match.group(1)) if match else 0


def _collect_articles_from_canonical(statutes_path: Path) -> List[Dict[str, Any]]:
    payload = json.loads(statutes_path.read_text(encoding="utf-8"))
    docs = payload.get("documents", [])
    by_key: Dict[Tuple[str, int], Dict[str, Any]] = {}

    for doc in docs:
        law_code = _clean_text(doc["code"]).upper()
        law_name = _clean_text(doc["title"])
        effective_date = _clean_text(doc.get("effective_from") or "")
        is_active = 1 if str(doc.get("status", "")).strip().upper() == "ACTIVE" else 0
        source_doc = _clean_text(doc.get("official_number") or law_name)

        for art in doc.get("articles", []):
            art_num = int(art["article_number"])
            title = _clean_text(art["title"])
            content = _clean_text(art["full_text"])
            chapter = _clean_text(art.get("chapter_title") or "")

            if law_code == "BLDS2015" and art_num == 661 and "Phân chia di sản theo di chúc" in title:
                title = _CANONICAL_BLDS_D661_TITLE
                chapter = _CANONICAL_BLDS_D661_CHAPTER
                content = _CANONICAL_BLDS_D661_CONTENT

            key = (law_code, art_num)
            if key not in by_key or len(content) > len(by_key[key]["content"]):
                by_key[key] = {
                    "id": f"{law_code}_D{art_num}",
                    "law_code": law_code,
                    "law_name": law_name,
                    "article_number": art_num,
                    "title": title,
                    "content": content,
                    "content_norm": normalize_for_search(f"{law_code} {law_name} {title} {content}"),
                    "chapter": chapter,
                    "is_active": is_active,
                    "effective_date": effective_date,
                    "source_doc": source_doc,
                    "verification_status": _clean_text(art.get("verification_status") or "curated_unverified"),
                    "verification_source": _clean_text(art.get("verification_source") or ""),
                }

    return sorted(by_key.values(), key=lambda x: (x["law_code"], x["article_number"]))


def _collect_articles(
    source_db_path: Path,
    supplemental_path: Optional[Path],
) -> List[Dict[str, Any]]:
    by_key: Dict[Tuple[str, int], Dict[str, Any]] = {}

    src_con = sqlite3.connect(f"file:{source_db_path.as_posix()}?mode=ro", uri=True)
    src_con.row_factory = sqlite3.Row
    try:
        rows = src_con.execute(
            "SELECT law_code, law_name, chapter, article_number, title, content, source_url "
            "FROM law_articles ORDER BY law_code, article_number"
        ).fetchall()
        for row in rows:
            law_code = _clean_text(row["law_code"]).strip()
            art_num = int(row["article_number"])
            spec = CANONICAL_LAWS.get(law_code)
            law_name = _clean_text(spec.law_name if spec else row["law_name"])
            effective_date = spec.effective_date if spec else ""
            is_active = spec.is_active if spec else 1
            title = _clean_text(row["title"])
            content = _clean_text(row["content"])
            chapter = _clean_text(row["chapter"] or "")
            source_doc = _clean_text(spec.source_doc if spec else (row["source_url"] or ""))
            key = (law_code, art_num)
            if key not in by_key or len(content) > len(by_key[key]["content"]):
                by_key[key] = {
                    "id": f"{law_code}_D{art_num}",
                    "law_code": law_code,
                    "law_name": law_name,
                    "article_number": art_num,
                    "title": title,
                    "content": content,
                    "content_norm": normalize_for_search(f"{law_code} {law_name} {title} {content}"),
                    "chapter": chapter,
                    "is_active": is_active,
                    "effective_date": effective_date,
                    "source_doc": source_doc,
                    "verification_status": "curated_unverified",
                    "verification_source": "",
                }
    finally:
        src_con.close()

    if supplemental_path and supplemental_path.exists():
        supp_items = json.loads(supplemental_path.read_text(encoding="utf-8"))
        for item in supp_items:
            law_code = _clean_text(item["law_code"]).strip()
            art_num = int(item["article_number"])
            key = (law_code, art_num)
            if key in by_key:
                continue
            spec = CANONICAL_LAWS.get(law_code)
            law_name = _clean_text(spec.law_name if spec else item.get("law_name", law_code))
            effective_date = spec.effective_date if spec else _clean_text(item.get("effective_date", ""))
            is_active = spec.is_active if spec else int(item.get("is_active", 1))
            title = _clean_text(item["title"])
            content = _clean_text(item["content"])
            chapter = _clean_text(item.get("chapter", ""))
            source_doc = _clean_text(item.get("source_doc", spec.source_doc if spec else ""))
            by_key[key] = {
                "id": f"{law_code}_D{art_num}",
                "law_code": law_code,
                "law_name": law_name,
                "article_number": art_num,
                "title": title,
                "content": content,
                "content_norm": normalize_for_search(f"{law_code} {law_name} {title} {content}"),
                "chapter": chapter,
                "is_active": is_active,
                "effective_date": effective_date,
                "source_doc": source_doc,
                "verification_status": "curated_unverified",
                "verification_source": "",
            }

    return sorted(by_key.values(), key=lambda x: (x["law_code"], x["article_number"]))


def _split_article_rows(article: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Split an article into canonical Clause/Point rows matching Enterprise clause_splitter."""
    article_id = article["id"]
    law_code = article["law_code"]
    art_num = int(article["article_number"])
    title = article["title"]
    clean_text = _clean_text(article["content"])
    if not clean_text:
        return []

    rows: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _append_row(clause_id: str, clause_num: int, text: str) -> None:
        if clause_id in seen_ids:
            return
        seen_ids.add(clause_id)
        clean_clause = _clean_text(text)
        rows.append(
            {
                "clause_id": clause_id,
                "article_id": article_id,
                "law_code": law_code,
                "article_number": art_num,
                "clause_number": clause_num,
                "content": clean_clause,
                "content_norm": normalize_for_search(f"{law_code} {title} {clean_clause}"),
            }
        )

    clause_matches = list(CLAUSE_LINE_RE.finditer(clean_text))
    if not clause_matches:
        _append_row(f"{law_code}_D{art_num}_K0", 0, f"[{law_code} - {title}] {clean_text}")
        return rows

    preamble = clean_text[: clause_matches[0].start()].strip()
    if preamble:
        _append_row(f"{law_code}_D{art_num}_K0", 0, f"[{law_code} - {title}] {preamble}")

    for idx, match in enumerate(clause_matches):
        clause_num = int(match.group(1))
        start = match.end()
        end = clause_matches[idx + 1].start() if idx + 1 < len(clause_matches) else len(clean_text)
        clause_body = clean_text[start:end].strip()
        if not clause_body:
            continue

        point_matches = list(_POINT_LINE_RE.finditer(clause_body))
        if not point_matches:
            header = f"[{law_code} - Điều {art_num} - Khoản {clause_num}]"
            _append_row(f"{law_code}_D{art_num}_K{clause_num}", clause_num, f"{header} {clause_body}")
            continue

        clause_lead = clause_body[: point_matches[0].start()].strip()
        if clause_lead:
            header = f"[{law_code} - Điều {art_num} - Khoản {clause_num}]"
            _append_row(f"{law_code}_D{art_num}_K{clause_num}", clause_num, f"{header} {clause_lead}")

        for p_idx, p_match in enumerate(point_matches):
            point_letter = p_match.group(1).lower()
            p_start = p_match.end()
            p_end = point_matches[p_idx + 1].start() if p_idx + 1 < len(point_matches) else len(clause_body)
            point_body = clause_body[p_start:p_end].strip()
            if not point_body:
                continue
            prefix = f"[{law_code} - Điều {art_num} - Khoản {clause_num} - Điểm {point_letter}]"
            lead_ctx = f"{clause_lead} " if clause_lead else ""
            _append_row(
                f"{law_code}_D{art_num}_K{clause_num}_P{point_letter}",
                clause_num,
                f"{prefix} {lead_ctx}{point_body}".strip(),
            )

    return rows


def _collect_article_clauses(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    clauses: List[Dict[str, Any]] = []
    for art in articles:
        clauses.extend(_split_article_rows(art))
    return clauses


def _collect_textbook_chunks_from_canonical(curriculum_path: Path) -> List[Dict[str, Any]]:
    payload = json.loads(curriculum_path.read_text(encoding="utf-8"))
    units = payload.get("units", [])
    chunks: Dict[str, Dict[str, Any]] = {}

    for unit in units:
        chunk_id = _clean_text(unit["unit_code"]).strip()
        ch_num = int(unit["chapter_number"])
        ch_title = _clean_text(unit["chapter_title"])
        sec_title = _clean_text(unit["section_title"])
        content = _clean_text(unit["content"])
        basis = unit.get("legal_basis") or []
        keywords = _clean_text(", ".join(str(x) for x in basis if str(x).strip()))
        chunks[chunk_id] = {
            "chunk_id": chunk_id,
            "chapter_number": ch_num,
            "chapter_title": ch_title,
            "section_title": sec_title,
            "content": content,
            "content_norm": normalize_for_search(f"{ch_title} {sec_title} {content} {keywords}"),
            "keywords": keywords,
        }

    return sorted(chunks.values(), key=lambda x: (x["chapter_number"], x["chunk_id"]))


def _collect_textbook_chunks(source_db_path: Path) -> List[Dict[str, Any]]:
    chunks: Dict[str, Dict[str, Any]] = {}
    src_con = sqlite3.connect(f"file:{source_db_path.as_posix()}?mode=ro", uri=True)
    src_con.row_factory = sqlite3.Row
    try:
        for row in src_con.execute(
            "SELECT chapter_number, chapter_title, section_code, section_title, keywords, summary, barem_content, legal_basis "
            "FROM textbook_chunks ORDER BY chapter_number, id"
        ).fetchall():
            ch_num = int(row["chapter_number"])
            sec_code = _clean_text(row["section_code"]).strip()
            chunk_id = f"TB_CH{ch_num:02d}_{sec_code}"
            ch_title = _clean_text(row["chapter_title"])
            sec_title = _clean_text(row["section_title"])
            keywords = _clean_text(row["keywords"] or "")
            parts = [
                _clean_text(row["summary"] or ""),
                _clean_text(row["barem_content"] or ""),
                f"Căn cứ pháp lý: {_clean_text(row['legal_basis'])}" if row["legal_basis"] else "",
            ]
            content = "\n\n".join(p for p in parts if p)
            chunks[chunk_id] = {
                "chunk_id": chunk_id,
                "chapter_number": ch_num,
                "chapter_title": ch_title,
                "section_title": sec_title,
                "content": content,
                "content_norm": normalize_for_search(f"{ch_title} {sec_title} {content} {keywords}"),
                "keywords": keywords,
            }

        for row in src_con.execute(
            "SELECT id, chapter_id, chapter_title, section_title, keywords, content, key_takeaways, common_misconceptions "
            "FROM textbook_theory ORDER BY chapter_id, id"
        ).fetchall():
            row_id = _clean_text(row["id"]).strip()
            chunk_id = row_id if row_id.startswith("TH_") else f"TH_{row_id}"
            ch_num = int(row["chapter_id"])
            ch_title = _clean_text(row["chapter_title"])
            sec_title = _clean_text(row["section_title"])
            keywords = _clean_text(row["keywords"] or "")
            parts = [
                _clean_text(row["content"] or ""),
                f"Điểm cốt lõi:\n{_clean_text(row['key_takeaways'])}" if row["key_takeaways"] else "",
                f"Lưu ý sai lầm thường gặp:\n{_clean_text(row['common_misconceptions'])}"
                if row["common_misconceptions"]
                else "",
            ]
            content = "\n\n".join(p for p in parts if p)
            chunks[chunk_id] = {
                "chunk_id": chunk_id,
                "chapter_number": ch_num,
                "chapter_title": ch_title,
                "section_title": sec_title,
                "content": content,
                "content_norm": normalize_for_search(f"{ch_title} {sec_title} {content} {keywords}"),
                "keywords": keywords,
            }

        for row in src_con.execute(
            "SELECT id, topic_code, chapter, framework_title, theory_content "
            "FROM textbook_principles ORDER BY id"
        ).fetchall():
            row_id = _clean_text(row["id"]).strip()
            chunk_id = row_id if row_id.startswith("PR_") else f"PR_{row_id}"
            ch_title = _clean_text(row["chapter"])
            ch_num = _parse_chapter_number(ch_title)
            sec_title = _clean_text(row["framework_title"])
            topic_code = _clean_text(row["topic_code"])
            content = f"{sec_title}\n\n{_clean_text(row['theory_content'] or '')}".strip()
            chunks[chunk_id] = {
                "chunk_id": chunk_id,
                "chapter_number": ch_num,
                "chapter_title": ch_title,
                "section_title": sec_title,
                "content": content,
                "content_norm": normalize_for_search(f"{ch_title} {sec_title} {content} {topic_code}"),
                "keywords": topic_code,
            }
    finally:
        src_con.close()

    return sorted(chunks.values(), key=lambda x: (x["chapter_number"], x["chunk_id"]))


def compute_corpus_sha256(
    articles: List[Dict[str, Any]],
    chunks: List[Dict[str, Any]],
    clauses: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Compute deterministic SHA-256 over canonical corpus payload."""
    payload: Dict[str, Any] = {
        "articles": [
            (
                a["id"],
                a["law_code"],
                a["article_number"],
                a["title"],
                a["content"],
                a["is_active"],
            )
            for a in sorted(articles, key=lambda x: x["id"])
        ],
        "textbook_chunks": [
            (
                c["chunk_id"],
                c["chapter_number"],
                c["chapter_title"],
                c["section_title"],
                c["content"],
            )
            for c in sorted(chunks, key=lambda x: x["chunk_id"])
        ],
    }
    if clauses is not None:
        payload["article_clauses"] = [
            (
                cl["clause_id"],
                cl["article_id"],
                cl["clause_number"],
                cl["content"],
            )
            for cl in sorted(clauses, key=lambda x: x["clause_id"])
        ]
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_vietlaw_db(
    out_db_path: Path,
    *,
    source_db_path: Path = DEFAULT_SOURCE_DB,
    supplemental_path: Optional[Path] = DEFAULT_SUPPLEMENTAL_PATH,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    canonical_statutes_path: Optional[Path] = DEFAULT_CANONICAL_STATUTES_PATH,
    canonical_curriculum_path: Optional[Path] = DEFAULT_CANONICAL_CURRICULUM_PATH,
) -> Dict[str, Any]:
    """Build vietlaw_v2.db atomically and finalize in DELETE journal mode for ?mode=ro."""
    use_canonical_statutes = canonical_statutes_path is not None and canonical_statutes_path.exists()
    use_canonical_curriculum = canonical_curriculum_path is not None and canonical_curriculum_path.exists()

    if not use_canonical_statutes and not source_db_path.exists():
        raise FileNotFoundError(f"Source DB not found: {source_db_path}")

    section1_ddl, _ = load_schema_sections(schema_path)
    articles = (
        _collect_articles_from_canonical(canonical_statutes_path)
        if use_canonical_statutes and canonical_statutes_path is not None
        else _collect_articles(source_db_path, supplemental_path)
    )
    clauses = _collect_article_clauses(articles)
    chunks = (
        _collect_textbook_chunks_from_canonical(canonical_curriculum_path)
        if use_canonical_curriculum and canonical_curriculum_path is not None
        else _collect_textbook_chunks(source_db_path)
    )
    corpus_sha = compute_corpus_sha256(articles, chunks, clauses)

    out_db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_db_path.with_suffix(".db.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    con = sqlite3.connect(str(tmp_path))
    try:
        con.executescript(section1_ddl)
        con.executemany(
            """
            INSERT INTO articles (
                id, law_code, law_name, article_number, title, content,
                content_norm, chapter, is_active, effective_date, source_doc,
                verification_status, verification_source
            ) VALUES (
                :id, :law_code, :law_name, :article_number, :title, :content,
                :content_norm, :chapter, :is_active, :effective_date, :source_doc,
                :verification_status, :verification_source
            )
            """,
            articles,
        )
        con.executemany(
            """
            INSERT INTO article_clauses (
                clause_id, article_id, law_code, article_number,
                clause_number, content, content_norm
            ) VALUES (
                :clause_id, :article_id, :law_code, :article_number,
                :clause_number, :content, :content_norm
            )
            """,
            clauses,
        )
        con.executemany(
            """
            INSERT INTO textbook_chunks (
                chunk_id, chapter_number, chapter_title, section_title,
                content, content_norm, keywords
            ) VALUES (
                :chunk_id, :chapter_number, :chapter_title, :section_title,
                :content, :content_norm, :keywords
            )
            """,
            chunks,
        )
        active_count = sum(1 for a in articles if a["is_active"] == 1)
        doc_count = len({a["law_code"] for a in articles})
        metadata_rows = [
            ("corpus_sha256", corpus_sha),
            ("schema_version", "2.2.0"),
            ("document_count", str(doc_count)),
            ("article_count", str(len(articles))),
            ("active_article_count", str(active_count)),
            ("clause_count", str(len(clauses))),
            ("textbook_chunk_count", str(len(chunks))),
            ("embedding_model", "BAAI/bge-m3"),
            ("reranker_model", "BAAI/bge-reranker-v2-m3"),
            ("built_at_utc", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
        ]
        con.executemany(
            "INSERT INTO corpus_metadata (key, value) VALUES (?, ?)",
            metadata_rows,
        )
        con.commit()
        con.execute("PRAGMA journal_mode = DELETE;")
        con.execute("PRAGMA optimize;")
        con.execute("VACUUM;")
    finally:
        con.close()

    os.replace(tmp_path, out_db_path)
    return {
        "db_path": str(out_db_path),
        "corpus_sha256": corpus_sha,
        "document_count": doc_count,
        "article_count": len(articles),
        "active_article_count": active_count,
        "clause_count": len(clauses),
        "textbook_chunk_count": len(chunks),
    }


def build_sessions_db(
    sessions_db_path: Path,
    *,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
) -> Dict[str, Any]:
    """Initialize or verify sessions.db in WAL mode with foreign_keys=ON."""
    _, section2_ddl = load_schema_sections(schema_path)
    sessions_db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(sessions_db_path))
    try:
        con.executescript(section2_ddl)
        con.commit()
        journal_mode = con.execute("PRAGMA journal_mode;").fetchone()[0]
        fk_enabled = con.execute("PRAGMA foreign_keys;").fetchone()[0]
    finally:
        con.close()

    return {
        "db_path": str(sessions_db_path),
        "journal_mode": str(journal_mode).lower(),
        "foreign_keys": int(fk_enabled),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build VietLawAssist Cloud V2 databases.")
    parser.add_argument("--source-db", type=Path, default=DEFAULT_SOURCE_DB)
    parser.add_argument("--supplemental", type=Path, default=DEFAULT_SUPPLEMENTAL_PATH)
    parser.add_argument("--canonical-statutes", type=Path, default=DEFAULT_CANONICAL_STATUTES_PATH)
    parser.add_argument("--canonical-curriculum", type=Path, default=DEFAULT_CANONICAL_CURRICULUM_PATH)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--build-dense", action="store_true", help="Also build BGE-M3 dense index.")
    args = parser.parse_args(argv)

    out_dir: Path = args.out_dir
    vietlaw_db = out_dir / "vietlaw_v2.db"
    sessions_db = out_dir / "sessions.db"

    corpus_info = build_vietlaw_db(
        vietlaw_db,
        source_db_path=args.source_db,
        supplemental_path=args.supplemental,
        schema_path=args.schema,
        canonical_statutes_path=args.canonical_statutes,
        canonical_curriculum_path=args.canonical_curriculum,
    )
    session_info = build_sessions_db(sessions_db, schema_path=args.schema)

    result: Dict[str, Any] = {"corpus": corpus_info, "sessions": session_info}

    if args.build_dense:
        from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
        from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

        index_dir = out_dir / "indices"
        encoder = BgeM3Encoder()
        with CorpusStore(vietlaw_db) as store:
            dense_idx = DenseIndex.build_from_store(store, encoder, index_dir)
            result["dense_index"] = {
                "index_dir": str(index_dir),
                "doc_count": dense_idx.doc_count,
                "embedding_dim": dense_idx.embedding_dim,
                "corpus_sha256": dense_idx.corpus_sha256,
            }

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
