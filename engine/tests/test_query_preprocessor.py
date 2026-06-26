"""
VietLawAssist Unified — Tests for Query Preprocessor & Vietnamese OCR Repair (test_query_preprocessor.py)
========================================================================================================
Kiểm thử toàn diện phân hệ tiền xử lý truy vấn pháp lý theo chuẩn TDD:
1. Sửa lỗi OCR dính chữ 'đ' (shifted 'đ').
2. Chuẩn hóa và mở rộng 30+ từ viết tắt chuyên ngành Pháp luật Đại cương.
3. Khử nhiễu điểm số trong câu hỏi đề thi.
4. Bóc tách lượng từ (Quantifier) và cờ phân cực (Polarity Flags) phục vụ câu Đúng/Sai.
5. Tách bài tập đa ý (split_multi_questions) và bảo toàn bài tập tình huống đơn có cốt truyện.
6. Nhớ ngữ cảnh hội thoại đa lượt (Multi-turn Contextualization) với đại từ chỉ định (anaphora).
7. Sinh các biến thể truy vấn (Multi-Query Expansion).
"""

import pytest
from engine.app.core.query_preprocessor import (
    LegalQueryPreprocessor,
    QuantifierPolarityFlags,
    LEGAL_ABBREVIATIONS,
)


def test_ocr_shifted_d_repair():
    """Kiểm tra sửa các lỗi scan/OCR đề thi bị trượt dấu cách quanh chữ 'đ'."""
    cases = [
        ("quânđ ội nhân dân", "quân đội nhân dân"),
        ("quyếtđ ịnh của tòa án", "quyết định của tòa án"),
        ("bộ luật laođ ộng", "bộ luật lao động"),
        ("liên quanđ ến quyền lợi", "liên quan đến quyền lợi"),
        ("giao kết hợpđ ồng", "hợp đồng"),
        ("bắtđ ầu có hiệu lực", "bắt đầu có hiệu lực"),
        ("nhậnđ ược tài sản", "nhận được tài sản"),
        ("tuyệtđ ối tuân thủ", "tuyệt đối tuân thủ"),
        ("tốcđ ộ tối đa", "tốc độ tối đa"),
        ("lãnhđ ạo cơ quan", "lãnh đạo cơ quan"),
        ("QUÂNĐ ỘI", "QUÂN ĐỘI"),
    ]
    for raw, expected_substr in cases:
        fixed = LegalQueryPreprocessor.rewrite_legal_query(raw)
        assert expected_substr.lower() in fixed.lower(), f"Failed on: {raw} -> {fixed}"


def test_legal_abbreviation_expansions():
    """Kiểm tra mở rộng toàn bộ 30+ từ viết tắt chuyên ngành."""
    sample_text = (
        "Phân tích qppl, qhpl và qhxh. Xác định vppl và tnpl theo vbqppl. "
        "Chủ thể có nlplds và nlhvds hay không? Phân biệt tnhs, tnds, vphc, tnkl. "
        "Hành vi thuộc pvcđ hay ttct? Khái niệm bmnn, qlnn, pctnh trong nhà nước xhcn."
    )
    rewritten = LegalQueryPreprocessor.rewrite_legal_query(sample_text)

    expected_expansions = [
        "quy phạm pháp luật",
        "quan hệ pháp luật",
        "quan hệ xã hội",
        "vi phạm pháp luật",
        "trách nhiệm pháp lý",
        "văn bản quy phạm pháp luật",
        "năng lực pháp luật dân sự",
        "năng lực hành vi dân sự",
        "trách nhiệm hình sự",
        "trách nhiệm dân sự",
        "vi phạm hành chính",
        "trách nhiệm kỷ luật",
        "phòng vệ chính đáng",
        "tình thế cấp thiết",
        "bộ máy nhà nước",
        "quản lý nhà nước",
        "phòng chống tham nhũng",
        "xã hội chủ nghĩa",
    ]
    for exp in expected_expansions:
        assert exp in rewritten, f"Expected '{exp}' in rewritten query, got: {rewritten}"


def test_score_noise_cleaning():
    """Kiểm tra làm sạch các điểm số rác '(1,0 điểm)', '(2.0 điểm)', '(0,5 điểm)'."""
    q1 = "Câu 1 (1,0 điểm): Trình bày nguồn gốc của nhà nước."
    clean1 = LegalQueryPreprocessor.rewrite_legal_query(q1)
    assert "(1,0 điểm)" not in clean1
    assert "Trình bày nguồn gốc của nhà nước." in clean1

    q2 = "Nhận định sau đúng hay sai? (2.0 điểm) Giải thích vì sao."
    clean2 = LegalQueryPreprocessor.rewrite_legal_query(q2)
    assert "(2.0 điểm)" not in clean2


def test_quantifier_and_polarity_flags():
    """Kiểm tra bóc tách chi tiết lượng từ và logic phân cực."""
    q_universal = "Mọi hành vi trái pháp luật đều là vi phạm pháp luật đúng hay sai?"
    flags = LegalQueryPreprocessor.extract_quantifier_and_polarity_flags(q_universal)
    assert flags.has_universal_quantifier is True
    assert any(w in flags.matched_quantifiers for w in ["mọi", "đều"])

    q_restrictive = "Chủ thể chỉ chịu trách nhiệm khi có lỗi."
    flags2 = LegalQueryPreprocessor.extract_quantifier_and_polarity_flags(q_restrictive)
    assert flags2.has_restrictive_quantifier is True
    assert "chỉ" in flags2.matched_quantifiers

    q_negation = "Hành vi không trái pháp luật thì không bị áp dụng chế tài."
    flags3 = LegalQueryPreprocessor.extract_quantifier_and_polarity_flags(q_negation)
    assert flags3.has_negation is True
    assert "không" in flags3.matched_quantifiers

    q_possibility = "Trong một số trường hợp, Tòa án có thể miễn trách nhiệm hình sự."
    flags4 = LegalQueryPreprocessor.extract_quantifier_and_polarity_flags(q_possibility)
    assert flags4.has_possibility is True
    assert "có thể" in flags4.matched_quantifiers


def test_split_multi_questions_numbered():
    """Kiểm tra tách câu hỏi đa ý khi có đánh số 'Câu 1', 'Câu 2'."""
    raw = """
    Câu 1: Phân tích 3 bộ phận của quy phạm pháp luật. Cho ví dụ minh họa.
    Câu 2: So sánh tập quán pháp và tiền lệ pháp trong các nguồn của pháp luật.
    """
    sub_questions = LegalQueryPreprocessor.split_multi_questions(raw)
    assert len(sub_questions) == 2
    assert "quy phạm pháp luật" in sub_questions[0]
    assert "tập quán pháp" in sub_questions[1]


def test_split_multi_questions_true_false_section():
    """Kiểm tra đóng gói nhận định trần trụi trong phần Đúng/Sai thành câu hỏi hoàn chỉnh."""
    raw = """
    PHẦN I. NHẬN ĐỊNH ĐÚNG/SAI
    1. Mọi hành vi vi phạm pháp luật đều phải chịu trách nhiệm hình sự.
    2. Người nghiện ma túy là người mất năng lực hành vi dân sự.
    """
    sub_questions = LegalQueryPreprocessor.split_multi_questions(raw)
    assert len(sub_questions) == 2
    for sq in sub_questions:
        assert "Đúng hay Sai" in sq
        assert "Giải thích vì sao" in sq


def test_case_study_narrative_protection():
    """
    Bảo toàn bài tập tình huống: Khi đề bài là câu chuyện nhân vật có nhiều câu hỏi phụ
    (ví dụ: chia thừa kế, hợp đồng), tuyệt đối KHÔNG được cắt rời làm mất ngữ cảnh.
    """
    narrative = """
    Ông Nguyễn Văn A và bà Trần Thị B kết hôn năm 1990, có tài sản chung là 2.4 tỷ đồng.
    Năm 2020, ông A bị bệnh nặng và lập di chúc hợp pháp để lại toàn bộ tài sản cho con trai C.
    Ông A qua đời vào năm 2022. Khi mở di chúc, bà B và con gái D (15 tuổi) không đồng ý.
    1. Hãy xác định di sản thực tế của ông A.
    2. Hãy phân chia di sản thừa kế của ông A theo quy định của pháp luật.
    """
    parts = LegalQueryPreprocessor.split_multi_questions(narrative)
    assert len(parts) == 1, "Case study narrative must NOT be broken into isolated segments!"
    assert "Ông Nguyễn Văn A" in parts[0]
    assert "2.4 tỷ đồng" in parts[0]


def test_conversational_contextualization_anaphora():
    """Kiểm tra ghép ngữ cảnh chủ đề khi phát hiện đại từ hồi chỉ (anaphora)."""
    prev = "Tội cướp giật tài sản theo Điều 171 Bộ luật Hình sự"
    curr = "Vậy hình phạt đối với tội này như thế nào?"
    res = LegalQueryPreprocessor.contextualize_query_with_history(curr, prev)
    assert res["is_contextualized"] is True
    assert "Điều 171" in res["effective_query"]


def test_conversational_contextualization_followup_prompt():
    """Kiểm tra ghép ngữ cảnh khi người dùng gửi câu hỏi nối tiếp tỉnh lược chủ đề."""
    prev = "Phân tích cơ cấu ba bộ phận của quy phạm pháp luật"
    curr = "Cho ví dụ minh họa cụ thể?"
    res = LegalQueryPreprocessor.contextualize_query_with_history(curr, prev)
    assert res["is_contextualized"] is True
    assert "quy phạm pháp luật" in res["effective_query"]


def test_conversational_contextualization_independent_query():
    """Không ghép ngữ cảnh nếu câu hỏi hiện tại là câu hỏi độc lập dài."""
    prev = "Tội trộm cắp tài sản theo Điều 173 BLHS"
    curr = "Hãy phân biệt năng lực pháp luật và năng lực hành vi của cá nhân trong Luật Dân sự?"
    res = LegalQueryPreprocessor.contextualize_query_with_history(curr, prev)
    assert res["is_contextualized"] is False
    assert res["effective_query"] == curr


def test_multi_query_variants_generation():
    """Kiểm tra sinh biến thể truy vấn phục vụ RAG BM25 & Dense retrieval."""
    query = "Nhận định sau đúng hay sai: Người chưa thành niên không phải chịu trách nhiệm hình sự?"
    variants = LegalQueryPreprocessor.generate_multi_query_variants(query)
    assert len(variants) >= 1
    # Ít nhất có biến thể cốt lõi rút gọn
    assert any("chịu trách nhiệm hình sự" in v for v in variants)


def test_generalized_shifted_and_isolated_d_repair():
    """Kiểm tra sửa toàn diện các ca OCR trượt 'đ' mở rộng và chữ 'đ' cô lập."""
    test_cases = [
        ("thờiđ iểm mở thừa kế", "thời điểm"),
        ("mụcđ ích của giao dịch dân sự", "mục đích"),
        ("thayđ ổi nội dung di chúc", "thay đổi"),
        ("đại hội cổđ ông công ty", "cổ đông"),
        ("giaiđ oạn điều tra vụ án", "giai đoạn"),
        ("xungđ ột pháp luật về thẩm quyền", "xung đột"),
        ("khám nghiệm thựcđ ịa hiện trường", "thực địa"),
        ("đặcđ iểm của quy phạm pháp luật", "đặc điểm"),
        ("biện pháp bảođ ảm thực hiện nghĩa vụ", "bảo đảm"),
        ("theo quyết đ ịnh của toà án", "quyết định"),
        ("giao kết hợp đ ồng lao đ ộng", "hợp đồng lao động"),
    ]
    for raw, expected_substr in test_cases:
        fixed = LegalQueryPreprocessor.rewrite_legal_query(raw)
        assert expected_substr.lower() in fixed.lower(), f"Failed on: {raw} -> {fixed}"


def test_extended_legal_abbreviations():
    """Kiểm tra mở rộng các từ viết tắt chuyên ngành quan trọng bổ sung (blds, blhs, blld, tand, ubnd...)."""
    raw = "Theo blds 2015 và blhs 2015, tranh chấp hđlđ do tand giải quyết theo thẩm quyền ubnd và ctn, qh."
    fixed = LegalQueryPreprocessor.rewrite_legal_query(raw)
    assert "bộ luật dân sự 2015" in fixed
    assert "bộ luật hình sự 2015" in fixed
    assert "hợp đồng lao động" in fixed
    assert "tòa án nhân dân" in fixed
    assert "ủy ban nhân dân" in fixed
    assert "chủ tịch nước" in fixed
    assert "quốc hội" in fixed


def test_multi_section_exam_with_case_study_no_bleeding():
    """
    Kiểm tra cấu trúc đề thi đa phân mục (Phần I Đúng/Sai, Phần II Tình huống, Phần III Tự luận):
    - Tách đúng 5 câu hỏi độc lập.
    - Bài tập tình huống ở Phần II KHÔNG bị chảy vào câu Đúng/Sai ở Phần I.
    - Hai câu hỏi con của tình huống KHÔNG bị tách rời khỏi lời dẫn chuyện.
    """
    exam = """
    Phần I. Nhận định Đúng/Sai
    1. Mọi vi phạm pháp luật đều phải chịu trách nhiệm hình sự.
    2. Người tâm thần không có năng lực pháp luật dân sự.

    Phần II. Bài tập tình huống (4 điểm)
    Anh A lái xe máy vượt đèn đỏ đâm vào chị B gây thương tích 25%.
    1. Xác định cấu thành vi phạm pháp luật của anh A.
    2. Anh A phải chịu loại trách nhiệm pháp lý nào?

    Phần III. Tự luận (3 điểm)
    Câu 1: Phân tích các thuộc tính cơ bản của pháp luật.
    Câu 2: So sánh tập quán pháp và tiền lệ pháp.
    """
    parts = LegalQueryPreprocessor.split_multi_questions(exam)
    assert len(parts) == 5, f"Expected 5 separate parts, got {len(parts)}: {parts}"

    # Part 1: Đúng/Sai 1
    assert "Mọi vi phạm pháp luật" in parts[0]
    assert "Đúng hay Sai" in parts[0]

    # Part 2: Đúng/Sai 2 (chỉ chứa câu tâm thần, tuyệt đối không dính anh A lái xe!)
    assert "Người tâm thần không có năng lực pháp luật" in parts[1]
    assert "Anh A lái xe" not in parts[1], "CRITICAL: Case narrative bled into True/False question!"

    # Part 3: Tình huống Phần II (nguyên vẹn cả câu chuyện và 2 câu hỏi con)
    assert "Anh A lái xe máy vượt đèn đỏ" in parts[2]
    assert "1. Xác định cấu thành" in parts[2]
    assert "2. Anh A phải chịu" in parts[2]

    # Part 4 & 5: Tự luận
    assert "thuộc tính cơ bản của pháp luật" in parts[3]
    assert "tập quán pháp và tiền lệ pháp" in parts[4]
