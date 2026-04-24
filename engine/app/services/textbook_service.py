"""
VietLawAssist Unified — Textbook Knowledge Service (textbook_service.py)
========================================================================
Dịch vụ truy xuất tri thức Giáo trình Pháp luật Đại cương Chuẩn Barem DUT/TMU:
- Nguồn: Giáo trình Pháp luật Đại cương (ĐH Thương Mại 2021, NXB Hà Nội, TS. Trần Thành Thọ)
         kết hợp Barem chuẩn Điểm 10/10 Khoa CNTT - ĐHBK Đà Nẵng.
- Hỗ trợ toàn bộ 9 chương lý thuyết cốt lõi phục vụ truy xuất lai (Hybrid RAG) và giải đề lý thuyết:
  + Chương 1: Lý luận chung về Nhà nước & Nhà nước CHXHCN Việt Nam.
  + Chương 2: Lý luận chung về Pháp luật & Hệ thống VBQPPL.
  + Chương 3: Quy phạm pháp luật & Thực hiện pháp luật.
  + Chương 4: Quan hệ pháp luật.
  + Chương 5: Vi phạm pháp luật & Trách nhiệm pháp lý.
  + Chương 6: Nội dung cơ bản Luật Dân sự (Giao dịch, Vô hiệu, Tài sản, Thừa kế).
  + Chương 7: Nội dung cơ bản Luật Hình sự (Tội phạm, Cấu thành, Đồng phạm, Phòng vệ, Tình thế cấp thiết, Hình phạt).
  + Chương 8: Nội dung cơ bản Luật Hành chính (Quản lý nhà nước, Vi phạm hành chính, Xử phạt VPHC).
  + Chương 9: Pháp luật về Phòng, chống tham nhũng (12 hành vi tham nhũng, Biện pháp phòng ngừa).
"""

import json
import sqlite3
import re
from typing import Optional
from pydantic import BaseModel, Field
from engine.app.core.database import get_db_connection, get_database_path
from engine.app.core.query_preprocessor import query_preprocessor


class TextbookChunkMatch(BaseModel):
    """Kết quả truy xuất một đoạn tri thức giáo trình."""
    id: int
    chapter_number: int
    chapter_title: str
    section_code: str
    section_title: str
    page_range: str
    keywords: list[str]
    summary: str
    barem_content: str
    legal_basis: list[str]
    score: float = 0.0


class TextbookService:
    """Động cơ tri thức giáo trình và khung barem học thuật."""

    def __init__(self, db_path: str = None):
        self.db_path = db_path or get_database_path()

    def search_chunks(self, query: str, top_k: int = 2) -> list[TextbookChunkMatch]:
        """
        Truy xuất các đoạn trích giáo trình phù hợp nhất dựa trên SQLite FTS5.
        """
        if not query or not query.strip():
            return []

        rewritten = query_preprocessor.rewrite_legal_query(query)
        # Làm sạch truy vấn cho SQLite FTS5 và bọc từng token/cụm từ trong ngoặc kép chống injection / syntax error
        clean_words = [
            w for w in re.sub(r'[^\w\s]', " ", rewritten.lower()).split()
            if len(w) > 1 and not w.isdigit()
        ][:32]
        if not clean_words:
            return []

        framing_stopwords = {
            "so", "sánh", "phân", "biệt", "hãy", "trình", "bày", "nêu", "cho", "ví", "dụ",
            "minh", "họa", "hoạ", "câu", "hỏi", "điểm", "giải", "thích", "tại", "sao",
            "như", "thế", "nào", "anh", "chị", "trong", "của", "và", "là", "các", "những",
            "đối", "với", "giữa", "theo",
        }
        content_words = [w for w in clean_words if w not in framing_stopwords]
        fts_tokens = content_words if len(content_words) >= 2 else clean_words

        parts: list[str] = []
        seen_parts: set[str] = set()

        def _add_part(p_str: str) -> None:
            quoted = f'"{p_str}"'
            if p_str and quoted not in seen_parts:
                seen_parts.add(quoted)
                parts.append(quoted)

        if len(clean_words) > 1:
            _add_part(" ".join(clean_words[:6]))
        if len(fts_tokens) > 1:
            _add_part(" ".join(fts_tokens[:6]))

        # Bổ sung cụm từ trượt 2-gram, 3-gram và 4-gram để bắt chính xác thuật ngữ pháp lý đa từ
        candidate_phrases: list[str] = []
        for n in (4, 3, 2):
            if len(clean_words) >= n:
                for i in range(len(clean_words) - n + 1):
                    window = clean_words[i : i + n]
                    if all(w in framing_stopwords for w in window):
                        continue
                    ph = " ".join(window)
                    candidate_phrases.append(ph)
                    if len(parts) < 28:
                        _add_part(ph)

        for w in fts_tokens[:20]:
            _add_part(w)

        fts_query = " OR ".join(parts)
        fetch_limit = max(6, min(top_k * 4, 15))

        try:
            with get_db_connection(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT c.id, c.chapter_number, c.chapter_title, c.section_code,
                           c.section_title, c.page_range, c.keywords, c.summary,
                           c.barem_content, c.legal_basis, bm25(textbook_chunks_fts) AS rank
                    FROM textbook_chunks_fts f
                    JOIN textbook_chunks c ON f.rowid = c.id
                    WHERE textbook_chunks_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT ?
                    """,
                    (fts_query, fetch_limit),
                )
                rows = cursor.fetchall()
                results: list[TextbookChunkMatch] = []
                unique_phrases = list(dict.fromkeys(candidate_phrases))
                for r in rows:
                    kw_list = [k.strip() for k in (r["keywords"] or "").split(",") if k.strip()]
                    lb_list = [l.strip() for l in (r["legal_basis"] or "").split(",") if l.strip()]
                    # bm25 rank càng âm càng khớp -> đổi dấu + thưởng cụm thuật ngữ khớp tiêu đề/từ khóa
                    base_bm25 = max(0.1, -float(r["rank"]))
                    header_low = f"{r['section_title'] or ''} {r['keywords'] or ''}".lower()
                    phrase_bonus = 0.0
                    for ph in unique_phrases:
                        if len(ph.split()) >= 2 and ph in header_low:
                            phrase_bonus += 3.5 if len(ph.split()) >= 3 else 2.0
                    score_val = round(base_bm25 + min(phrase_bonus, 25.0), 4)
                    results.append(
                        TextbookChunkMatch(
                            id=r["id"],
                            chapter_number=r["chapter_number"],
                            chapter_title=r["chapter_title"],
                            section_code=r["section_code"],
                            section_title=r["section_title"],
                            page_range=r["page_range"] or "",
                            keywords=kw_list,
                            summary=r["summary"] or "",
                            barem_content=r["barem_content"] or "",
                            legal_basis=lb_list,
                            score=score_val,
                        )
                    )
                results.sort(key=lambda m: m.score, reverse=True)
                return results[: max(1, min(top_k, 10))]
        except Exception:
            return self._fallback_keyword_search(rewritten, top_k)

    def _fallback_keyword_search(self, query: str, top_k: int = 2) -> list[TextbookChunkMatch]:
        """Dự phòng tìm kiếm theo LIKE nếu FTS gặp sự cố."""
        try:
            words = [w for w in query.lower().split() if len(w) > 2]
            with get_db_connection(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, chapter_number, chapter_title, section_code, section_title, page_range, keywords, summary, barem_content, legal_basis FROM textbook_chunks"
                )
                rows = cursor.fetchall()
                scored: list[tuple[float, sqlite3.Row]] = []
                for r in rows:
                    combined = f"{r['section_title']} {r['keywords']} {r['summary']}".lower()
                    overlap = sum(1 for w in words if w in combined)
                    if overlap > 0:
                        scored.append((float(overlap), r))

                scored.sort(key=lambda x: x[0], reverse=True)
                results: list[TextbookChunkMatch] = []
                for score_val, r in scored[:top_k]:
                    kw_list = [k.strip() for k in (r["keywords"] or "").split(",") if k.strip()]
                    lb_list = [l.strip() for l in (r["legal_basis"] or "").split(",") if l.strip()]
                    results.append(
                        TextbookChunkMatch(
                            id=r["id"],
                            chapter_number=r["chapter_number"],
                            chapter_title=r["chapter_title"],
                            section_code=r["section_code"],
                            section_title=r["section_title"],
                            page_range=r["page_range"] or "",
                            keywords=kw_list,
                            summary=r["summary"] or "",
                            barem_content=r["barem_content"] or "",
                            legal_basis=lb_list,
                            score=score_val,
                        )
                    )
                return results
        except Exception:
            return []

    def get_archetype_framework(self, archetype_code: str) -> Optional[dict]:
        """Lấy khung hướng dẫn và quy tắc barem giải bài tập theo dạng đề."""
        try:
            with get_db_connection(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, topic_code, chapter, framework_title, rules_json, theory_content FROM textbook_principles WHERE topic_code = ? OR id = ? LIMIT 1",
                    (archetype_code, archetype_code),
                )
                r = cursor.fetchone()
                if not r:
                    return None
                rules = json.loads(r["rules_json"]) if r["rules_json"] else {}
                return {
                    "id": r["id"],
                    "topic_code": r["topic_code"],
                    "chapter": r["chapter"],
                    "framework_title": r["framework_title"],
                    "rules": rules,
                    "theory_content": r["theory_content"],
                }
        except Exception:
            return None

    def get_chapter_overview(self, chapter_num: int) -> Optional[dict]:
        """Lấy tổng quan tri thức của một chương (1..9)."""
        pid = f"TMU_PLDC_CH{chapter_num}"
        try:
            with get_db_connection(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, topic_code, chapter, framework_title, rules_json, theory_content FROM textbook_principles WHERE id LIKE ? LIMIT 1",
                    (f"{pid}%",),
                )
                r = cursor.fetchone()
                if not r:
                    return None
                rules = json.loads(r["rules_json"]) if r["rules_json"] else {}
                return {
                    "id": r["id"],
                    "chapter": r["chapter"],
                    "framework_title": r["framework_title"],
                    "rules": rules,
                    "theory_content": r["theory_content"],
                }
        except Exception:
            return None

    def build_textbook_grounding(self, query: str, top_k: int = 2) -> str:
        """
        Đóng gói tri thức giáo trình thành khối [TÀI LIỆU CĂN CỨ: GIÁO TRÌNH PLDC]
        để nạp vào Prompt cho LLM hoặc Statutory Solver.
        """
        matches = self.search_chunks(query, top_k=top_k)
        if not matches:
            return ""

        blocks = []
        for m in matches:
            basis_str = "; ".join(m.legal_basis) if m.legal_basis else "Giáo trình Pháp luật đại cương (ĐH Thương Mại 2021)"
            blocks.append(
                f"--- [TÀI LIỆU CĂN CỨ: {m.section_title} ({m.chapter_title}, {m.page_range})] ---\n"
                f"Căn cứ pháp lý & học thuật: {basis_str}\n"
                f"Tóm lược: {m.summary}\n\n"
                f"NỘI DUNG BAREM CHUẨN:\n{m.barem_content.strip()}"
            )
        return "\n\n".join(blocks)


textbook_service = TextbookService()
