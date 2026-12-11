"""Validity conditions restrict legal effect, independently of a ban on conduct."""
import pytest

from VietLawAssist_Cloud_V2.backend.qppl_rules import inspect_qppl
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc

from engine.tests.test_cloud_v2_qppl_final_audit import (
    QPPL_132_AUTO, RIGHT_132, corpus, exchange, section_answer,
)

QUERY = "Hãy phân tích cơ cấu quy phạm tại khoản 1 Điều 117 Bộ luật Dân sự 2015."
REFERENCE = "Khoản 1 Điều 117 BLDS 2015"
SHORTFALL = "Cấm chủ thể không có năng lực phù hợp tham gia giao dịch."
OFFICIAL_CONDITION = "Mục đích và nội dung không vi phạm điều cấm của luật, không trái đạo đức xã hội."
VALID_LOGIC = (
    "**Giả định**\n\nCác chủ thể xác lập giao dịch dân sự và đáp ứng năng lực phù hợp, tự nguyện, "
    "mục đích và nội dung không vi phạm điều cấm của luật, không trái đạo đức xã hội.\n\n"
    "**Quy định**\n\nGiao dịch dân sự có hiệu lực khi đáp ứng đủ các điều kiện đã nêu.\n\n"
    f"**Chế tài**\n\nKhoản đang xét không nêu chế tài trực tiếp.\n\n**Căn cứ:** {REFERENCE}."
)
WRONG = section_answer(REFERENCE, "Các chủ thể xác lập giao dịch dân sự.", SHORTFALL,
                       "Khoản đang xét không nêu chế tài trực tiếp.")


@pytest.mark.parametrize("stream", [False, True])
def test_validity_repair_rejects_an_asserted_conduct_ban(corpus, tmp_path, stream):
    visible, saved, calls = exchange(corpus, tmp_path / "validity.db", query=QUERY, mode="AUTO",
                                     stream=stream, replies=(WRONG, VALID_LOGIC))
    assert visible["answer"] == saved["content"] == VALID_LOGIC
    assert calls == 2
    assert visible["telemetry"]["answer_source"] == "llm_repaired"
    [rejected] = visible["telemetry"]["rejected_draft_audits"]
    assert rejected["stage"] == "draft" and "điều kiện có hiệu lực" in rejected["grounding_issue"]


def test_repeated_unsupported_ban_falls_back_to_exact_conditions(corpus, tmp_path):
    visible, saved, calls = exchange(corpus, tmp_path / "fallback.db", query=QUERY,
                                     mode="AUTO", stream=True, replies=(WRONG,))
    assert calls == 2 and visible["answer"] == saved["content"] != WRONG
    assert visible["telemetry"]["answer_source"] == "evidence_rule"
    assert visible["telemetry"]["qppl_evidence_status"] == "validity_conditions"
    assert [r["stage"] for r in visible["telemetry"]["rejected_draft_audits"]] == ["draft", "repair"]
    assert "Giao dịch dân sự có hiệu lực khi có đủ các điều kiện sau đây:" in visible["answer"]
    assert "hoàn toàn tự nguyện" in visible["answer"] and "không vi phạm điều cấm của luật" in visible["answer"]
    assert "Khoản đang xét không nêu chế tài trực tiếp." in visible["answer"]
    assert "Điều 122" not in visible["answer"]


@pytest.mark.parametrize(("query", "reply"), [
    (QUERY, VALID_LOGIC),
    (QUERY, section_answer(REFERENCE, "Khi xác lập giao dịch.", OFFICIAL_CONDITION,
                           "Khoản đang xét không nêu chế tài trực tiếp.")),
    (QUERY, section_answer(REFERENCE, "Khi xác lập giao dịch.",
                           "Không thể diễn giải thành “" + SHORTFALL + "” " + OFFICIAL_CONDITION,
                           "Khoản đang xét không nêu chế tài trực tiếp.")),
    ("Phân tích cơ cấu quy phạm tại khoản 1 Điều 468 BLDS 2015.",
     section_answer("Khoản 1 Điều 468 BLDS 2015", "Khi các bên thỏa thuận lãi suất vay.",
                    "Lãi suất không được vượt quá 20%/năm, trừ trường hợp luật khác có quy định.",
                    "Phần lãi suất vượt giới hạn không có hiệu lực.")),
    (QPPL_132_AUTO, RIGHT_132),
])
def test_other_legal_shapes_do_not_trigger_validity_repair(corpus, tmp_path, query, reply):
    visible, saved, calls = exchange(corpus, tmp_path / "control.db", query=query,
                                     mode="AUTO", stream=True, replies=(reply,))
    assert calls == 1 and visible["answer"] == saved["content"] == reply
    assert visible["telemetry"]["answer_source"] == "llm"

@pytest.mark.parametrize(("point", "expected"), [
    ("Mục đích và nội dung không vi phạm điều cấm của luật.", "validity_conditions"),
    ("Chủ thể không được tham gia giao dịch trái quy định.", "multi_case"),
    ("Chủ thể đủ năng lực. Cấm thực hiện giao dịch trái quy định.", "multi_case"),
])
def test_exact_clause_qualifies_only_for_pure_validity_conditions(point, expected):
    doc = RetrievedDoc(
        doc_id="BLDS2015_D901", doc_type="article", title="Điều 901. Điều khoản giả lập",
        content="Khoản 1. Hợp đồng có hiệu lực khi đáp ứng đủ các điều kiện sau đây:\n"
                f"a) Các bên hoàn toàn tự nguyện;\nb) {point}",
        law_code="BLDS2015", article_number=901, exact_match=True,
    )
    decision = inspect_qppl("Phân tích cơ cấu quy phạm tại khoản 1 Điều 901 BLDS 2015.", [doc])
    assert decision.reason == expected
