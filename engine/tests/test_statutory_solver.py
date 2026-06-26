"""
VietLawAssist Unified — Tests for Statutory Solver (test_statutory_solver.py)
=============================================================================
Covers: Multi-statement True/False, Single-statement True/False,
Theory comparison (lỗi cố ý trực tiếp vs gián tiếp), and Situation VPPL (Bà A, Bà B, Anh C).
"""

import pytest
from engine.app.services.solvers.statutory_solver import statutory_solver
from engine.app.services.model_registry import model_registry


def test_statutory_solver_multi_true_false():
    """Kiểm tra giải đề Đúng/Sai đa nhận định gồm 5 câu trong đề mẫu."""
    query = """Câu 1. (5 điểm) Các nhận định sau đây đúng hay sai? Giải thích tại sao?
1. Thiệt hại thực tế xảy ra cho xã hội là dấu hiệu bắt buộc trong mặt khách quan của vi phạm pháp luật .
2. Hành vi tuân thủ pháp luật, thi hành pháp luật và sử dụng pháp luật đều được thực hiện dưới dạng không hành động.
3. Hình thức chính thể quân chủ là hình thức nhà nước mà ở đó quyền lực của người đứng đầu nhà nước là vô hạn.
4. Người mất năng lực hành vi dân sự là người nghiện các chất kích thích.
5. Các cơ quan ngang bộ thuộc hệ thống cơ quan quyền lực nhà nước ở trung ương."""

    solution = statutory_solver.solve_true_false(query)
    assert "NHẬN ĐỊNH 1" in solution
    assert "NHẬN ĐỊNH 2" in solution
    assert "NHẬN ĐỊNH 3" in solution
    assert "NHẬN ĐỊNH 4" in solution
    assert "NHẬN ĐỊNH 5" in solution

    # Tất cả 5 nhận định trong đề thi đều SAI
    assert solution.count("KẾT LUẬN: SAI.") == 5
    assert "Mặt khách quan" in solution
    assert "Tuân thủ pháp luật" in solution
    assert "quân chủ hạn chế" in solution.lower() or "quân chủ lập hiến" in solution.lower()
    assert "Điều 22" in solution and "Điều 24" in solution
    assert "CƠ QUAN HÀNH CHÍNH NHÀ NƯỚC" in solution or "cơ quan hành chính" in solution.lower()


def test_statutory_solver_single_true_false_verbatim_constitution():
    """Kiểm tra nhận định đúng lấy nguyên văn Hiến pháp không bị phán bừa là SAI."""
    query = "Nhận định sau đây đúng hay sai: Quốc hội là cơ quan đại biểu cao nhất của Nhân dân, cơ quan duy nhất có quyền lập hiến và lập pháp."
    solution = statutory_solver.solve_true_false(query)
    assert "KẾT LUẬN: ĐÚNG." in solution
    assert "Điều 69 Hiến pháp" in solution


def test_statutory_solver_theory_comparison():
    """Kiểm tra bài tập so sánh lỗi cố ý trực tiếp và cố ý gián tiếp theo Điều 10 BLHS."""
    query = "Câu 2. (2 điểm) So sánh lỗi cố ý trực tiếp và cố ý gián tiếp. Cho ví dụ minh hoạ."
    solution = statutory_solver.solve_theory_comparison(query)
    assert "Điều 10 Bộ luật Hình sự" in solution
    assert "Điểm giống nhau" in solution
    assert "Điểm khác nhau" in solution
    assert "lý trí" in solution.lower()
    assert "ý chí" in solution.lower()
    assert "MONG MUỐN" in solution
    assert "ĐỂ MẶC" in solution
    assert "VÍ DỤ MINH HỌA THỰC TIỄN" in solution


def test_statutory_solver_vppl_situation():
    """Kiểm tra giải bài tập tình huống Bà A, Bà B, Anh C đập phá đồ đạc chuẩn 3 phần."""
    query = """Câu 3. (3 điểm) Bài tập tình huống
Bà A (50 tuổi) và bà B (48 tuổi), sinh sống tại huyện Hoà Vang, thành phố Đà Nẵng, là hàng xóm của nhau.
Do không hợp tính, hai bà này thường hay xích mích, lời qua tiếng lại. Vì vậy, bà B thỉnh thoảng nói không hay về bà A với những người khác.
Bà A có một người con là C, đang làm công nhân cho xí nghiệp X ở Đồng Nai. Một lần về thăm nhà, nghe kể chuyện bà B nói xấu mẹ mình, anh C tức giận, tìm đến nhà bà B, đập phá đồ đạc.
Từ tình huống pháp luật nêu trên, hãy:
1. Xác định có hay không vi phạm pháp luật của các chủ thể.
2. Phân tích cấu thành vi phạm pháp luật của các chủ thể (nếu có) trong tình huống nêu trên."""

    solution = statutory_solver.solve_vppl_situation(query)

    # Phần 1: Các chủ thể
    assert "Bà A KHÔNG vi phạm pháp luật" in solution
    assert "Bà B" in solution
    assert "Anh C CÓ VI PHẠM PHÁP LUẬT" in solution

    # Phần 2: Cấu thành 4 mặt của Anh C
    assert "Mặt khách quan" in solution
    assert "Mặt chủ quan" in solution
    assert "lý trí" in solution.lower()
    assert "ý chí" in solution.lower()
    assert "Chủ thể" in solution
    assert "Mặt khách thể" in solution

    # Phần 3: Loại vi phạm & điều luật
    assert "Nghị định 144/2021" in solution or "Điều 15" in solution
    assert "Điều 178" in solution
    assert "Điều 584" in solution


def test_archetype_detection_edge_cases():
    """Kiểm tra nhận diện archetype chính xác, không nhầm lẫn giữa thừa kế, so sánh và tình huống."""
    # Thừa kế có ngày sinh
    q_inherit = "Cháu Nam sinh ngày 15/08/2012 là con của anh Bắc, anh Bắc chết trước ông Nội, hỏi cháu Nam có được hưởng thừa kế thế vị không?"
    assert model_registry.detect_archetype(q_inherit) == "INHERIT_MATH"

    # So sánh lý luận
    q_compare = "So sánh lỗi cố ý trực tiếp và cố ý gián tiếp. Cho ví dụ minh hoạ."
    assert model_registry.detect_archetype(q_compare) == "THEORY_CONCEPT"

    # Tình huống VPPL
    q_vppl = "Bài tập tình huống: Anh C tức giận tìm đến nhà bà B đập phá đồ đạc. Phân tích cấu thành VPPL."
    assert model_registry.detect_archetype(q_vppl) == "SITUATION_VPPL"


def test_statutory_solver_vppl_situation_dynamic_uniqueness():
    """Kiểm tra tính động của solver: tuyệt đối không sinh văn bản tĩnh Bà A/Bà B Hoà Vang cho tình huống mới."""
    query = """Bài tập tình huống:
Ông Nam (55 tuổi) và anh Tuấn (22 tuổi) ở quận Hải Châu, thành phố Đà Nẵng.
Do mâu thuẫn tiền bạc, anh Tuấn tức giận dùng gậy tìm đến nhà ông Nam, đập phá xe máy của ông Nam làm vỡ yếm xe và đồng hồ.
Hãy xác định vi phạm pháp luật và phân tích cấu thành."""

    solution = statutory_solver.solve_vppl_situation(query)
    assert "Bà A" not in solution
    assert "Bà B" not in solution
    assert "Hoà Vang" not in solution
    assert "Ông Nam" in solution
    assert "Anh Tuấn" in solution
    assert "Hải Châu" in solution or "HẢI CHÂU" in solution
    assert "Điều 178" in solution
    assert "Điều 584" in solution
    assert "lý trí" in solution.lower()
    assert "ý chí" in solution.lower()


def test_statutory_solver_vppl_situation_ungrounded_transparent_notice():
    """Kiểm tra phản hồi minh bạch khi câu hỏi không có tình tiết vi phạm thực tế."""
    query = "Hôm nay thời tiết thành phố rất đẹp, bầu trời trong xanh."
    solution = statutory_solver.solve_vppl_situation(query)
    assert "MINH BẠCH HỌC THUẬT" in solution
    assert "Zero-Sycophancy" in solution
    assert "Bà A" not in solution


def test_statutory_solver_dynamic_true_false_property_rights():
    """Kiểm tra RAG động giải câu Đúng/Sai về quyền sở hữu tư nhân theo Điều 32 Hiến pháp 2013."""
    query = "Nhận định sau đây đúng hay sai: Ở Việt Nam, quyền sở hữu tư nhân và quyền thừa kế được pháp luật công nhận và bảo hộ."
    solution = statutory_solver.solve_true_false(query)
    assert "KẾT LUẬN: ĐÚNG." in solution
    assert "Điều 32" in solution or "Hiến pháp" in solution


def test_statutory_solver_vppl_situation_theft_category_dispatch():
    """Kiểm tra điều hướng động tình huống Trộm cắp sang Điều 173 BLHS và Điều 15 NĐ 144."""
    query = "Bài tập tình huống: Anh H (25 tuổi) lén lút vào nhà ông K trộm chiếc xe máy trị giá 20 triệu đồng. Hãy xác định vi phạm pháp luật và phân tích cấu thành."
    solution = statutory_solver.solve_vppl_situation(query)
    assert "đập phá" not in solution
    assert "Điều 178" not in solution
    assert "Điều 173" in solution
    assert "Điều 15" in solution
    assert "Anh H CÓ VI PHẠM PHÁP LUẬT" in solution
    assert "Ông K KHÔNG vi phạm pháp luật" in solution


def test_statutory_solver_vppl_situation_bodily_harm_category_dispatch():
    """Kiểm tra điều hướng động tình huống Cố ý gây thương tích sang Điều 134 BLHS và Điều 7 NĐ 144."""
    query = "Anh A (30 tuổi) dùng gậy đánh anh B gãy tay tại quận Cẩm Lệ, thương tích 15%."
    solution = statutory_solver.solve_vppl_situation(query)
    assert "đập phá" not in solution
    assert "Điều 178" not in solution
    assert "Điều 134" in solution
    assert "QUẬN CẨM LỆ" in solution
    # Không nuốt cụm thương tích 15% vào tiêu đề địa danh
    assert "thương tích 15%" not in solution.splitlines()[1]


def test_statutory_solver_subject_no_self_contradiction():
    """Kiểm tra loại trừ tuyệt đối tình trạng một chủ thể vừa KHÔNG vi phạm vừa CÓ vi phạm."""
    query = "Bài tập tình huống: Ông Bình và Anh Dũng ở quận Sơn Trà đập vỡ kính xe máy."
    solution = statutory_solver.solve_vppl_situation(query)
    assert "Anh Dũng KHÔNG vi phạm" not in solution
    assert "Anh Dũng CÓ VI PHẠM" in solution
    assert "Anh Dũng ở" not in solution


def test_statutory_solver_vietnamese_name_regex_integrity():
    """Kiểm tra biểu thức chính quy chữ hoa tiếng Việt không nuốt các từ nối có dấu như 'ở', 'đi'."""
    query = "Cô Mai ở Đà Nẵng bị Anh Tuấn đập phá tài sản."
    solution = statutory_solver.solve_vppl_situation(query)
    assert "Cô Mai ở" not in solution
    assert "Cô Mai" in solution
    assert "Anh Tuấn" in solution


def test_statutory_solver_dynamic_true_false_generalization():
    """Kiểm tra tổng quát hóa nhận định Đúng/Sai không chứa chuỗi hardcode và nhận diện đúng các bẫy đề thi."""
    # Nhận định thời hiệu 20 năm
    q_time = "Nhận định: Mọi tội phạm đều có thời hiệu truy cứu trách nhiệm hình sự là 20 năm."
    sol_time = statutory_solver.solve_true_false(q_time)
    assert "5 năm là sai lệch" not in sol_time
    assert "KẾT LUẬN: SAI." in sol_time

    # Bẫy năng lực pháp luật dân sự
    q_cap = "Nhận định sau đây đúng hay sai: Năng lực pháp luật dân sự của cá nhân chỉ phát sinh khi người đó thành niên."
    sol_cap = statutory_solver.solve_true_false(q_cap)
    assert "KẾT LUẬN: SAI." in sol_cap

    # Bẫy 4 dấu hiệu VPPL
    q_act = "Nhận định: Mọi hành vi trái pháp luật đều là vi phạm pháp luật."
    sol_act = statutory_solver.solve_true_false(q_act)
    assert "KẾT LUẬN: SAI." in sol_act


def test_statutory_solver_theory_qppl_qhpl_and_fault_pair_generalization():
    """Kiểm tra bóc tách thật QPPL (3 bộ phận + hình thức thực hiện), QHPL (Chủ thể/Khách thể/Nội dung/SKPL) và so sánh động cặp lỗi bất kỳ."""
    from engine.app.core.guardrail import citation_guardrail

    # 1. QPPL cấm đoán hình sự (Khoản 1 Điều 128 BLHS 2015)
    q_qppl_crim = (
        "Hãy phân tích cơ cấu của quy phạm pháp luật sau: "
        "'Người nào vô ý làm chết người, thì bị phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 01 năm đến 05 năm' "
        "(Khoản 1 Điều 128 BLHS 2015)"
    )
    assert model_registry.detect_archetype(q_qppl_crim) == "THEORY_CONCEPT"
    sol_qppl_crim = statutory_solver.solve_theory_comparison(q_qppl_crim)
    assert "Khẳng định nhận định là SAI" not in sol_qppl_crim
    assert "Bộ phận Giả định" in sol_qppl_crim
    assert "Bộ phận Quy định" in sol_qppl_crim and "Quy định ẩn" in sol_qppl_crim
    assert "Bộ phận Chế tài" in sol_qppl_crim
    assert "Tuân thủ pháp luật" in sol_qppl_crim
    assert citation_guardrail.verify(sol_qppl_crim).status == "PASSED"

    # 2. QPPL trao quyền (Điều 32 Hiến pháp 2013) -> Sử dụng pháp luật, không nhầm sang mệnh lệnh bắt buộc
    q_qppl_emp = (
        "Phân tích cơ cấu quy phạm pháp luật tại Điều 32 Hiến pháp 2013: "
        "'Mọi người có quyền sở hữu về thu nhập hợp pháp, của cải để dành, nhà ở, tư liệu sinh hoạt, tư liệu sản xuất'"
    )
    sol_qppl_emp = statutory_solver.solve_theory_comparison(q_qppl_emp)
    assert "quy phạm trao quyền" in sol_qppl_emp.lower()
    assert "Sử dụng pháp luật" in sol_qppl_emp
    assert "phải tuân thủ đúng mệnh lệnh" not in sol_qppl_emp.lower()
    assert citation_guardrail.verify(sol_qppl_emp).status == "PASSED"

    # 3. QHPL dân sự (hợp đồng thuê nhà ở)
    q_qhpl = (
        "Anh Nguyễn Văn An (25 tuổi) ký hợp đồng thuê nhà ở của bà Trần Thị Hoa (50 tuổi) trong 12 tháng "
        "với giá 8 triệu đồng/tháng. Hãy phân tích cơ cấu quan hệ pháp luật dân sự (Chủ thể, Khách thể, Nội dung) và sự kiện pháp lý."
    )
    assert model_registry.detect_archetype(q_qhpl) == "THEORY_CONCEPT"
    sol_qhpl = statutory_solver.solve_theory_comparison(q_qhpl)
    assert "Chủ thể quan hệ pháp luật" in sol_qhpl
    assert "Nguyễn Văn An" in sol_qhpl and "Trần Thị Hoa" in sol_qhpl
    assert "Khách thể quan hệ pháp luật" in sol_qhpl
    assert "Nội dung quan hệ pháp luật" in sol_qhpl
    assert "SỰ KIỆN PHÁP LÝ" in sol_qhpl
    assert "tham nhũng" not in sol_qhpl.lower()
    assert citation_guardrail.verify(sol_qhpl).status == "PASSED"

    # 4. So sánh lỗi cố ý gián tiếp và lỗi vô ý vì quá tự tin -> đúng cặp lỗi được hỏi, cấm trả nhầm đề cố định
    q_fault_pair = "Hãy phân biệt lỗi cố ý gián tiếp và lỗi vô ý vì quá tự tin. Cho ví dụ minh họa."
    sol_fault_pair = statutory_solver.solve_theory_comparison(q_fault_pair)
    assert "SO SÁNH LỖI CỐ Ý TRỰC TIẾP VÀ CỐ Ý GIÁN TIẾP" not in sol_fault_pair
    assert "LỖI CỐ Ý GIÁN TIẾP VÀ LỖI VÔ Ý VÌ QUÁ TỰ TIN" in sol_fault_pair
    assert "Điều 10" in sol_fault_pair and "Điều 11" in sol_fault_pair
    assert citation_guardrail.verify(sol_fault_pair).status == "PASSED"


def test_statutory_solver_vppl_alias_merging_location_and_non_violent_omission():
    """Kiểm tra gộp đồng tham chiếu tên người ('Anh Trần Văn Hải' + 'anh Hải'), trích xuất địa danh chuẩn, và phân loại hành vi không hành động hành chính."""
    from engine.app.core.guardrail import citation_guardrail

    query = (
        "Anh Trần Văn Hải (38 tuổi) là chủ cơ sở kinh doanh tại quận Hải Châu, Đà Nẵng. "
        "Dù đã được đoàn kiểm tra nhắc nhở nhưng anh Hải vẫn cố tình không trang bị bình chữa cháy theo quy định. "
        "Hãy xác định vi phạm pháp luật và phân tích cấu thành."
    )
    sol = statutory_solver.solve_vppl_situation(query)

    # Không tách thành 2 chủ thể mâu thuẫn
    assert "Anh Hải KHÔNG vi phạm" not in sol
    assert "Anh Trần Văn Hải CÓ VI PHẠM PHÁP LUẬT" in sol

    # Địa danh chuẩn xác, không cắt 'cơ sở kinh doanh' thành 'KINH'
    assert "TẠI KINH" not in sol
    assert "QUẬN HẢI CHÂU" in sol

    # Hành vi không hành động hành chính, không bịa 'đập phá đồ đạc' hay Điều 178 / Điều 584, 589 BLDS
    assert "không hành động" in sol.lower()
    assert "đập phá" not in sol.lower()
    assert "Điều 178" not in sol
    assert "Điều 584" not in sol and "Điều 589" not in sol
    assert "Hành chính" in sol or "hành chính" in sol.lower()
    assert citation_guardrail.verify(sol).status == "PASSED"


def test_statutory_solver_true_false_statutory_age_and_threshold_traps_and_clean_headers():
    """Kiểm tra bộ đối chiếu ngưỡng số học/độ tuổi luật định và loại bỏ tiêu đề ban bệ / emoji trang trí."""
    from pathlib import Path
    from engine.app.core.guardrail import citation_guardrail

    traps_false = [
        ("Nhận định Đúng hay Sai: Người lao động là người từ đủ 18 tuổi trở lên làm việc theo hợp đồng lao động.", "15 tuổi"),
        ("Nhận định Đúng hay Sai: Nam nữ từ đủ 18 tuổi trở lên đều được phép đăng ký kết hôn.", "Điều 8"),
        ("Nhận định Đúng hay Sai: Người từ đủ 16 tuổi trở lên là người thành niên và có năng lực hành vi dân sự đầy đủ.", "Điều 20"),
        ("Nhận định Đúng hay Sai: Thời gian thử việc đối với vị trí cần trình độ cao đẳng trở lên tối đa là 90 ngày.", "Điều 25"),
        ("Nhận định Đúng hay Sai: Lãi suất vay tài sản do các bên thỏa thuận mức 30%/năm vẫn hợp pháp toàn bộ.", "Điều 468"),
        ("Nhận định Đúng hay Sai: Con chưa thành niên được hưởng phần di sản bắt buộc bằng 1/2 suất thừa kế theo pháp luật.", "Điều 644"),
    ]
    for q, expected_ref in traps_false:
        ans = statutory_solver.solve_true_false(q)
        assert "KẾT LUẬN: SAI." in ans, f"Expected SAI. for {q}, got:\n{ans}"
        assert expected_ref in ans
        assert citation_guardrail.verify(ans).status == "PASSED"

    sol_labor_true = statutory_solver.solve_true_false(
        "Nhận định Đúng hay Sai: Độ tuổi lao động tối thiểu của người lao động nói chung là từ đủ 15 tuổi trở lên."
    )
    assert "KẾT LUẬN: ĐÚNG." in sol_labor_true
    assert citation_guardrail.verify(sol_labor_true).status == "PASSED"

    # Không dùng danh xưng ban bệ ảo '[HỘI ĐỒNG CHẤM THI...]' hay emoji trang trí trong model_registry
    multi_ans = statutory_solver.solve_true_false("1. Mọi hành vi trái pháp luật đều là vi phạm pháp luật.\n2. Quốc hội có quyền lập hiến.")
    assert "HỘI ĐỒNG CHẤM THI" not in multi_ans
    mr_src = Path(model_registry.__class__.__module__.replace(".", "/") + ".py")
    if mr_src.exists():
        raw_mr = mr_src.read_text(encoding="utf-8")
        for banned_emoji in ("📋", "📌", "🏛️"):
            assert banned_emoji not in raw_mr


def test_statutory_solver_bidirectional_thresholds_and_double_negation():
    """Kiểm tra đối chiếu hai chiều (ĐÚNG trong biên / SAI vượt biên) và phủ định kép cho nhận định Đúng/Sai."""
    from engine.app.core.guardrail import citation_guardrail

    valid_true_cases = [
        ("Nhận định Đúng hay Sai: Các bên trong hợp đồng vay tài sản có quyền thỏa thuận mức lãi suất 15%/năm.", "Điều 468"),
        ("Nhận định Đúng hay Sai: Nam 22 tuổi, nữ 19 tuổi tự nguyện kết hôn và không vi phạm điều cấm thì đủ điều kiện về độ tuổi kết hôn.", "Điều 8"),
        ("Nhận định Đúng hay Sai: Doanh nghiệp thỏa thuận thời gian thử việc 45 ngày đối với vị trí kỹ sư phần mềm yêu cầu trình độ đại học là đúng quy định.", "Điều 25"),
        ("Nhận định Đúng hay Sai: Tiền lương của người lao động trong thời gian thử việc được hai bên thỏa thuận bằng 90% mức lương của công việc đó là hợp pháp.", "Điều 26"),
        ("Nhận định Đúng hay Sai: Chồng không có quyền yêu cầu ly hôn trong trường hợp vợ đang nuôi con 8 tháng tuổi.", "Điều 51"),
        ("Nhận định Đúng hay Sai: Không phải chỉ người từ đủ 18 tuổi trở lên mới được làm người lao động theo hợp đồng lao động.", "Điều 13"),
    ]
    for q, expected_ref in valid_true_cases:
        ans = statutory_solver.solve_true_false(q)
        assert "KẾT LUẬN: ĐÚNG." in ans, f"Expected ĐÚNG. for {q}, got:\n{ans}"
        assert expected_ref in ans
        assert citation_guardrail.verify(ans).status == "PASSED"

    extra_false_cases = [
        ("Nhận định Đúng hay Sai: Chồng không có quyền yêu cầu ly hôn khi vợ đang nuôi con 15 tháng tuổi.", "Điều 51"),
        ("Nhận định Đúng hay Sai: Thời gian thử việc đối với công việc khác (lao động phổ thông) được phép kéo dài 15 ngày làm việc.", "Điều 25"),
    ]
    for q, expected_ref in extra_false_cases:
        ans = statutory_solver.solve_true_false(q)
        assert "KẾT LUẬN: SAI." in ans, f"Expected SAI. for {q}, got:\n{ans}"
        assert expected_ref in ans
        assert citation_guardrail.verify(ans).status == "PASSED"


def test_statutory_solver_qppl_negation_copula_and_empowering_remedy_dissection():
    """Đảm bảo bóc tách cơ cấu QPPL không cắt đứt từ phủ định 'không' khỏi vị ngữ và không đảo ngược bản chất trao quyền / cấm đoán."""
    from engine.app.core.guardrail import citation_guardrail

    d51 = statutory_solver.dissect_qppl_text(
        "Chồng không có quyền yêu cầu ly hôn trong trường hợp vợ đang có thai, sinh con hoặc đang nuôi con dưới 12 tháng tuổi.",
        law_label="Khoản 3 Điều 51 Luật Hôn nhân và Gia đình 2014",
    )
    assert d51["norm_kind"] == "PROHIBITORY"
    assert '"Chồng không"' not in d51["gia_dinh"]

    d22 = statutory_solver.dissect_qppl_text(
        "Phòng vệ chính đáng không phải là tội phạm.",
        law_label="Khoản 1 Điều 22 Bộ luật Hình sự 2015",
    )
    assert d22["norm_kind"] == "PRINCIPLE_OR_DEFINITION"
    assert '"Phòng vệ chính đáng không"' not in d22["gia_dinh"]

    d186 = statutory_solver.dissect_qppl_text(
        "Người không phải là chủ sở hữu có quyền chiếm hữu tài sản theo thỏa thuận hoặc theo quy định của pháp luật.",
        law_label="Điều 186 Bộ luật Dân sự 2015",
    )
    assert d186["norm_kind"] == "EMPOWERING"
    assert "Người không phải là chủ sở hữu" in d186["gia_dinh"]

    d127 = statutory_solver.dissect_qppl_text(
        "Khi một bên tham gia giao dịch dân sự do bị lừa dối hoặc bị đe dọa, cưỡng ép thì có quyền yêu cầu Tòa án tuyên bố giao dịch dân sự đó là vô hiệu.",
        law_label="Điều 127 Bộ luật Dân sự 2015",
    )
    assert d127["norm_kind"] == "EMPOWERING"

    d123 = statutory_solver.dissect_qppl_text(
        "Điều cấm của luật là những quy định của luật không cho phép chủ thể thực hiện những hành vi nhất định.",
        law_label="Điều 123 Bộ luật Dân sự 2015",
    )
    assert d123["norm_kind"] == "PRINCIPLE_OR_DEFINITION"
    assert '"Điều"' not in d123["gia_dinh"]

    sol_qppl = statutory_solver.solve_theory_comparison(
        'Phân tích cơ cấu quy phạm pháp luật: "Chồng không có quyền yêu cầu ly hôn trong trường hợp vợ đang có thai, sinh con hoặc đang nuôi con dưới 12 tháng tuổi" (Khoản 3 Điều 51 Luật Hôn nhân và Gia đình 2014).'
    )
    assert "Tuân thủ pháp luật" in sol_qppl
    assert "Sử dụng pháp luật" not in sol_qppl
    assert citation_guardrail.verify(sol_qppl).status == "PASSED"


def test_statutory_solver_qhpl_corporate_roles_and_theory_comparisons():
    """Đảm bảo phân biệt NLPL/NLHV, Hành vi pháp lý/Sự biến pháp lý, giữ nguyên tên pháp nhân và gán đúng vai trò hai bên trong QHPL."""
    from engine.app.core.guardrail import citation_guardrail
    from engine.app.services.textbook_service import textbook_service

    sol_cap = statutory_solver.solve_theory_comparison(
        "Phân biệt năng lực pháp luật và năng lực hành vi của chủ thể quan hệ pháp luật."
    )
    assert "Bên thứ nhất" not in sol_cap
    assert "NĂNG LỰC PHÁP LUẬT VÀ NĂNG LỰC HÀNH VI" in sol_cap
    assert citation_guardrail.verify(sol_cap).status == "PASSED"

    sol_ev = statutory_solver.solve_theory_comparison(
        "So sánh hành vi pháp lý và sự biến pháp lý trong sự kiện pháp lý. Cho ví dụ minh họa."
    )
    assert "HÀNH VI PHÁP LÝ VÀ SỰ BIẾN PHÁP LÝ" in sol_ev
    assert citation_guardrail.verify(sol_ev).status == "PASSED"

    tb_hits = textbook_service.search_chunks(
        "So sánh hành vi pháp lý và sự biến pháp lý trong sự kiện pháp lý",
        top_k=3,
    )
    assert any("sự kiện pháp lý" in h.section_title.lower() for h in tb_hits)

    sol_labor = statutory_solver.solve_theory_comparison(
        "Công ty Cổ phần Minh Tâm ký hợp đồng lao động thời hạn 24 tháng với chị Lê Thị Hoa (24 tuổi) vị trí kế toán viên với mức lương 12 triệu đồng/tháng. Hãy phân tích cơ cấu quan hệ pháp luật lao động."
    )
    assert "Người sử dụng lao động (Công ty Cổ phần Minh Tâm)" in sol_labor
    assert "Người lao động (Chị Lê Thị Hoa (24 tuổi))" in sol_labor
    assert citation_guardrail.verify(sol_labor).status == "PASSED"

    sol_lease = statutory_solver.solve_theory_comparison(
        "Bà Trần Thị Hoa cho anh Nguyễn Văn An thuê căn nhà ở quận Hải Châu với giá 10 triệu đồng/tháng trong 12 tháng. Hãy phân tích cơ cấu quan hệ pháp luật dân sự."
    )
    assert "bên cho thuê (Bà Trần Thị Hoa)" in sol_lease
    assert "bên thuê (Anh Nguyễn Văn An)" in sol_lease
    assert citation_guardrail.verify(sol_lease).status == "PASSED"


def test_statutory_solver_vppl_victim_protection_and_same_given_name_disambiguation():
    """Đảm bảo nạn nhân trước cụm 'gây thương tích' không bị kết luận oan là người vi phạm, và hai chủ thể trùng tên gọi không bị gộp nhầm."""
    from engine.app.core.guardrail import citation_guardrail

    q = (
        "Anh Nguyễn Hải (30 tuổi) và Anh Trần Hải (28 tuổi) cùng dự tiệc tại Đà Nẵng. "
        "Do mâu thuẫn, Anh Nguyễn Hải dùng gậy đánh Ông Lê Nam gây thương tích 15%. "
        "Sau khi đánh người, anh Hải bỏ chạy. Hãy xác định ai vi phạm pháp luật và phân tích cấu thành."
    )
    sol = statutory_solver.solve_vppl_situation(q)
    assert "Anh Nguyễn Hải CÓ VI PHẠM PHÁP LUẬT" in sol
    assert "Ông Lê Nam CÓ VI PHẠM PHÁP LUẬT" not in sol
    assert "Ông Lê Nam KHÔNG vi phạm pháp luật" in sol
    assert "Anh Trần Hải KHÔNG vi phạm pháp luật" in sol
    assert citation_guardrail.verify(sol).status == "PASSED"


def test_statutory_solver_vppl_omission_modality_and_actor_extraction_across_domains():
    """Kiểm tra triệt tiêu mâu thuẫn dạng thức 'không hành động' và trích xuất đúng chủ thể vi phạm trên toàn bộ nhóm động từ không hành động."""
    from engine.app.core.guardrail import citation_guardrail

    # 1. Tình huống PCCC dùng 'không lắp đặt' (đơn chủ thể & đa chủ thể kèm cán bộ kiểm tra + tên cơ sở)
    q_pccc_single = (
        "Anh Trần Văn Hải (28 tuổi, nhận thức bình thường) là chủ cơ sở kinh doanh tại quận Hải Châu, Đà Nẵng. "
        "Dù đã nhận thông báo yêu cầu trang bị bình chữa cháy theo quy định nhưng vì tiếc chi phí nên anh Hải cố tình không lắp đặt. "
        "Hãy xác định VPPL và phân tích cấu thành 4 mặt."
    )
    sol_pccc_single = statutory_solver.solve_vppl_situation(q_pccc_single)
    assert "Anh Trần Văn Hải CÓ VI PHẠM PHÁP LUẬT" in sol_pccc_single
    assert sol_pccc_single.count("**không hành động**") >= 2
    assert "**hành động**" not in sol_pccc_single
    assert "Về lý trí:" in sol_pccc_single and "Về ý chí:" in sol_pccc_single
    assert citation_guardrail.verify(sol_pccc_single).status == "PASSED"

    q_pccc_multi = (
        "Ông Lê Văn Minh (45 tuổi) là cán bộ kiểm tra và Anh Trần Văn Hải (28 tuổi) là chủ cơ sở Bình Minh tại quận Hải Châu, Đà Nẵng. "
        "Dù Ông Minh đã gửi thông báo yêu cầu trang bị bình chữa cháy nhưng anh Hải cố tình không lắp đặt. "
        "Hãy xác định VPPL và phân tích cấu thành."
    )
    sol_pccc_multi = statutory_solver.solve_vppl_situation(q_pccc_multi)
    assert "Ông Lê Văn Minh KHÔNG vi phạm pháp luật" in sol_pccc_multi
    assert "Chủ cơ sở Bình Minh" not in sol_pccc_multi
    assert "Anh Trần Văn Hải CÓ VI PHẠM PHÁP LUẬT" in sol_pccc_multi
    assert "**không hành động**" in sol_pccc_multi
    assert "**hành động**" not in sol_pccc_multi
    assert citation_guardrail.verify(sol_pccc_multi).status == "PASSED"

    # 2. Họ động từ không hành động đa lĩnh vực: không nộp, không đăng ký, không kê khai, không thực hiện, không cấp dưỡng, không chi trả, trốn đóng, không cứu giúp
    omission_cases = [
        (
            "Ông Lê Văn Minh (50 tuổi) là cán bộ thuế và Anh Trần Văn Hải (28 tuổi) kinh doanh tại quận Thanh Khê, Đà Nẵng. "
            "Dù Ông Minh đã nhắc nhở nhưng Hải vẫn cố tình không nộp thuế đúng hạn. Hỏi Hải có vi phạm không?",
            "Anh Trần Văn Hải CÓ VI PHẠM PHÁP LUẬT",
            "Ông Lê Văn Minh KHÔNG vi phạm pháp luật",
            "nộp thuế",
            "phòng cháy",
        ),
        (
            "Chị Phạm Thu Hà (30 tuổi) mở cửa hàng tại quận Liên Chiểu, Đà Nẵng nhưng cố tình không đăng ký kinh doanh theo quy định. "
            "Hãy xác định VPPL và phân tích cấu thành.",
            "Chị Phạm Thu Hà CÓ VI PHẠM PHÁP LUẬT",
            None,
            "không đăng ký kinh doanh",
            "phòng cháy",
        ),
        (
            "Bà Vũ Thị Lan (40 tuổi) cho thuê trọ tại quận Ngũ Hành Sơn, Đà Nẵng nhưng cố tình không kê khai tạm trú theo quy định. "
            "Hãy xác định VPPL và phân tích cấu thành.",
            "Bà Vũ Thị Lan CÓ VI PHẠM PHÁP LUẬT",
            None,
            "không kê khai",
            "phòng cháy",
        ),
        (
            "Sau khi ly hôn, Chị Nguyễn Thị Lan nuôi con là cháu Minh (7 tuổi). Dù có thu nhập cao nhưng Anh Trần Quốc Bảo (36 tuổi, trú tại quận Cẩm Lệ, Đà Nẵng) "
            "cố tình không cấp dưỡng cho con theo bản án. Hãy xác định VPPL và phân tích cấu thành.",
            "Anh Trần Quốc Bảo CÓ VI PHẠM PHÁP LUẬT",
            "Chị Nguyễn Thị Lan KHÔNG vi phạm pháp luật",
            "Điều 81 Luật Hôn nhân và Gia đình",
            "phòng cháy",
        ),
        (
            "Chị Lê Thị Mai (26 tuổi) làm việc cho Ông Đặng Văn Sơn (45 tuổi, Giám đốc Công ty Minh Tâm tại quận Hải Châu). "
            "Dù chị Mai làm thêm giờ đúng quy định nhưng ông Sơn cố tình không chi trả tiền lương làm thêm giờ. Hãy xác định VPPL và phân tích cấu thành.",
            "Ông Đặng Văn Sơn CÓ VI PHẠM PHÁP LUẬT",
            "Chị Lê Thị Mai KHÔNG vi phạm pháp luật",
            "Điều 98 Bộ luật Lao động",
            "Đối với Giám đốc",
        ),
        (
            "Anh Vũ Văn Tùng (27 tuổi) là công nhân tại xưởng của Ông Hoàng Văn Nam (48 tuổi) ở quận Sơn Trà, Đà Nẵng. "
            "Ông Nam cố tình trốn đóng bảo hiểm xã hội bắt buộc cho công nhân. Hãy xác định VPPL và phân tích cấu thành.",
            "Ông Hoàng Văn Nam CÓ VI PHẠM PHÁP LUẬT",
            "Anh Vũ Văn Tùng KHÔNG vi phạm pháp luật",
            "trốn đóng",
            "phòng cháy",
        ),
        (
            "Anh Nguyễn Văn An (30 tuổi) ký hợp đồng mua bán hàng hóa với Bà Trần Thị Hoa tại quận Hải Châu, Đà Nẵng, "
            "đã nhận tiền đặt cọc nhưng đến hạn cố tình không thực hiện nghĩa vụ bàn giao hàng hóa làm hư hỏng kế hoạch của bà Hoa. Hãy xác định VPPL và phân tích cấu thành.",
            "Anh Nguyễn Văn An CÓ VI PHẠM PHÁP LUẬT",
            "Bà Trần Thị Hoa KHÔNG vi phạm pháp luật",
            "Vi phạm pháp luật dân sự",
            "đập phá",
        ),
        (
            "Anh Lê Văn Tuấn (29 tuổi) đi qua đường vắng tại huyện Hòa Vang thấy Ông Nguyễn Văn K bị tai nạn giao thông nguy kịch tính mạng, "
            "dù có điều kiện nhưng anh Tuấn cố tình bỏ đi không cứu giúp làm ông K tử vong. Hãy xác định VPPL và phân tích cấu thành.",
            "Anh Lê Văn Tuấn CÓ VI PHẠM PHÁP LUẬT",
            "Ông Nguyễn Văn K KHÔNG vi phạm pháp luật",
            "Điều 132 Bộ luật Hình sự",
            "vượt đèn đỏ",
        ),
    ]

    for q_case, must_violate, must_acquit, must_have, must_not_have in omission_cases:
        assert model_registry.detect_archetype(q_case) == "SITUATION_VPPL"
        ans = statutory_solver.solve_vppl_situation(q_case)
        assert "MINH BẠCH HỌC THUẬT" not in ans
        assert must_violate in ans
        if must_acquit:
            assert must_acquit in ans
        assert must_have in ans
        assert must_not_have not in ans
        assert ans.count("**không hành động**") >= 2
        assert "**hành động**" not in ans
        assert "Về lý trí:" in ans and "Về ý chí:" in ans
        g_ver = citation_guardrail.verify(ans)
        assert g_ver.status == "PASSED" and g_ver.unverified_count == 0

    # 3. Chống dương tính giả: câu có 'không thực hiện hành vi vi phạm' và 'có hay không thực hiện' đi kèm hành vi đập phá vẫn phải là 'hành động'
    q_active_trap = (
        "Bà A (50 tuổi) chỉ ở nhà và không thực hiện hành vi vi phạm nào, trong khi Anh C (25 tuổi) tại quận Sơn Trà "
        "dùng gậy đập phá đồ đạc nhà Bà B. Hãy xác định có hay không thực hiện vi phạm pháp luật và phân tích cấu thành."
    )
    sol_trap = statutory_solver.solve_vppl_situation(q_active_trap)
    assert "Bà A KHÔNG vi phạm pháp luật" in sol_trap
    assert "Anh C CÓ VI PHẠM PHÁP LUẬT" in sol_trap
    assert "**hành động**" in sol_trap
    assert "**không hành động**" not in sol_trap
    assert "Điều 178" in sol_trap
    assert citation_guardrail.verify(sol_trap).status == "PASSED"


def test_statutory_solver_vppl_adversarial_omission_harm_concessive_pronouns_titles_and_co_offenders():
    """Kiểm tra phản biện nâng cao: không hành động gây thương tích cố ý, mệnh đề nhượng bộ + đại từ/lược chủ ngữ, chức danh lãnh đạo, lỗi vô ý hành chính và đồng phạm / đa chủ thể vi phạm."""
    from engine.app.core.guardrail import citation_guardrail

    # P1: Không hành động cố ý gián tiếp dẫn đến thương tích không bao giờ bị gán 'dùng vũ lực tấn công ... hành động'
    q_p1 = (
        "Anh Trần Văn Hải (32 tuổi) là kỹ sư phụ trách an toàn tại công trình ở quận Hải Châu, Đà Nẵng. "
        "Dù biết rõ khu vực giếng trời thiếu lan can bảo vệ nhưng vì muốn tiết kiệm chi phí nên anh Hải cố tình không lắp đặt rào chắn, "
        "bỏ mặc hậu quả dẫn đến anh Lê Văn Nam bị ngã gây thương tích 25%. Hãy xác định VPPL và phân tích cấu thành 4 mặt."
    )
    sol_p1 = statutory_solver.solve_vppl_situation(q_p1)
    assert "Anh Lê Văn Nam KHÔNG vi phạm pháp luật" in sol_p1
    assert "Anh Trần Văn Hải CÓ VI PHẠM PHÁP LUẬT" in sol_p1
    assert sol_p1.count("**không hành động**") >= 2
    assert "**hành động**" not in sol_p1
    assert "dùng vũ lực tấn công" not in sol_p1
    assert citation_guardrail.verify(sol_p1).status == "PASSED"

    # P2: Mệnh đề nhượng bộ 'Mặc dù Ông Minh..., anh ấy vẫn cố tình không lắp đặt...' không gán oan cán bộ kiểm tra
    q_p2 = (
        "Ông Lê Văn Minh (45 tuổi) là cán bộ đội PCCC và Anh Trần Văn Hải (28 tuổi) là chủ cơ sở kinh doanh tại quận Hải Châu, Đà Nẵng. "
        "Mặc dù Ông Minh đã kiểm tra và nhắc nhở nhiều lần, anh ấy vẫn cố tình không lắp đặt bình chữa cháy. Hãy xác định VPPL và phân tích cấu thành."
    )
    sol_p2 = statutory_solver.solve_vppl_situation(q_p2)
    assert "Ông Lê Văn Minh KHÔNG vi phạm pháp luật" in sol_p2
    assert "Anh Trần Văn Hải CÓ VI PHẠM PHÁP LUẬT" in sol_p2
    assert "**không hành động**" in sol_p2 and "**hành động**" not in sol_p2
    assert citation_guardrail.verify(sol_p2).status == "PASSED"

    # P3: Tác nhân nằm ở vế nguyên nhân sau động từ không hành động ('... không nộp thuế đúng hạn do anh Hải cố tình chây ỳ')
    q_p3 = (
        "Ông Lê Văn Minh (45 tuổi) là cán bộ thuế tại quận Hải Châu, Đà Nẵng. Anh Trần Văn Hải (30 tuổi) là chủ hộ kinh doanh. "
        "Dù Ông Minh đã gửi thông báo đôn đốc nhưng hộ kinh doanh vẫn không nộp thuế đúng hạn do anh Hải cố tình chây ỳ. Hãy xác định VPPL và phân tích cấu thành."
    )
    sol_p3 = statutory_solver.solve_vppl_situation(q_p3)
    assert "Ông Lê Văn Minh KHÔNG vi phạm pháp luật" in sol_p3
    assert "Anh Trần Văn Hải CÓ VI PHẠM PHÁP LUẬT" in sol_p3
    assert citation_guardrail.verify(sol_p3).status == "PASSED"

    # P4: Lược chủ ngữ bằng hoán dụ cơ sở ('Dù đã ký cam kết với Ông Minh, quán vẫn cố tình không đăng ký kinh doanh')
    q_p4 = (
        "Ông Lê Văn Minh (50 tuổi) là cán bộ phường tại quận Thanh Khê, Đà Nẵng. Anh Trần Văn Hải (28 tuổi) mở quán ăn đêm. "
        "Dù đã ký cam kết với Ông Minh, quán vẫn cố tình không đăng ký kinh doanh theo quy định. Hãy xác định VPPL và phân tích cấu thành."
    )
    sol_p4 = statutory_solver.solve_vppl_situation(q_p4)
    assert "Ông Lê Văn Minh KHÔNG vi phạm pháp luật" in sol_p4
    assert "Anh Trần Văn Hải CÓ VI PHẠM PHÁP LUẬT" in sol_p4
    assert citation_guardrail.verify(sol_p4).status == "PASSED"

    # P5: Chức danh 'Chủ tịch' & 'Kế toán trưởng' + 'không nộp bảo hiểm xã hội bắt buộc'
    q_p5 = (
        "Chủ tịch Phan Văn Hùng (45 tuổi) và Kế toán trưởng Lê Thị Yến (35 tuổi) làm việc tại quận Hải Châu, Đà Nẵng. "
        "Dù bà Yến đã trình hồ sơ nhưng Chủ tịch Phan Văn Hùng cố tình không nộp bảo hiểm xã hội bắt buộc cho người lao động. Hãy xác định VPPL và phân tích cấu thành."
    )
    assert model_registry.detect_archetype(q_p5) == "SITUATION_VPPL"
    sol_p5 = statutory_solver.solve_vppl_situation(q_p5)
    assert "Kế toán trưởng Lê Thị Yến KHÔNG vi phạm pháp luật" in sol_p5
    assert "Chủ tịch Phan Văn Hùng CÓ VI PHẠM PHÁP LUẬT" in sol_p5
    assert "bảo hiểm bắt buộc" in sol_p5
    assert "nộp thuế" not in sol_p5
    assert citation_guardrail.verify(sol_p5).status == "PASSED"

    # P6: Lỗi vô ý do cẩu thả trong vi phạm hành chính không tự mâu thuẫn thành 'nhận thức được nghĩa vụ... nhưng vẫn vi phạm'
    q_p6 = (
        "Anh Trần Văn Hải (28 tuổi, nhận thức bình thường) thuê trọ tại quận Hải Châu, Đà Nẵng. "
        "Do lơ là, cẩu thả quên kiểm tra quy định nên anh Hải không đăng ký tạm trú đúng thời hạn. Hãy xác định VPPL và phân tích cấu thành."
    )
    sol_p6 = statutory_solver.solve_vppl_situation(q_p6)
    assert "vô ý do cẩu thả" in sol_p6.lower()
    assert "nhận thức được nghĩa vụ pháp lý bắt buộc nhưng vẫn vi phạm" not in sol_p6
    assert citation_guardrail.verify(sol_p6).status == "PASSED"

    # P7 & P8: Đồng phạm ('rủ ... cùng') và 2 chủ thể thực hiện 2 hành vi độc lập (hành động + không cứu giúp nạn nhân sau chữ 'thấy')
    q_p7 = (
        "Anh Nguyễn Văn A (25 tuổi) rủ Anh Trần Văn B (26 tuổi) tại quận Hải Châu, Đà Nẵng "
        "cùng mang gậy sắt đập phá xe máy của Ông Lê Văn C trị giá 15 triệu đồng. Hãy xác định VPPL và phân tích cấu thành."
    )
    sol_p7 = statutory_solver.solve_vppl_situation(q_p7)
    assert "Ông Lê Văn C KHÔNG vi phạm pháp luật" in sol_p7
    assert "Anh Nguyễn Văn A CÓ VI PHẠM PHÁP LUẬT" in sol_p7
    assert "Anh Trần Văn B CÓ VI PHẠM PHÁP LUẬT" in sol_p7
    assert citation_guardrail.verify(sol_p7).status == "PASSED"

    q_p8 = (
        "Anh Nguyễn Văn A (25 tuổi) dùng gậy sắt đánh Ông Lê Văn C bị thương nặng nằm bất tỉnh bên đường tại quận Hải Châu, Đà Nẵng rồi bỏ trốn. "
        "Sau đó Anh Trần Văn B (30 tuổi) đi ngang thấy Ông C nguy kịch tính mạng, dù có điều kiện nhưng cố tình bỏ đi không cứu giúp làm Ông C tử vong. "
        "Hãy xác định VPPL và phân tích cấu thành."
    )
    sol_p8 = statutory_solver.solve_vppl_situation(q_p8)
    assert "Ông Lê Văn C KHÔNG vi phạm pháp luật" in sol_p8
    assert "Ông Lê Văn C CÓ VI PHẠM PHÁP LUẬT" not in sol_p8
    assert "Anh Nguyễn Văn A CÓ VI PHẠM PHÁP LUẬT" in sol_p8
    assert "Anh Trần Văn B CÓ VI PHẠM PHÁP LUẬT" in sol_p8
    assert "**hành động**" in sol_p8 and "**không hành động**" in sol_p8
    assert "Điều 132 Bộ luật Hình sự" in sol_p8
    assert citation_guardrail.verify(sol_p8).status == "PASSED"


def test_statutory_solver_true_false_art27_art16_and_extended_applied_thresholds():
    """Đảm bảo Điều 27 BLHS, Điều 16 BLDS và toàn bộ các họ bài tập nhận định Đúng/Sai vận dụng không bị gán cứng SAI."""
    from engine.app.core.guardrail import citation_guardrail

    true_statements = [
        ("Nhận định Đúng hay Sai: Theo Điều 27 Bộ luật Hình sự 2015, thời hiệu truy cứu trách nhiệm hình sự đối với tội phạm ít nghiêm trọng là 05 năm.", "Điều 27"),
        ("Nhận định Đúng hay Sai: Theo Điều 16 Bộ luật Dân sự 2015, năng lực pháp luật dân sự của cá nhân có từ khi người đó sinh ra chứ không phụ thuộc vào việc đã thành niên hay chưa.", "Điều 16"),
        ("Nhận định Đúng hay Sai: Thông tư số 36 do Bộ trưởng ban hành theo thủ tục thông thường quy định hiệu lực thi hành sau 50 ngày kể từ ngày ký ban hành là tuân thủ đúng Luật Ban hành văn bản quy phạm pháp luật 2015.", "Điều 151"),
        ("Nhận định Đúng hay Sai: Công ty huy động anh Vũ Văn Thắng làm thêm 3 giờ vào ngày nghỉ lễ Quốc khánh và trả tiền lương làm thêm giờ bằng 300% đơn giá tiền lương ngày thường là đúng Điều 98 Bộ luật Lao động 2019.", "Điều 98"),
        ("Nhận định Đúng hay Sai: Anh Hồ Văn Minh (đã đủ 22 tuổi, nhận thức bình thường) thực hiện hành vi vi phạm hành chính do lỗi vô ý vẫn thuộc đối tượng bị xử phạt theo Luật Xử lý vi phạm hành chính 2012.", "Điều 5"),
        ("Nhận định Đúng hay Sai: Người để lại khối di sản 5 tỷ đồng lập di chúc cho bạn thân hưởng toàn bộ; người con đẻ 28 tuổi bị bại liệt mất khả năng lao động vẫn được hưởng phần di sản bằng hai phần ba (2/3) suất thừa kế theo pháp luật.", "Điều 644"),
        ("Nhận định Đúng hay Sai: Nếu người thừa kế lập văn bản từ chối nhận di sản nhằm trốn tránh việc thực hiện nghĩa vụ trả khoản nợ 150 triệu đồng đối với chủ nợ thì việc từ chối không được pháp luật chấp nhận.", "Điều 620"),
        ("Nhận định Đúng hay Sai: Khi tranh chấp ranh giới 25 m2 đất ở mà các bên không tự hòa giải được thì việc gửi đơn đến Ủy ban nhân dân cấp xã nơi có đất để tổ chức hòa giải là đúng quy định tại Điều 202 Luật Đất đai 2013.", "Điều 202"),
    ]
    for q_txt, ref_tok in true_statements:
        ans = statutory_solver.solve_true_false(q_txt)
        assert "KẾT LUẬN: ĐÚNG." in ans, f"Expected ĐÚNG. for {q_txt}, got:\n{ans}"
        assert ref_tok in ans
        assert citation_guardrail.verify(ans).status == "PASSED"


