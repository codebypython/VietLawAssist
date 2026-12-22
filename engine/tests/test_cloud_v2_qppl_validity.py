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


@pytest.mark.parametrize(("heading", "disposition"), [
    ("", "Nghiêm cấm giao dịch dân sự nếu không đáp ứng các điều kiện có hiệu lực."),
    ("### Quy định\n\n", SHORTFALL),
    ("### Quy định\n\n", "Cấm [hành vi] giao dịch dân sự khi thiếu các điều kiện để có hiệu lực."),
])
def test_validity_rejects_direct_transaction_ban_and_repeated_heading(corpus, tmp_path, heading, disposition):
    draft = (
        "### Giả định\n\nCác chủ thể xác lập giao dịch dân sự.\n\n"
        f"{heading}**Quy định (ngầm định): {disposition}**\n\n"
        f"### Chế tài\n\nKhoản này không nêu chế tài trực tiếp.\n\n**Căn cứ:** {REFERENCE}."
    )
    visible, stored, calls = exchange(corpus, tmp_path / "direct-ban.db", query=QUERY,
                                     mode="AUTO", stream=True, replies=(draft, VALID_LOGIC))
    telemetry = visible["telemetry"]
    assert visible["provenance"]["mode"] == "QPPL_STRUCTURE"
    assert telemetry["qppl_evidence_status"] == "validity_conditions"
    assert calls == 2 and telemetry["self_repair_succeeded"]
    assert telemetry["answer_source"] == visible["provenance"]["answer_source"] == "llm_repaired"
    assert visible["answer"] == stored["content"] == VALID_LOGIC
    rejected, = telemetry["rejected_draft_audits"]
    assert rejected["stage"] == "draft" and rejected["verified_count"] == 1
    assert rejected["status"] == "REFERENCE_EXISTS" and "grounding_issue" in rejected


@pytest.mark.parametrize(("query", "reference", "disposition"), [
    (QUERY, REFERENCE, "Không cấm giao dịch dân sự nếu thiếu điều kiện có hiệu lực. "
                       "Cần xem xét hiệu lực của giao dịch."),
    (QUERY, REFERENCE, "Không nên viết: “Cấm giao dịch dân sự khi thiếu các điều kiện có hiệu lực.” "
                       "Quy định này xác định khi nào giao dịch phát sinh hiệu lực."),
    (QUERY, REFERENCE, "Giao dịch chỉ có hiệu lực nếu các bên đủ năng lực, tự nguyện, "
                       "mục đích và nội dung hợp pháp, phù hợp đạo đức xã hội. "
                       "Theo Điều 122 BLDS 2015, thiếu điều kiện dẫn đến vô hiệu, trừ ngoại lệ của Bộ luật."),
    (QUERY.replace("khoản 1", "khoản 2"), "Khoản 2 Điều 117 BLDS 2015",
     "Hình thức là điều kiện có hiệu lực khi luật có quy định."),
    ("Phân tích cơ cấu quy phạm tại khoản 1 Điều 468 BLDS 2015.", "Khoản 1 Điều 468 BLDS 2015",
     "Cấm thỏa thuận lãi suất vượt trần 20%/năm, trừ trường hợp luật khác có quy định."),
])
def test_validity_change_keeps_scoped_and_negated_dispositions(corpus, tmp_path, query, reference, disposition):
    reply = section_answer(reference, "Các chủ thể xác lập giao dịch thuộc phạm vi khoản đang xét.",
                           disposition, "Hậu quả pháp lý áp dụng theo đúng phạm vi điều khoản.")
    visible, stored, calls = exchange(corpus, tmp_path / "validity-scope.db", query=query,
                                     mode="AUTO", stream=True, replies=(reply,))
    assert calls == 1 and visible["answer"] == stored["content"] == reply
    assert visible["telemetry"]["answer_source"] == "llm"
    assert not visible["telemetry"]["self_repair_attempted"]
