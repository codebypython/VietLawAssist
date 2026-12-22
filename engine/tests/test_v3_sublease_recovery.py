"""Recovery for single-proposition textbook questions on the consent to sublet."""
from datetime import date

import pytest

from engine.tests.test_v3_chat import body, db, server  # noqa: F401
from VietLawAssist_Cloud_V2.backend import tf_verifier
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

AS_OF = date(2026, 12, 14)
QUERY = "Đúng hay sai: Bên thuê vẫn được cho thuê lại tài sản dù bên cho thuê không đồng ý. Nêu căn cứ."
VARIANT = "Đúng sai: Bên thuê có quyền cho người khác thuê lại ngay, kể cả khi bên cho thuê chưa đồng ý."
CORRECT = (
    "Sai.\n\nĐiều 475 BLDS 2015 quy định bên thuê chỉ có quyền cho thuê lại tài sản "
    "nếu được bên cho thuê đồng ý. Ví dụ, bên cho thuê từ chối thì bên thuê không được tự ý cho thuê lại."
)
UNNUMBERED = CORRECT.replace("Điều 475", "Khoản 1 Điều 475")
OFF_TOPIC = CORRECT + "\n\nKhoản 1 Điều 364 BLDS 2015 phân loại lỗi dân sự."
CONTRADICTORY = CORRECT + "\n\nBên thuê được cho thuê lại ngay dù bên cho thuê không đồng ý."


@pytest.mark.parametrize("question", [QUERY, VARIANT])
def test_only_verified_unnumbered_article_supports_decision(db, question):
    with CorpusStore(db) as store:
        article, = store.exact_article_lookup("BLDS2015", 475)
    decision = tf_verifier.sublease_decision(question, [article], AS_OF)
    assert decision is not None and decision.conclusion is False
    assert decision.required_sources == ((475, None),)
    assert tf_verifier.sublease_decision(question, [], AS_OF) is None
    assert tf_verifier.sublease_decision(question, [article], date(2016, 12, 31)) is None
    for update in (
        {"is_active": False},
        {"source_doc": None},
        {"verification_status": "curated_unverified"},
        {"content": "1. " + article.content},
        {"content": article.content.replace("đồng ý", "phản đối")},
    ):
        assert tf_verifier.sublease_decision(question, [article.model_copy(update=update)], AS_OF) is None


@pytest.mark.parametrize("question", [
    QUERY + " Bên thuê có phải sửa tài sản không?",
    QUERY.replace("cho thuê lại tài sản", "cho thuê lại nhà ở xã hội"),
    QUERY.replace("dù bên cho thuê không đồng ý", "nếu bên cho thuê đồng ý"),
    QUERY.replace("Bên thuê", "Bên mượn"),
    QUERY.replace("Nêu căn cứ.", "Nêu khoản 1 Điều 475 BLDS 2015."),
    "Theo pháp luật, " + QUERY,
    QUERY.replace("Bên thuê", "Theo hợp đồng của Minh, bên thuê"),
])
def test_compound_special_context_and_clause_requests_are_out_of_scope(db, question):
    with CorpusStore(db) as store:
        article, = store.exact_article_lookup("BLDS2015", 475)
    assert tf_verifier.sublease_decision(question, [article], AS_OF) is None


@pytest.mark.parametrize(("question", "draft", "source", "calls"), [
    (QUERY, UNNUMBERED.replace("Sai.", "Đúng hay sai: Sai.", 1), "evidence_rule", 2),
    (VARIANT, UNNUMBERED, "evidence_rule", 2),
    (QUERY, CORRECT, "llm", 1),
    (VARIANT, OFF_TOPIC, "evidence_only", 2),
    (QUERY, CORRECT.replace("Sai.", "Đúng.", 1), "evidence_only", 2),
    (QUERY, UNNUMBERED.replace("Sai.", "Đúng.", 1), "evidence_only", 2),
    (QUERY, CONTRADICTORY.replace("Điều 475", "Khoản 1 Điều 475"), "evidence_only", 2),
    (QUERY, CONTRADICTORY, "evidence_only", 2),
])
def test_never_delivers_rejected_text_or_unverified_clause(server, question, draft, source, calls):
    client, worker = server
    worker.drafts = [draft] * 2
    response = client.post("/api/v1/chat", json=body(
        question, as_of=AS_OF.isoformat(), archetype_mode="TRUE_FALSE",
    ))
    assert response.status_code == 200
    result = response.json()
    assert result["telemetry"]["answer_source"] == source
    assert len(worker.calls) == calls
    if source == "llm":
        assert result["answer"] == CORRECT
    elif source == "evidence_rule":
        assert "Khoản 1" not in result["answer"] and "Điều 364" not in result["answer"]
        assert result["answer"].startswith("**SAI.**")
        assert "bên cho thuê đồng ý" in result["answer"]
        assert "Phản ví dụ" in result["answer"]
        assert result["provenance"]["model_fallback"]
        assert result["provenance"]["verified_parts"]["source_ids"] == ["BLDS2015_D475"]
        assert "llm_repaired" not in str(result["provenance"])
    else:
        assert "Ví dụ" not in result["answer"]


@pytest.mark.parametrize("mixup", [
    "Khoản 1 Điều 499 BLDS 2015 cho phép đòi lại tài sản nếu bên mượn cho người khác mượn lại.",
    "Điều 499 BLDS 2015 là căn cứ để bên cho thuê đòi lại tài sản.",
    "Áp dụng khoản 2 Điều 499 Bộ luật Dân sự cho bên thuê.",
])
def test_sublease_keeps_borrowing_rules_out_of_rental_conclusions(mixup):
    assert tf_verifier.sublease_loan_issue(CORRECT + "\n" + mixup)


@pytest.mark.parametrize("contrast", [
    "Điều 499 BLDS 2015 không áp dụng cho hợp đồng thuê.",
    "Không áp dụng Điều 499 BLDS 2015 cho bên thuê.",
    "Điều 499 BLDS 2015 quy định quyền bên cho mượn, khác với trường hợp thuê.",
    "Bên mượn không phải là bên thuê.",
])
def test_sublease_permits_a_correct_distinction(contrast):
    assert not tf_verifier.sublease_loan_issue(CORRECT + "\n" + contrast)


@pytest.mark.parametrize("valid", [False, True])
def test_wrong_loan_rule_is_never_served_as_a_sublease_answer(server, valid):
    client, worker = server
    bad = CORRECT + "\nKhoản 1 Điều 499 BLDS 2015 cho phép bên cho mượn đòi lại tài sản khi cho mượn lại. Đây là căn cứ cho bên cho thuê."
    worker.drafts = [bad, CORRECT if valid else bad]
    reply = client.post("/api/v1/chat", json=body(QUERY, as_of=AS_OF.isoformat(), archetype_mode="TRUE_FALSE")).json()
    assert "Điều 499" not in reply["answer"] and len(worker.calls) == 2
    assert "mượn" in worker.calls[-1][-1]["content"]
    if valid:
        assert reply["telemetry"]["answer_source"] == "llm_repaired"
        assert reply["answer"] == CORRECT
    else:
        assert reply["telemetry"]["answer_source"] == "evidence_rule"
        assert reply["provenance"]["verified_parts"]["source_ids"] == ["BLDS2015_D475"]
