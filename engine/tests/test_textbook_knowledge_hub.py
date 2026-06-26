"""
VietLawAssist Unified — Tests for Textbook Knowledge Hub (test_textbook_knowledge_hub.py)
==========================================================================================
Kiểm thử toàn diện Kho tri thức Giáo trình Pháp luật Đại cương 9 Chương (TMU / DUE / NEU):
1. Tính toàn vẹn của CSDL SQLite (bảng textbook_principles, textbook_chunks và ảo hóa FTS5).
2. Độ phủ 100% toàn bộ 9 chương lý thuyết cốt lõi của môn học.
3. Tìm kiếm FTS5 các khái niệm lý luận trọng tâm (Tham nhũng, Phòng vệ chính đáng, Cấu thành tội phạm, Hợp đồng vô hiệu...).
4. Trích xuất khung quy tắc Barem học thuật theo từng dạng bài thi (QPPL, VPPL, Thừa kế, Tuổi TNHS, Đúng/Sai).
5. Đóng gói khối Grounded RAG phục vụ sinh câu trả lời chuẩn sư phạm Bách Khoa.
"""

import pytest
import sqlite3
from engine.app.core.database import get_database_path, get_db_connection
from engine.app.services.textbook_service import textbook_service


def test_textbook_database_tables_and_counts():
    """Kiểm tra sự tồn tại và số lượng bản ghi của các bảng tri thức giáo trình."""
    db_path = get_database_path()
    with get_db_connection(db_path) as conn:
        cursor = conn.cursor()

        # 1. Bảng textbook_principles (>= 15 khung bài học/chương)
        cursor.execute("SELECT count(*) FROM textbook_principles")
        principles_count = cursor.fetchone()[0]
        assert principles_count >= 15, f"Expected at least 15 principles, got {principles_count}"

        # 2. Bảng textbook_chunks (23 đoạn trích toàn diện)
        cursor.execute("SELECT count(*) FROM textbook_chunks")
        chunks_count = cursor.fetchone()[0]
        assert chunks_count == 23, f"Expected 23 textbook chunks, got {chunks_count}"

        # 3. Bảng ảo FTS5 textbook_chunks_fts
        cursor.execute("SELECT count(*) FROM textbook_chunks_fts")
        fts_count = cursor.fetchone()[0]
        assert fts_count == 23, f"Expected 23 FTS indexed chunks, got {fts_count}"


def test_textbook_all_nine_chapters_covered():
    """Kiểm tra toàn bộ 9 chương đều có tài liệu trong textbook_chunks."""
    db_path = get_database_path()
    with get_db_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT chapter_number FROM textbook_chunks ORDER BY chapter_number ASC")
        chapters = [r[0] for r in cursor.fetchall()]
        assert chapters == list(range(1, 10)), f"Expected chapters 1..9, got {chapters}"


def test_textbook_fts5_search_corruption():
    """Kiểm tra tìm kiếm FTS5 khái niệm 12 hành vi tham nhũng (Chương 9)."""
    matches = textbook_service.search_chunks("12 hành vi tham nhũng và biện pháp phòng ngừa", top_k=2)
    assert len(matches) > 0
    top = matches[0]
    assert top.chapter_number == 9
    assert "tham nhũng" in top.section_title.lower()
    assert "tham ô" in top.barem_content.lower() or "hối lộ" in top.barem_content.lower()


def test_textbook_fts5_search_defense_and_necessity():
    """Kiểm tra tìm kiếm FTS5 phòng vệ chính đáng và tình thế cấp thiết (Chương 7)."""
    matches = textbook_service.search_chunks("phòng vệ chính đáng và tình thế cấp thiết", top_k=2)
    assert len(matches) > 0
    top = matches[0]
    assert top.chapter_number == 7
    assert "phòng vệ chính đáng" in top.section_title.lower()
    assert len(top.legal_basis) > 0


def test_textbook_fts5_search_four_elements_of_crime():
    """Kiểm tra tìm kiếm FTS5 4 yếu tố cấu thành tội phạm (Chương 7)."""
    matches = textbook_service.search_chunks("bốn yếu tố cấu thành tội phạm khách quan chủ quan", top_k=2)
    assert len(matches) > 0
    top = matches[0]
    assert top.chapter_number == 7
    assert "tội phạm" in top.section_title.lower()
    assert "khách quan" in top.barem_content.lower()
    assert "chủ quan" in top.barem_content.lower()


def test_textbook_fts5_search_void_contract():
    """Kiểm tra tìm kiếm FTS5 hợp đồng dân sự vô hiệu (Chương 6)."""
    matches = textbook_service.search_chunks("giao dịch dân sự và hợp đồng vô hiệu", top_k=2)
    assert len(matches) > 0
    top = matches[0]
    assert top.chapter_number == 6
    assert "vô hiệu" in top.section_title.lower() or "dân sự" in top.chapter_title.lower()


def test_textbook_fts5_search_administrative_violation():
    """Kiểm tra tìm kiếm FTS5 quản lý nhà nước và xử phạt vi phạm hành chính (Chương 8)."""
    matches = textbook_service.search_chunks("quản lý hành chính nhà nước và xử phạt vi phạm hành chính", top_k=2)
    assert len(matches) > 0
    top = matches[0]
    assert top.chapter_number == 8
    assert "hành chính" in top.section_title.lower()


def test_textbook_chapter_overview_retrieval():
    """Kiểm tra truy xuất tổng quan cho từng chương từ 1 đến 9."""
    for ch_num in range(1, 10):
        overview = textbook_service.get_chapter_overview(ch_num)
        assert overview is not None, f"Chapter {ch_num} overview must exist"
        assert "framework_title" in overview
        assert "rules" in overview
        assert len(overview["theory_content"]) > 0


def test_textbook_archetype_framework_retrieval():
    """Kiểm tra truy xuất khung barem cho 5 dạng đề thi trọng tâm."""
    archetypes = ["QPPL_STRUCT", "VPPL_ELEMENTS", "CIVIL_INHERIT", "CRIMINAL_AGE", "TRUE_FALSE"]
    for arch in archetypes:
        framework = textbook_service.get_archetype_framework(arch)
        assert framework is not None, f"Framework for {arch} must exist"
        assert len(framework["framework_title"]) > 0
        assert len(framework["theory_content"]) > 0


def test_textbook_grounding_builder():
    """Kiểm tra hàm build_textbook_grounding định dạng khối tài liệu grounded chuẩn xác."""
    grounding = textbook_service.build_textbook_grounding("nguyên tắc áp dụng văn bản quy phạm pháp luật", top_k=2)
    assert len(grounding) > 100
    assert "--- [TÀI LIỆU CĂN CỨ:" in grounding
    assert "NỘI DUNG BAREM CHUẨN:" in grounding


def test_textbook_fts5_special_characters_and_reserved_keywords_safety():
    """
    Kiểm tra FTS5 query được sanitize chống syntax error / injection:
    Các từ khóa nhạy cảm SQLite FTS5 ('NOT', 'AND', 'OR', 'NEAR', '*', '^')
    phải được bọc an toàn và không gây crash OperationalError.
    """
    dangerous_queries = [
        "NOT AND OR NEAR * ^",
        "hành vi tham nhũng NOT được tha thứ",
        "hợp đồng vô hiệu AND tài sản",
        "phòng vệ chính đáng OR tình thế cấp thiết",
        "điều luật: * 123",
        "\"trích dẫn kép\" và 'đơn'",
    ]
    for q in dangerous_queries:
        # Không được ném ngoại lệ OperationalError
        matches = textbook_service.search_chunks(q, top_k=2)
        assert isinstance(matches, list)


def test_textbook_fts5_phrase_matching_boost():
    """
    Kiểm tra cơ chế phrase boosting: Cụm từ chính xác nguyên vẹn
    phải cho điểm liên quan cao hơn các kết quả chỉ khớp từ rời rạc.
    """
    matches = textbook_service.search_chunks("phòng vệ chính đáng và tình thế cấp thiết", top_k=1)
    assert len(matches) > 0
    top = matches[0]
    assert top.score > 5.0, f"Expected boosted BM25 score > 5.0, got {top.score}"
    assert "phòng vệ chính đáng" in top.section_title.lower()
