"""
VietLawAssist Unified — Legal Corpus & Curriculum Knowledge Hub Endpoints (knowledge.py)
========================================================================================
Cung cấp các dịch vụ tra cứu pháp điển thực định (205 điều luật / 10 văn bản QPPL)
và kho tri thức Giáo trình Pháp luật Đại cương 9 chương + Khung Barem Điểm 10 ĐHBK Đà Nẵng.
"""

import json
import re
from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from engine.app.core.database import get_db_connection, get_database_path
from engine.app.core.guardrail import LAW_CODE_VARIANTS
from engine.app.services.textbook_service import textbook_service

router = APIRouter()


def _extract_law_code_candidates(text: str) -> list[str]:
    """Trích xuất mã văn bản luật theo đúng thứ tự xuất hiện trong văn bản, chống dương tính giả (VD: 'hp' trong 'thpt')."""
    if not text:
        return []
    hits: list[tuple[int, int, list[str]]] = []
    low = text.lower()
    for key, variants in LAW_CODE_VARIANTS.items():
        if len(key) <= 5 and key.isalpha():
            pat = re.compile(rf"(?<!\w){re.escape(key)}(?!\w)", re.IGNORECASE)
        else:
            pat = re.compile(re.escape(key), re.IGNORECASE)
        m = pat.search(low)
        if m:
            # Ưu tiên cụm xuất hiện sớm hơn; nếu trùng vị trí thì ưu tiên cụm dài/cụ thể hơn
            hits.append((m.start(), -len(key), variants))
    hits.sort(key=lambda x: (x[0], x[1]))
    ordered: list[str] = []
    for _, _, variants in hits:
        ordered.extend(variants)
    return ordered


@router.get("/corpus/codes")
def list_statutory_codes():
    """Liệt kê toàn bộ các bộ luật / văn bản quy phạm pháp luật trong CSDL SQLite WAL."""
    db_path = get_database_path()
    with get_db_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT law_code,
                   MAX(law_name) AS law_name,
                   COUNT(*) AS article_count,
                   MIN(article_number) AS min_article,
                   MAX(article_number) AS max_article,
                   SUM(COALESCE(word_count, 0)) AS total_words
            FROM law_articles
            GROUP BY law_code
            ORDER BY article_count DESC, law_code ASC
            """
        )
        rows = [dict(r) for r in cursor.fetchall()]

    total_articles = sum(int(r.get("article_count") or 0) for r in rows)
    return {
        "total_codes": len(rows),
        "total_articles": total_articles,
        "codes": rows,
    }


@router.get("/corpus/articles")
def list_statutory_articles(
    law_code: Optional[str] = Query(None, description="Lọc theo mã văn bản luật (VD: BLDS2015, BLHS2015)"),
    q: Optional[str] = Query(None, description="Từ khóa lọc theo số điều, tiêu đề hoặc nội dung"),
    limit: int = Query(30, ge=1, le=250),
    offset: int = Query(0, ge=0),
):
    """Duyệt danh sách điều luật thực định có phân trang và bộ lọc đa tiêu chí."""
    db_path = get_database_path()
    conditions = []
    params: list = []

    if law_code and law_code.strip():
        conditions.append("law_code = ?")
        params.append(law_code.strip().upper())

    if q and q.strip():
        q_clean = q.strip()
        if q_clean.isdigit():
            conditions.append("(article_number = ? OR title LIKE ? OR content LIKE ?)")
            params.extend([int(q_clean), f"%{q_clean}%", f"%{q_clean}%"])
        else:
            like_pat = f"%{q_clean}%"
            conditions.append("(title LIKE ? OR content LIKE ? OR article_id LIKE ? OR law_name LIKE ?)")
            params.extend([like_pat, like_pat, like_pat, like_pat])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    with get_db_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(f"SELECT COUNT(*) AS cnt FROM law_articles {where_sql}", params)
        total = int(cursor.fetchone()["cnt"])

        cursor.execute(
            f"""
            SELECT id, article_id, law_code, law_name, chapter, section,
                   article_number, title, content, effective_date, source_url, word_count
            FROM law_articles
            {where_sql}
            ORDER BY law_code ASC, article_number ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        )
        items = [dict(r) for r in cursor.fetchall()]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": items,
    }


@router.get("/corpus/lookup")
def lookup_statutory_article(
    article_number: int = Query(..., ge=1, le=2500, description="Số hiệu điều luật cần đối chiếu"),
    law_code: Optional[str] = Query(None, description="Mã bộ luật hoặc tên gọi văn bản"),
    context: Optional[str] = Query(None, description="Ngữ cảnh câu trả lời để tự động suy diễn đạo luật"),
):
    """Tra cứu nguyên văn điều luật từ trích dẫn trong văn bản (phục vụ Verbatim Statute Drawer)."""
    db_path = get_database_path()
    candidates: list[str] = []

    if law_code and law_code.strip():
        lc_raw = law_code.strip()
        lc_low = lc_raw.lower()
        candidates.append(lc_raw.upper())
        if lc_low in LAW_CODE_VARIANTS:
            candidates.extend(LAW_CODE_VARIANTS[lc_low])
        else:
            candidates.extend(_extract_law_code_candidates(lc_raw))

    if not candidates and context:
        # 1. Ưu tiên tuyệt đối tên đạo luật đứng ngay sau cụm 'Điều <article_number>' (cửa sổ 95 ký tự)
        art_rx = re.compile(rf"Điều\s+0*{article_number}(?!\d)", re.IGNORECASE)
        for m in art_rx.finditer(context):
            after_window = context[m.end(): m.end() + 95]
            clause_cut = re.split(r"[.;\n]|(?:\bvà\s+Điều\b)|(?:\bcùng\s+Điều\b)", after_window, maxsplit=1)[0]
            local_cands = _extract_law_code_candidates(clause_cut)
            if local_cands:
                candidates.extend(local_cands)

        # 2. Nếu ngay sau Điều X không ghi tên luật (VD: 'Điều 650, Điều 651 Bộ luật Dân sự'), mở rộng cửa sổ lân cận
        if not candidates:
            for m in art_rx.finditer(context):
                around = context[max(0, m.start() - 60): min(len(context), m.end() + 140)]
                candidates.extend(_extract_law_code_candidates(around))

        # 3. Fallback toàn ngữ cảnh câu trả lời + từ khóa miền pháp lý
        if not candidates:
            candidates.extend(_extract_law_code_candidates(context))
            ctx_low = context.lower()
            if any(k in ctx_low for k in ["thừa kế", "di chúc", "di sản", "giao dịch dân sự", "bồi thường thiệt hại"]):
                candidates.extend(["BLDS2015", "BLDS"])
            if any(k in ctx_low for k in ["trách nhiệm hình sự", "tội phạm", "hình phạt tù", "khởi tố"]):
                candidates.extend(["BLHS2015", "BLHS"])
            if any(k in ctx_low for k in ["hợp đồng lao động", "người lao động", "thử việc"]):
                candidates.extend(["BLLD2019", "BLLD"])
            if any(k in ctx_low for k in ["kết hôn", "ly hôn", "vợ chồng", "cấp dưỡng"]):
                candidates.extend(["HNGD2014", "HNGD"])

    # Khử trùng lặp giữ nguyên thứ tự ưu tiên
    dedup_codes = list(dict.fromkeys(candidates))

    with get_db_connection(db_path) as conn:
        cursor = conn.cursor()
        row = None
        if dedup_codes:
            placeholders = ",".join("?" for _ in dedup_codes)
            order_cases = " ".join(f"WHEN ? THEN {idx}" for idx in range(len(dedup_codes)))
            cursor.execute(
                f"""
                SELECT id, article_id, law_code, law_name, chapter, section,
                       article_number, title, content, full_text, effective_date, source_url, word_count
                FROM law_articles
                WHERE article_number = ? AND law_code IN ({placeholders})
                ORDER BY CASE law_code {order_cases} ELSE 999 END ASC, id ASC
                LIMIT 1
                """,
                (article_number, *dedup_codes, *dedup_codes),
            )
            row = cursor.fetchone()

        if row is None:
            cursor.execute(
                """
                SELECT id, article_id, law_code, law_name, chapter, section,
                       article_number, title, content, full_text, effective_date, source_url, word_count
                FROM law_articles
                WHERE article_number = ?
                ORDER BY id ASC
                """,
                (article_number,),
            )
            matches = [dict(r) for r in cursor.fetchall()]
            if not matches:
                raise HTTPException(
                    status_code=404,
                    detail=f"Không tìm thấy Điều {article_number} trong CSDL pháp điển thực định.",
                )
            return {
                "found": True,
                "article": matches[0],
                "alternatives": matches[1:],
            }

        primary = dict(row)
        cursor.execute(
            """
            SELECT article_id, law_code, law_name, article_number, title
            FROM law_articles
            WHERE article_number = ? AND article_id != ?
            ORDER BY law_code ASC
            """,
            (article_number, primary["article_id"]),
        )
        alternatives = [dict(r) for r in cursor.fetchall()]
        return {
            "found": True,
            "article": primary,
            "alternatives": alternatives,
        }


@router.get("/corpus/articles/{article_id}")
def get_statutory_article_by_id(article_id: str):
    """Lấy nguyên văn một điều luật hoặc chuyên đề Giáo trình/Barem cụ thể theo mã định danh article_id."""
    aid = article_id.strip()
    db_path = get_database_path()
    with get_db_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, article_id, law_code, law_name, chapter, section,
                   article_number, title, content, full_text, effective_date, source_url, word_count
            FROM law_articles
            WHERE article_id = ?
            LIMIT 1
            """,
            (aid,),
        )
        row = cursor.fetchone()
        if row:
            data = dict(row)
            data["is_textbook_corpus"] = False
            return data

        # Hỗ trợ đối chiếu nguyên văn mục Giáo trình / Barem (CHUNK_<id>)
        if aid.upper().startswith("CHUNK_") and aid[6:].isdigit():
            chunk_id = int(aid[6:])
            cursor.execute(
                """
                SELECT id, chapter_number, chapter_title, section_code, section_title,
                       page_range, keywords, summary, barem_content, legal_basis
                FROM textbook_chunks
                WHERE id = ?
                LIMIT 1
                """,
                (chunk_id,),
            )
            crow = cursor.fetchone()
            if crow:
                cd = dict(crow)
                parts = []
                if cd.get("summary"):
                    parts.append(f"I. TÓM LƯỢC TRỌNG TÂM:\n{cd['summary'].strip()}")
                if cd.get("barem_content"):
                    parts.append(f"II. NỘI DUNG CHUẨN BAREM ĐIỂM 10:\n{cd['barem_content'].strip()}")
                if cd.get("legal_basis"):
                    parts.append(f"III. CĂN CỨ PHÁP LÝ LIÊN KẾT:\n{cd['legal_basis'].strip()}")
                if cd.get("keywords"):
                    parts.append(f"IV. TỪ KHÓA TRA CỨU:\n{cd['keywords'].strip()}")
                full_text = "\n\n".join(parts)
                sec_label = f"Mục {cd.get('section_code') or ''}".strip()
                if cd.get("page_range"):
                    sec_label = f"{sec_label} ({cd['page_range']})".strip()
                return {
                    "id": cd["id"],
                    "article_id": f"CHUNK_{cd['id']}",
                    "law_code": "GIAO_TRINH_CHUNK",
                    "law_name": "Giáo trình Pháp luật Đại cương (ĐH Thương Mại 2021) & Khung Barem ĐHBK Đà Nẵng",
                    "chapter": cd.get("chapter_title") or f"Chương {cd.get('chapter_number') or ''}".strip(),
                    "section": sec_label,
                    "section_code": cd.get("section_code") or "",
                    "page_range": cd.get("page_range") or "",
                    "article_number": 0,
                    "title": cd.get("section_title") or f"Chuyên đề Barem #{cd['id']}",
                    "content": full_text,
                    "full_text": full_text,
                    "effective_date": "Học liệu chuẩn hóa",
                    "source_url": None,
                    "word_count": len(full_text.split()),
                    "is_textbook_corpus": True,
                }

        # Hỗ trợ đối chiếu nguyên văn đơn vị Lý luận Giáo trình (TH_CH... / GIAO_TRINH_PLDC)
        cursor.execute(
            """
            SELECT id, chapter_id, chapter_title, section_code, section_title,
                   topic_code, keywords, content, key_takeaways, common_misconceptions, word_count, source
            FROM textbook_theory
            WHERE id = ?
            LIMIT 1
            """,
            (aid,),
        )
        trow = cursor.fetchone()
        if trow:
            td = dict(trow)
            parts = []
            if td.get("content"):
                parts.append(f"I. NỘI DUNG LÝ LUẬN CHUYÊN SÂU:\n{td['content'].strip()}")
            if td.get("key_takeaways"):
                parts.append(f"II. TRỌNG TÂM GHI NHỚ (KEY TAKEAWAYS):\n{td['key_takeaways'].strip()}")
            if td.get("common_misconceptions"):
                parts.append(f"III. BẪY ĐỀ THI & NHẬN ĐỊNH SAI LẦM THƯỜNG GẶP:\n{td['common_misconceptions'].strip()}")
            if td.get("keywords"):
                parts.append(f"IV. TỪ KHÓA TRA CỨU:\n{td['keywords'].strip()}")
            full_text = "\n\n".join(parts)
            return {
                "id": td["id"],
                "article_id": str(td["id"]),
                "law_code": "GIAO_TRINH_PLDC",
                "law_name": td.get("source") or "Giáo trình Pháp luật Đại cương (9 Chương Lý luận & Chế định)",
                "chapter": td.get("chapter_title") or f"Chương {td.get('chapter_id') or ''}".strip(),
                "section": td.get("section_code") or "",
                "section_code": td.get("section_code") or "",
                "page_range": "",
                "article_number": 0,
                "title": td.get("section_title") or str(td["id"]),
                "content": full_text,
                "full_text": full_text,
                "effective_date": "Giáo trình chuẩn hóa",
                "source_url": None,
                "word_count": td.get("word_count") or len(full_text.split()),
                "is_textbook_corpus": True,
            }

    raise HTTPException(status_code=404, detail=f"Không tìm thấy điều luật hoặc học liệu có mã '{aid}'.")


@router.get("/curriculum/chapters")
def list_curriculum_chapters():
    """Trả về toàn bộ cấu trúc 9 chương Giáo trình Pháp luật Đại cương, Barem và Bẫy nhận định."""
    db_path = get_database_path()
    with get_db_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, chapter_number, chapter_title, section_code, section_title,
                   page_range, keywords, summary, barem_content, legal_basis
            FROM textbook_chunks
            ORDER BY chapter_number ASC, id ASC
            """
        )
        chunk_rows = [dict(r) for r in cursor.fetchall()]

        cursor.execute(
            """
            SELECT id, chapter_id, chapter_title, section_code, section_title,
                   topic_code, keywords, content, key_takeaways, common_misconceptions, word_count, source
            FROM textbook_theory
            ORDER BY chapter_id ASC, id ASC
            """
        )
        theory_rows = [dict(r) for r in cursor.fetchall()]

        cursor.execute(
            """
            SELECT id, topic_code, chapter, framework_title, rules_json, theory_content
            FROM textbook_principles
            ORDER BY id ASC
            """
        )
        principle_rows = [dict(r) for r in cursor.fetchall()]

    chapters_map: dict[int, dict] = {}
    for ch_num in range(1, 10):
        overview = textbook_service.get_chapter_overview(ch_num)
        chapters_map[ch_num] = {
            "chapter_number": ch_num,
            "chapter_title": overview["chapter"] if overview else f"Chương {ch_num}",
            "framework_title": overview["framework_title"] if overview else "",
            "overview_theory": overview["theory_content"] if overview else "",
            "overview_rules": overview["rules"] if overview else {},
            "barem_sections": [],
            "theory_units": [],
        }

    for cr in chunk_rows:
        ch_num = int(cr.get("chapter_number") or 0)
        if ch_num not in chapters_map:
            chapters_map[ch_num] = {
                "chapter_number": ch_num,
                "chapter_title": cr.get("chapter_title") or f"Chương {ch_num}",
                "framework_title": "",
                "overview_theory": "",
                "overview_rules": {},
                "barem_sections": [],
                "theory_units": [],
            }
        if not chapters_map[ch_num]["chapter_title"] or chapters_map[ch_num]["chapter_title"] == f"Chương {ch_num}":
            if cr.get("chapter_title"):
                chapters_map[ch_num]["chapter_title"] = cr["chapter_title"]
        chapters_map[ch_num]["barem_sections"].append(
            {
                "id": cr["id"],
                "section_code": cr["section_code"],
                "section_title": cr["section_title"],
                "page_range": cr["page_range"] or "",
                "keywords": [k.strip() for k in (cr.get("keywords") or "").split(",") if k.strip()],
                "summary": cr.get("summary") or "",
                "barem_content": cr.get("barem_content") or "",
                "legal_basis": [b.strip() for b in (cr.get("legal_basis") or "").split(",") if b.strip()],
            }
        )

    for tr in theory_rows:
        raw_cid = str(tr.get("chapter_id") or "")
        digits = "".join(ch for ch in raw_cid if ch.isdigit())
        ch_num = int(digits) if digits else 0
        target = chapters_map.get(ch_num)
        unit = {
            "id": tr["id"],
            "section_code": tr.get("section_code") or "",
            "section_title": tr.get("section_title") or "",
            "topic_code": tr.get("topic_code") or "",
            "keywords": [k.strip() for k in (tr.get("keywords") or "").split(",") if k.strip()],
            "content": tr.get("content") or "",
            "key_takeaways": tr.get("key_takeaways") or "",
            "common_misconceptions": tr.get("common_misconceptions") or "",
            "source": tr.get("source") or "",
        }
        if target is not None:
            target["theory_units"].append(unit)

    archetype_principles = []
    for pr in principle_rows:
        parsed_rules = {}
        if pr.get("rules_json"):
            try:
                parsed_rules = json.loads(pr["rules_json"])
            except Exception:
                parsed_rules = {}
        archetype_principles.append(
            {
                "id": pr["id"],
                "topic_code": pr.get("topic_code") or "",
                "chapter": pr.get("chapter") or "",
                "framework_title": pr.get("framework_title") or "",
                "rules": parsed_rules,
                "theory_content": pr.get("theory_content") or "",
            }
        )

    ordered_chapters = [chapters_map[k] for k in sorted(chapters_map.keys()) if k > 0]
    return {
        "curriculum_source": "Giáo trình Pháp luật Đại cương (ĐH Thương Mại 2021) & Chuẩn Barem Khoa CNTT - ĐHBK Đà Nẵng",
        "total_chapters": len(ordered_chapters),
        "total_barem_sections": len(chunk_rows),
        "total_theory_units": len(theory_rows),
        "chapters": ordered_chapters,
        "principles": archetype_principles,
    }


@router.get("/curriculum/search")
def search_curriculum_knowledge(
    q: str = Query(..., min_length=1, description="Truy vấn tìm kiếm giáo trình và barem"),
    top_k: int = Query(5, ge=1, le=10),
):
    """Tìm kiếm trực tiếp trên kho Giáo trình 9 chương bằng SQLite FTS5 + Phrase Boosting."""
    matches = textbook_service.search_chunks(q, top_k=top_k)
    return {
        "query": q,
        "count": len(matches),
        "results": [m.model_dump() for m in matches],
    }
