from VietLawAssist_Cloud_V2.backend.exam_plan import plan_exam


def test_explicit_dependencies_are_local_to_question_and_avoid_unrelated_parts():
    text = ("Câu 1. A và B là các bên trong hợp đồng.\n"
            "a) Xác định chủ thể của quan hệ pháp luật.\n"
            "b) Phân biệt pháp luật và đạo đức.\n"
            "c) Dựa vào kết quả ý a, xác định nghĩa vụ.\n"
            "Câu 2. Hãy tính tuổi tròn của Minh.\n"
            "a) Tính tuổi tại ngày xảy ra hành vi.\n"
            "b) Xét Điều 12 đối với từng người.\n"
            "c) Đối chiếu kết luận nếu chuyển hành vi sang năm sau.")
    exam = plan_exam(text)
    assert exam.parts[2].depends_on == ("Câu 1a",)
    assert exam.parts[2].requires_results == ("Câu 1a",)
    assert exam.parts[4].depends_on == ("Câu 2a",)
    assert exam.parts[4].requires_results == ()
    assert exam.parts[5].depends_on == ("Câu 2a", "Câu 2b")
    assert exam.parts[5].requires_results == ()


def test_dependent_numerical_results_and_independent_hypotheses():
    text = ("Tính di sản qua hai lần mở thừa kế.\n"
            "1) Tính di sản của A tại thời điểm A chết.\n"
            "2) Xác định di sản của B có tính phần được hưởng từ lần mở thừa kế thứ nhất.\n"
            "3) Lập bảng tổng hợp số tiền trong cả hai lần.")
    parts = plan_exam(text).parts
    assert parts[1].depends_on == parts[1].requires_results == ("Ý 1",)
    assert parts[2].depends_on == parts[2].requires_results == ("Ý 1", "Ý 2")
    variants = plan_exam("Chia di sản.\na) Giả sử người vợ còn sống.\nb) Giả sử người vợ mất trước.\nc) Giải độc lập giả thiết bố mẹ người chết còn sống.")
    assert all(not p.depends_on for p in variants.parts)


def test_independent_claims_and_top_level_questions_are_not_chained():
    claims = plan_exam("Nhận định đúng hay sai?\na) Hễ có di chúc thì không còn suất theo luật.\nb) Từng người phải có di chúc.\nc) Có thể chia trong cả hai trường hợp.")
    exam = plan_exam("Câu 1. Phân tích các quan hệ pháp luật của An.\nCâu 2. Phân tích quyền và nghĩa vụ của từng người trong quan hệ pháp luật khác.")
    assert not any(p.depends_on for p in (*claims.parts, *exam.parts))


def test_headings_pasted_as_single_paragraph_use_original_offsets():
    text = "Đề thi. Câu 1: Hãy so sánh pháp luật và đạo đức. Câu 2: Tuấn có phải chịu TNHS không?"
    exam = plan_exam(text)
    assert [p.label for p in exam.parts] == ["Câu 1", "Câu 2"]
    assert text[exam.parts[1].start:].startswith("Câu 2:")
    assert "đạo đức" not in exam.parts[1].prompt
    assert plan_exam("Xét quy tắc “Câu 1: Xác định A. Câu 2: Xác định B.”") is None
    assert plan_exam("Hãy xem theo câu 1: một mệnh đề rồi theo câu 2: một mệnh đề.") is None


def test_partial_copied_lists_do_not_turn_law_clauses_into_questions():
    assert plan_exam("Điều 7. Thời hạn là bao lâu? a) Một năm. b) Hai năm.") is None
    pasted = "Chia di sản trong các trường hợp sau: a) A không có di chúc. b) A có di chúc. c) So sánh hai kết quả."
    exam = plan_exam(pasted)
    assert [p.label for p in exam.parts] == ["Ý a", "Ý b", "Ý c"]
    assert "không có" not in exam.parts[1].prompt
    assert exam.parts[-1].depends_on == ("Ý a", "Ý b")
