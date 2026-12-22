"""Keep direct QPPL delivery within the structure the source supports."""
from __future__ import annotations

import pytest

from engine.tests.test_cloud_v2_qppl_final_audit import corpus, exchange
from VietLawAssist_Cloud_V2.backend.qppl_clause_structure import split_statutory_clause
from VietLawAssist_Cloud_V2.backend.qppl_rules import inspect_qppl, requests_clause_structure_only
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


PENAL_QUERY = "Tách giả định, quy định và chế tài theo khoản 1 Điều 260 Bộ luật Hình sự 2015."
PENAL_CLAUSE = (
    "Khoản 1. Người nào tham gia giao thông đường bộ mà vi phạm quy định về an toàn giao thông đường bộ "
    "gây thiệt hại cho người khác thuộc một trong các trường hợp sau đây, thì bị phạt tiền từ "
    "30.000.000 đồng đến 100.000.000 đồng, phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ "
    "01 năm đến 05 năm:\n"
    "a) Làm chết người;\n"
    "b) Gây thương tích hoặc gây tổn hại cho sức khỏe của 01 người mà tỷ lệ tổn thương cơ thể 61% trở lên;\n"
    "c) Gây thương tích hoặc gây tổn hại cho sức khỏe của 02 người trở lên mà tổng tỷ lệ tổn thương cơ thể "
    "của những người này từ 61% đến 121%;\n"
    "d) Gây thiệt hại về tài sản từ 100.000.000 đồng đến dưới 500.000.000 đồng."
)
AGE_QUESTION = "Rồi cho biết Linh mới mười bốn tuổi có chịu trách nhiệm hình sự không."
LIMITATION_TEXT = (
    "Thời hiệu khởi kiện để yêu cầu Tòa án giải quyết tranh chấp hợp đồng là 03 năm, "
    "kể từ ngày người có quyền yêu cầu biết hoặc phải biết quyền và lợi ích hợp pháp của mình bị xâm phạm."
)


def test_time_limit_does_not_split_the_relative_clause_as_an_operative_verb():
    rule = split_statutory_clause(LIMITATION_TEXT, "BLDS2015")
    assert rule is not None
    assert rule.condition == "Khi yêu cầu Tòa án giải quyết tranh chấp hợp đồng."
    assert rule.disposition == LIMITATION_TEXT
    assert "không nêu chế tài trực tiếp" in rule.sanction


@pytest.mark.parametrize("extra", [
    AGE_QUESTION,
    "Vậy Minh có phải chịu trách nhiệm hình sự không?",
    "Và cho biết người lái xe bị xử phạt thế nào?",
    "Linh chỉ mới 14 tuổi thì sao?",
    "Rồi xác định Nam bị phạt mấy năm.",
])
def test_application_questions_are_outside_the_structure_only_scope(extra):
    assert requests_clause_structure_only(PENAL_QUERY)
    assert not requests_clause_structure_only(f"{PENAL_QUERY} {extra}")


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(("mode", "expected_calls"), [("AUTO", 0), ("QPPL_STRUCTURE", 2)])
def test_self_contained_alternatives_skip_model_only_in_auto(corpus, tmp_path, stream, mode, expected_calls):
    visible, saved, calls = exchange(
        corpus, tmp_path / "qppl.db", mode=mode, query=PENAL_QUERY, stream=stream,
    )
    answer = visible["answer"]
    assert calls == expected_calls
    assert visible["telemetry"]["answer_source"] == "evidence_rule"
    assert answer == saved["content"]
    assert "61% đến 121%" in answer and "dưới 500.000.000 đồng" in answer
    assert "Quy định (ngầm định)" in answer
    assert "30.000.000 đồng đến 100.000.000 đồng" in answer
    assert "cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 01 năm đến 05 năm" in answer
    audit = visible["telemetry"]["guardrail"]
    assert audit["verified_count"] == audit["total_citations"] == 1
    assert audit["audit_target"] == "final_answer"


@pytest.mark.parametrize("mode", ["AUTO", "QPPL_STRUCTURE"])
def test_bad_drafts_cannot_fall_back_to_a_partial_structure_answer(corpus, tmp_path, mode):
    visible, _, calls = exchange(
        corpus, tmp_path / "mixed.db", mode=mode, query=f"{PENAL_QUERY} {AGE_QUESTION}",
    )
    assert calls == 2
    assert visible["telemetry"]["outcome"] != "answer"
    assert visible["telemetry"]["answer_source"] == "evidence_only"
    assert "Chưa kiểm chứng được câu trả lời đầy đủ." in visible["answer"]


@pytest.mark.parametrize(("status", "content", "expected"), [
    ("verified_official", PENAL_CLAUSE, True),
    ("curated_unverified", PENAL_CLAUSE, False),
    ("verified_official", PENAL_CLAUSE.removesuffix(".") + " theo quy định tại điểm a khoản 2 Điều này.", False),
    ("verified_official", PENAL_CLAUSE.replace("01 năm đến 05 năm:", "01 năm:"), False),
])
def test_direct_penalty_requires_verified_text_and_a_self_contained_schedule(status, content, expected):
    article = RetrievedDoc(
        doc_id="BLHS2015_D260", doc_type="article", title="Vi phạm quy định về tham gia giao thông đường bộ",
        law_code="BLHS2015", article_number=260, exact_match=True, verification_status=status,
        content=content,
    )
    assert inspect_qppl(PENAL_QUERY, [article]).self_contained_penalty is expected
