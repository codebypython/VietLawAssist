"""Regression tests for V1 Local Fallback StatutorySolver and CitationGuardrail on Barem exam samples."""

from __future__ import annotations

from engine.app.core.guardrail import citation_guardrail
from engine.app.services.solvers.statutory_solver import StatutorySolver


def test_lookup_verified_article_blocks_cross_law_and_historical_leaks() -> None:
    q_hp = "Phân tích cấu trúc quy phạm pháp luật (Điều 65 Hiến pháp 2013)"
    q_blds2005 = "Phân tích cấu trúc quy phạm pháp luật (Điều 132 Bộ luật Dân sự 2005)"
    q_blhs1999 = "Phân tích cấu trúc quy phạm pháp luật (Điều 121 Bộ luật Hình sự 1999)"

    assert StatutorySolver._lookup_verified_article(q_hp) is None
    assert StatutorySolver._lookup_verified_article(q_blds2005) is None
    assert StatutorySolver._lookup_verified_article(q_blhs1999) is None


def test_qppl_dissection_on_three_barem_samples_and_historical_guardrail() -> None:
    q_hp65 = (
        'Phân tích cấu trúc quy phạm pháp luật sau: "Lực lượng vũ trang nhân dân tuyệt đối trung thành với Tổ quốc, '
        'Nhân dân, với Đảng và Nhà nước, có nhiệm vụ bảo vệ độc lập, chủ quyền, thống nhất, toàn vẹn lãnh thổ của Tổ quốc, '
        'an ninh quốc gia và trật tự, an toàn xã hội; bảo vệ Nhân dân, Đảng, Nhà nước và chế độ xã hội chủ nghĩa; '
        'cùng toàn dân xây dựng đất nước và thực hiện nghĩa vụ quốc tế". (Điều 65 Hiến pháp 2013)'
    )
    sol_hp = StatutorySolver._solve_qppl_structure_dissection(q_hp65)
    assert "HNGD2014" not in sol_hp
    assert "Hôn nhân" not in sol_hp
    assert "Lực lượng vũ trang nhân dân" in sol_hp
    assert "Không có" in sol_hp

    q_blds2005 = (
        'Phân tích cấu trúc quy phạm pháp luật sau: "Khi một bên tham gia giao dịch dân sự do bị lừa dối hoặc bị đe dọa '
        'thì có quyền yêu cầu Toà án tuyên bố giao dịch dân sự đó là vô hiệu" (Điều 132 Bộ luật Dân sự 2005)'
    )
    sol_2005 = StatutorySolver._solve_qppl_structure_dissection(q_blds2005)
    assert "BLHS" not in sol_2005 and "Hình sự" not in sol_2005
    assert "quy phạm trao quyền" in sol_2005.lower()
    assert "Không có" in sol_2005

    q_blhs1999 = (
        'Phân tích cấu trúc quy phạm pháp luật sau: "Người nào xúc phạm nghiêm trọng nhân phẩm, danh dự của người khác, '
        'thì bị phạt cảnh cáo, cải tạo không giam giữ đến hai năm hoặc phạt tù từ ba tháng đến hai năm" '
        "(Điều 121 Bộ luật Hình sự 1999)"
    )
    sol_1999 = StatutorySolver._solve_qppl_structure_dissection(q_blhs1999)
    assert "Quy định ẩn" in sol_1999
    assert "phạt cảnh cáo" in sol_1999

    # Guardrail must classify historical laws as EXTERNAL_STATUTE, never UNVERIFIED_IN_CORPUS
    g_2005 = citation_guardrail.verify("Căn cứ Điều 132 Bộ luật Dân sự 2005.")
    assert g_2005.citations[0].citation_scope == "EXTERNAL_STATUTE"
    assert "CẢNH BÁO ẢO GIÁC" not in g_2005.citations[0].details

    g_1999 = citation_guardrail.verify("Căn cứ Điều 121 Bộ luật Hình sự 1999.")
    assert g_1999.citations[0].citation_scope == "EXTERNAL_STATUTE"
    assert "CẢNH BÁO ẢO GIÁC" not in g_1999.citations[0].details


def test_qhpl_loan_order_and_financial_details() -> None:
    q_qhpl = (
        "Phân tích cơ cấu của quan hệ pháp luật: Tháng 10/2009 bà B có vay của chị T số tiền 300 triệu đồng "
        "để hùn vốn kinh doanh. Bà B hẹn tháng 2/2010 sẽ trả đủ vốn và lãi là 30 triệu đồng cho chị T."
    )
    sol = StatutorySolver._solve_qhpl_structure_dissection(q_qhpl)
    idx_sub = sol.index("1. **Chủ thể quan hệ pháp luật:**")
    idx_content = sol.index("2. **Nội dung quan hệ pháp luật")
    idx_obj = sol.index("3. **Khách thể quan hệ pháp luật:**")
    assert idx_sub < idx_content < idx_obj
    assert "300 triệu đồng" in sol
    assert "30 triệu đồng" in sol
    assert "tháng 2/2010" in sol
    assert "có năng lực chủ thể đầy đủ" in sol
    assert citation_guardrail.verify(sol).status == "PASSED"


def test_vppl_hoa_chau_minh_homicide_and_minor_protection() -> None:
    q_vppl = (
        "Chị Thanh (40 tuổi, không chồng), có quan hệ với anh Lê Mạnh H (đã có vợ), và sinh được một đứa con (cháu Minh).\n"
        "Sau khi chấm dứt quan hệ với anh H, chị luôn bị một người tên Đỗ Thị Kim Hoa (43 tuổi) - vợ của H, gọi điện thoại chửi mắng.\n"
        "Ngày 06/11/2011, Hoa đến nhà chị Thanh (Đông Anh, Hà Nội). Tại đây, Hoa xin được bế đứa trẻ, chị Thanh đồng ý.\n"
        "Lấy cớ nghe điện thoại, Hoa bế cháu xuống bếp và dùng chiếc kim khâu lốp dài 7cm mang theo đâm vào đỉnh thóp đầu cháu.\n"
        "Sợ bị phát hiện, Hoa lấy mũ đậy vết đâm lại, nhưng máu chảy quá nhiều, cháu khóc thét lên nên bị mọi người phát hiện.\n"
        "Sau khi đưa đi cấp cứu, cháu Minh (40 ngày tuổi) qua đời.\n"
        "Hoa (sinh năm 1974, Đông Anh, Hà Nội) không có bệnh về tâm thần, chưa có tiền án, là một người làm ruộng.\n"
        "Câu hỏi:\n"
        "1/ Hành vi của Hoa có phải là vi phạm pháp luật không?\n"
        "2/ Nếu có, hãy phân tích cấu thành của vi phạm pháp luật trên."
    )
    sol = StatutorySolver.solve_vppl_situation(q_vppl)
    assert "Đỗ Thị Kim Hoa CÓ VI PHẠM PHÁP LUẬT" in sol
    assert "Cháu Minh CÓ VI PHẠM" not in sol
    assert "Cháu Minh KHÔNG vi phạm pháp luật" in sol
    assert "Điều 123 Bộ luật Hình sự năm 2015" in sol
    assert "Điều 134" not in sol
    assert "06/11/2011" in sol
    assert "Đông Anh, Hà Nội" in sol
    assert "kim khâu lốp dài 7cm" in sol
    g = citation_guardrail.verify(sol)
    assert g.status == "PASSED"
    assert g.unverified_count == 0
