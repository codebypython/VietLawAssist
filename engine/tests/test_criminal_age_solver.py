"""
VietLawAssist Unified — Tests for Criminal Age Solver (test_criminal_age_solver.py)
===================================================================================
Kiểm thử bộ giải xác định độ tuổi chịu trách nhiệm hình sự (Điều 9 & Điều 12 BLHS 2015).
Đạt chuẩn Barem 10/10 ĐHBK Đà Nẵng.
"""

import pytest
from engine.app.services.solvers.criminal_age_solver import criminal_age_solver, CriminalAgeResult


def test_criminal_age_solver_under_14():
    """Dưới 14 tuổi: Miễn hoàn toàn trách nhiệm hình sự theo Điều 12 BLHS."""
    query = "Nguyễn Văn A sinh ngày 15/06/2012, thực hiện hành vi trộm cắp tài sản ngày 10/05/2024. Hỏi A có phải chịu trách nhiệm hình sự không?"
    res = criminal_age_solver.solve(query)
    assert isinstance(res, CriminalAgeResult)
    assert res.is_liable is False
    assert res.age_years < 14
    assert "KHÔNG PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ" in res.solution_text
    assert "Điều 12" in res.solution_text
    assert "Điều 9" in res.solution_text


def test_criminal_age_solver_14_to_16_less_serious():
    """Từ đủ 14 đến dưới 16 tuổi: Không chịu TNHS đối với tội phạm ít nghiêm trọng hoặc nghiêm trọng."""
    query = "Trần Văn B sinh ngày 20/03/2009, phạm tội ít nghiêm trọng (khung hình phạt tối đa 3 năm tù) ngày 15/08/2024. B có phải chịu TNHS không?"
    res = criminal_age_solver.solve(query)
    assert res.age_years == 15
    assert res.is_liable is False
    assert "KHÔNG PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ" in res.solution_text
    assert "Khoản 2 Điều 12" in res.solution_text


def test_criminal_age_solver_14_to_16_very_serious():
    """Từ đủ 14 đến dưới 16 tuổi: Phải chịu TNHS đối với tội rất nghiêm trọng hoặc đặc biệt nghiêm trọng quy định tại Khoản 2 Điều 12."""
    query = "Lê Văn C sinh ngày 10/01/2009, thực hiện hành vi giết người (Điều 123 BLHS - đặc biệt nghiêm trọng) ngày 15/05/2024. C có phải chịu TNHS không?"
    res = criminal_age_solver.solve(query)
    assert res.age_years == 15
    assert res.is_liable is True
    assert "PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ" in res.solution_text
    assert "Khoản 2 Điều 12" in res.solution_text


def test_criminal_age_solver_above_16():
    """Từ đủ 16 tuổi trở lên: Phải chịu TNHS về mọi tội phạm theo Khoản 1 Điều 12 BLHS."""
    query = "Hoàng Văn D sinh ngày 05/02/2007, thực hiện hành vi cố ý gây thương tích ngày 10/08/2024. D có phải chịu TNHS không?"
    res = criminal_age_solver.solve(query)
    assert res.age_years >= 16
    assert res.is_liable is True
    assert "PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ VỀ MỌI TỘI PHẠM" in res.solution_text
    assert "Khoản 1 Điều 12" in res.solution_text


def test_criminal_age_solver_structure_3_steps():
    """Kiểm tra cấu trúc giải bài tập tuân thủ đúng 3 bước Barem Bách Khoa."""
    query = "Đối tượng E sinh ngày 01/01/2010 gây tai nạn ngày 02/01/2024."
    res = criminal_age_solver.solve(query)
    text = res.solution_text
    assert "Bước 1: Xác định độ tuổi chính xác" in text
    assert "Bước 2: Phân loại" in text
    assert "Bước 3: Đối chiếu" in text
    assert "KẾT LUẬN CUỐI CÙNG:" in text


def test_criminal_age_solver_clause_2_art_12_crimes():
    """Kiểm tra nhận diện mặc định mức độ nghiêm trọng đối với các tội danh Khoản 2 Điều 12 (Điều 141, 168, 251)."""
    # 1. Điều 168 (Cướp tài sản) ở tuổi 15
    q_robbery = "Trần Văn M (sinh 01/01/2009) thực hiện hành vi phạm tội theo Điều 168 BLHS vào ngày 15/06/2024. M có phải chịu TNHS không?"
    res_robbery = criminal_age_solver.solve(q_robbery)
    assert res_robbery.age_years == 15
    assert res_robbery.is_liable is True
    assert "PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ" in res_robbery.solution_text

    # 2. Điều 141 (Hiếp dâm) ở tuổi 15
    q_rape = "Đối tượng N sinh ngày 10/02/2009 phạm tội hiếp dâm (Điều 141) vào ngày 20/07/2024."
    res_rape = criminal_age_solver.solve(q_rape)
    assert res_rape.age_years == 15
    assert res_rape.is_liable is True
    assert "PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ" in res_rape.solution_text

    # 3. Điều 251 (Mua bán trái phép chất ma túy) ở tuổi 15
    q_drug = "Vũ Văn P (sinh ngày 05/03/2009) có hành vi mua bán trái phép chất ma túy (Điều 251) ngày 12/08/2024."
    res_drug = criminal_age_solver.solve(q_drug)
    assert res_drug.age_years == 15
    assert res_drug.is_liable is True
    assert "PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ" in res_drug.solution_text


def test_criminal_age_solver_prefixed_by_dieu_12_or_9():
    """Kiểm tra câu hỏi viện dẫn trước Điều 12 và Điều 9 không làm sai lệch tội danh thực tế (e.g. Điều 123 Giết người)."""
    query = "Căn cứ Điều 9 và Điều 12 Bộ luật Hình sự 2015, hỏi A sinh ngày 01/01/2009 phạm tội Giết người (Điều 123) vào ngày 01/06/2024 có phải chịu trách nhiệm hình sự không?"
    res = criminal_age_solver.solve(query)
    assert res.age_years == 15
    assert res.is_liable is True
    assert "Điều 123" in res.solution_text
    assert "PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ" in res.solution_text

