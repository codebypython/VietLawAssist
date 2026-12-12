"""Regression and scope tests for the shared concept reference."""

import json
import re
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.study_concepts import (
    answer_study_concept,
    study_concept_context,
    study_concept_sources,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


MODE = ArchetypeMode.GENERAL_THEORY


def test_compare_aligns_the_two_sides_and_follows_asked_order():
    forward = answer_study_concept("So sánh cầm cố tài sản và thế chấp tài sản", MODE)
    reverse = answer_study_concept("Phân biệt thế chấp với cầm cố", MODE)
    assert forward and reverse
    assert "Tiêu chí | Cầm cố tài sản | Thế chấp tài sản" in forward
    assert "Tiêu chí | Thế chấp tài sản | Cầm cố tài sản" in reverse
    for answer in (forward, reverse):
        assert "**Điểm chung**" in answer
        assert "**Ví dụ**" in answer
        assert "Điều 309 BLDS 2015" in answer
        assert "Điều 317 BLDS 2015" in answer


def test_match_alternative_phrase_without_losing_vietnamese_meaning():
    answer = answer_study_concept("Hay phan biet su bien phap ly voi hanh vi phap ly?", MODE)
    assert answer
    assert "Sự biến pháp lý" in answer
    assert "Hành vi pháp lý" in answer
    assert "Chương 4" in answer


def test_fault_pair_on_two_requested_criteria():
    answer = answer_study_concept(
        "So sánh lỗi vô ý vì quá tự tin và lỗi cố ý gián tiếp về lý trí và ý chí.",
        MODE,
    )
    assert answer
    assert "Khoản 1 Điều 11 BLHS 2015" in answer
    assert "Khoản 2 Điều 10 BLHS 2015" in answer
    assert "Thấy trước" in answer
    assert "để mặc" in answer


def test_matching_a_broad_family_is_not_a_comparison():
    assert answer_study_concept("So sánh nghĩa vụ liên đới và cầm cố.", MODE) is None


def test_article_or_concept_explanation_and_boundary():
    answer = answer_study_concept("Giải thích Điều 10 BLDS 2015.", ArchetypeMode.FREE_CHAT)
    assert answer
    assert "để vi phạm nghĩa vụ" in answer
    assert "không bảo vệ một phần hoặc toàn bộ" in answer
    assert "Điều 10 BLDS 2015" in answer
    assert answer_study_concept("Giải thích Điều 10", MODE) is None


def test_concept_explanation_reuses_comparison_source():
    answer = answer_study_concept("Năng lực hành vi dân sự là gì? Cho ví dụ.", MODE)
    assert answer
    assert "bằng hành vi của mình" in answer
    assert "Điều 19 BLDS 2015" in answer
    assert "**Ví dụ**" in answer


def test_context_preserves_pending_case_application():
    question = "So sánh cầm cố với thế chấp trong tình huống M giao tài sản. M có mất quyền sở hữu không?"
    assert answer_study_concept(question, MODE) is None
    context = study_concept_context(question, MODE)
    assert context
    for fragment in ("Cầm cố tài sản", "Thế chấp tài sản", "Điều 309 BLDS 2015", "Điều 317 BLDS 2015"):
        assert fragment in context
    assert "M có mất quyền" not in context


@pytest.mark.parametrize(
    "question",
    [
        "Theo BLDS 2005, phân biệt cầm cố và thế chấp.",
        "So sánh cầm cố và thế chấp theo Bộ luật Dân sự 2005.",
        "So sánh cầm cố và thế chấp tại ngày 31/12/2016.",
        "So sánh cầm cố và thế chấp trong giao dịch ký năm 2015.",
        "So sánh cầm cố và thế chấp theo Luật Đất đai 2024.",
        "Giải thích quyền đối với hình ảnh theo pháp luật Thái Lan.",
        "Giải thích Điều 38 BLDS 2015 về quyền đối với hình ảnh.",
        "Giải thích Điều 10 BLDS 2015 và Điều 143 BLDS 2015.",
    ],
)
def test_explicit_law_and_version_are_respected(question):
    assert answer_study_concept(question, MODE) is None
    assert study_concept_context(question, MODE) is None


def test_supports_the_unamended_criminal_law_comparison_in_a_named_version():
    answer = answer_study_concept(
        "Theo BLHS 2015 đã sửa đổi năm 2017, phân biệt chuẩn bị phạm tội với phạm tội chưa đạt.",
        MODE,
    )
    assert answer
    assert "Điều 14 BLHS 2015" in answer
    assert "Điều 15 BLHS 2015" in answer


@pytest.mark.parametrize("query", [
    "Tại sao mọi người có quyền dân sự?",
    "Bây giờ giúp tôi trả bài phần mà tôi gửi hôm qua.",
    "So sánh thế chấp và cầm cố. Sau đó cho tôi thời hạn đăng ký thế chấp.",
    "Giải thích chấp nhận đề nghị giao kết hợp đồng không quá 15 từ.",
    "Phân biệt quyền đối với hình ảnh và quyền đối với hình ảnh.",
    "So sánh thế chấp và cầm cố và nhà nước đơn nhất.",
])
def test_ambiguous_or_additional_requests_remain_with_the_normal_path(query):
    assert answer_study_concept(query, MODE) is None


def test_never_answers_a_true_false_prompt():
    q = "Giải thích lạm dụng quyền dân sự."
    assert answer_study_concept(q, "TRUE_FALSE") is None
    assert study_concept_context(q, "TRUE_FALSE") is None



def test_pin_lookup_keeps_primary_article_from_each_side_first():
    asked = "So sánh cầm cố và thế chấp."
    refs = study_concept_sources(asked, MODE)
    assert refs[:2] == (("BLDS2015", 309), ("BLDS2015", 317))
    assert len(set(refs)) == len(refs)


def test_explanation_context_is_compatible_with_generic_scope_phrase():
    question = "Trong mua bán, hai bên đăng ký bảo lưu quyền sở hữu theo luật. Hãy giải thích ai chịu rủi ro."
    assert answer_study_concept(question, MODE) is None
    context = study_concept_context(question, MODE)
    assert context and "chịu rủi ro" in context
    assert study_concept_sources(question, MODE)[:3] == (
        ("BLDS2015", 331), ("BLDS2015", 332), ("BLDS2015", 333),
    )


def test_context_bridges_a_separate_share_expression_and_joint_obligation():
    question = "So sánh nếu từng bên trả đúng phần nghĩa vụ của mình với nếu có nghĩa vụ liên đới."
    assert answer_study_concept(question, MODE) is None
    context = study_concept_context(question, MODE)
    assert context and "Nghĩa vụ riêng rẽ" in context and "Nghĩa vụ liên đới" in context
    assert study_concept_sources(question, MODE) == (("BLDS2015", 287), ("BLDS2015", 288))


def test_current_sources_exist_in_the_canonical_build_inputs():
    data = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2" / "data"
    catalog = json.loads((data / "study_concepts.json").read_text(encoding="utf-8"))
    seeds = data / "canonical_2026"
    statute_corpus = json.loads((seeds / "canonical_statutes_2026.json").read_text(encoding="utf-8"))
    curriculum_corpus = json.loads((seeds / "canonical_curriculum_2026.json").read_text(encoding="utf-8"))
    articles = {
        (item["code"], article["article_number"]): article["full_text"]
        for item in statute_corpus["documents"]
        for article in item["articles"]
    }
    textbook_ids = {unit["unit_code"] for unit in curriculum_corpus["units"]}
    for concept in catalog["concepts"]:
        for origin, article, *clause in concept["refs"]:
            source = catalog["sources"][origin]
            if article is None:
                assert source["unit_code"] in textbook_ids
                continue
            text = articles[source["law"], article]
            if clause:
                assert re.search(rf"(?:^|\n){clause[0]}\. ", text)


def test_clause_and_citation_list_scope_are_respected():
    for question in (
        "Giải thích quyền đối với hình ảnh theo Điều 32 khoản 9 BLDS 2015.",
        "Giải thích lạm dụng quyền dân sự theo các Điều 10, 900 BLDS 2015.",
        "So sánh cầm cố và thế chấp theo Bộ luật Dân sự Lào.",
    ):
        assert answer_study_concept(question, MODE) is None
        assert study_concept_context(question, MODE) is None
        assert study_concept_sources(question, MODE) == ()



def test_three_known_concepts_share_the_same_axes():
    answer = answer_study_concept("So sánh thế chấp, ký cược và cầm cố.", MODE)
    assert answer
    rows = [line for line in answer.splitlines() if line.startswith("|")]
    assert rows[0] == "| Tiêu chí | Thế chấp tài sản | Ký cược | Cầm cố tài sản |"
    assert all(len(row.split("|")) == 6 for row in rows)

@pytest.mark.parametrize("question", [
    "So sánh cầm cố và thế chấp tài sản theo BLDS 2015 về việc giao tài sản và quyền sở hữu. Cho ví dụ.",
    "Đối chiếu thế chấp với cầm cố về quyền sở hữu và ai giữ tài sản dựa trên Bộ luật Dân sự năm 2015.",
])
def test_property_comparison_answers_both_requested_ownership_and_possession(question):
    answer = answer_study_concept(question, MODE)
    assert answer
    assert "không làm chuyển quyền sở hữu" in answer
    assert "người thứ ba giữ tài sản" in answer
    assert "không giao tài sản cho bên nhận thế chấp" in answer
    assert "Điều 309 BLDS 2015" in answer and "Điều 317 BLDS 2015" in answer


@pytest.mark.parametrize("question", [
    "Giải thích khái niệm lỗi vô ý vì quá tự tin và cho một ví dụ minh họa theo Bộ luật Hình sự 2015.",
    "Thế nào là lỗi vô ý quá tự tin theo BLHS 2015? Nêu ví dụ ngắn.",
])
def test_explanation_accepts_example_on_either_side_of_legal_basis(question):
    answer = answer_study_concept(question, MODE)
    assert answer
    assert "Khoản 1 Điều 11 BLHS 2015" in answer
    assert "**Ví dụ**" in answer and "đã thấy trước nguy cơ gây thương tích" in answer
    assert "tin bộ phận bảo vệ có thể ngăn thương tích" in answer


def test_hypothetical_interruption_compares_attempt_to_voluntary_withdrawal():
    query = ("Đặt trong BLHS 2015 đã sửa đổi, bổ sung năm 2017, "
             "đối chiếu tự ý nửa chừng chấm dứt việc phạm tội với phạm tội chưa đạt về nguyên nhân dừng lại "
             "và hậu quả pháp lý. Nêu ví dụ ngắn ở mức minh họa, không cần mô tả cách phạm tội.")
    answer = answer_study_concept(query, MODE)
    assert answer
    assert "Tiêu chí | Tự ý nửa chừng chấm dứt việc phạm tội | Phạm tội chưa đạt" in answer
    assert "đã bắt đầu hành vi thuộc mặt khách quan" in answer
    assert "bị ngăn cản trước khi hoàn thành" in answer
    assert "tự dừng hẳn dù vẫn có thể tiếp tục" in answer
    assert "Điều 15 BLHS 2015" in answer and "Điều 16 BLHS 2015" in answer


def test_extra_scenario_instructions_do_not_get_swallowed_by_example_suffix():
    query = ("So sánh bảo lãnh và đặt cọc theo BLDS 2015. Nêu ví dụ ngắn "
             "và giải quyết trường hợp người mua đã trả 5 triệu.")
    assert answer_study_concept(query, MODE) is None
    context = study_concept_context(query, MODE)
    assert context
    assert "Ví dụ giả định" in context
    assert "khoản 2 Điều 335" in context
    assert "5 triệu" not in context


def test_applied_acceptance_question_keeps_example_separate_from_its_facts():
    query = ("Giải thích chấp nhận giao kết hợp đồng khi bên mua đọc đề nghị và không hồi đáp "
             "trong thời hạn nhưng hai bên không có thỏa thuận hoặc thói quen dùng im lặng.")
    assert answer_study_concept(query, MODE) is None
    context = study_concept_context(query, MODE)
    assert context
    assert "chấp nhận toàn bộ nội dung" in context
    assert "Khoản 2 Điều 393 BLDS 2015" in context
    assert "đọc tin hoặc hết hạn" in context
    assert "Ví dụ giả định" in context


def test_state_outline_distinguishes_elected_leadership_from_membership():
    query = ("Theo lý luận về hình thức nhà nước, giải thích vì sao bầu nguyên thủ theo nhiệm kỳ "
             "chưa phân biệt được cấu trúc đơn nhất và cấu trúc liên bang.")
    assert answer_study_concept(query, MODE) is None
    context = study_concept_context(query, MODE)
    assert context
    assert "gợi dấu hiệu của chính thể cộng hòa" in context
    assert "địa vị thành viên được hiến pháp liên bang xác lập" in context
    assert "tự chủ địa phương vẫn có thể có trong nhà nước đơn nhất" in context
    assert "thẩm quyền lập pháp riêng đến đâu" in context


def test_generic_compare_scope_rejects_multiple_independent_law_requests():
    query = ("Phân biệt cầm cố và thế chấp theo BLDS 2015. Cho ví dụ và nêu thêm thời hiệu yêu cầu "
             "tuyên bố giao dịch vô hiệu.")
    assert answer_study_concept(query, MODE) is None
