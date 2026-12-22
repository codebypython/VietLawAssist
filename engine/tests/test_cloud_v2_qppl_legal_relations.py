"""Keep statutory conditions, legal effects, and sanctions in their own sections."""

import json
import shutil
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient

from VietLawAssist_Cloud_V2.backend.qppl_rules import (
    civil_grounding_issue,
    inspect_qppl,
    matches_exact_qppl_answer,
    requests_clause_structure_only,
)
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import corpus, exchange


def analyze(clause, *, article=300, number=1, verified=True, comparison=None):
    content = f"Khoản {number}. {clause}"
    evidence = [RetrievedDoc(
        doc_id=f"BLDS2015_D{article}",
        doc_type="article",
        title=f"Điều {article}. Quy định dân sự",
        law_code="BLDS2015",
        article_number=article,
        law_name="BLDS 2015",
        content=content,
        exact_match=True,
        verification_status="verified_official" if verified else "curated_unverified",
        comparison_content=comparison,
    )]
    query = f"Phân tích giả định, quy định và chế tài của khoản {number} Điều {article} BLDS 2015."
    result = inspect_qppl(query, evidence)
    if result.outcome == "answer":
        assert matches_exact_qppl_answer(query, evidence, result.answer)
    return result


def sections(result):
    assert result.outcome == "answer", result
    _, condition, disposition_label, disposition, _, sanction, reference = result.answer.split("\n\n")
    assert disposition_label == "**Quy định**"
    assert "không nêu chế tài trực tiếp" in sanction
    assert reference.startswith("**Căn cứ:**")
    return condition, disposition


GIFT_EFFECT = (
    "Hợp đồng tặng cho động sản có hiệu lực kể từ thời điểm bên được tặng cho nhận tài sản, "
    "trừ trường hợp có thỏa thuận khác."
)
RISK_TRANSFER = (
    "Bên bán chịu rủi ro đối với tài sản trước khi tài sản được giao cho bên mua, "
    "bên mua chịu rủi ro đối với tài sản kể từ thời điểm nhận tài sản, "
    "trừ trường hợp có thoả thuận khác hoặc luật có quy định khác."
)
SELF_COMPENSATION = "Người từ đủ mười tám tuổi trở lên gây thiệt hại thì phải tự bồi thường."
ADULT_DEFINITION = "Người thành niên là người từ đủ mười tám tuổi trở lên."
SILENCE = (
    "Sự im lặng của bên được đề nghị không được coi là chấp nhận đề nghị giao kết hợp đồng, "
    "trừ trường hợp có thỏa thuận hoặc theo thói quen đã được xác lập giữa các bên."
)


@pytest.mark.parametrize(("article", "number", "clause", "conditions", "provisions"), [
    (458, 1, GIFT_EFFECT, ("Hợp đồng tặng cho động sản",), (
        "có hiệu lực kể từ thời điểm bên được tặng cho nhận tài sản", "trừ trường hợp có thỏa thuận khác",
    )),
    (441, 1, RISK_TRANSFER, ("trước khi tài sản được giao", "kể từ thời điểm nhận tài sản"), (
        "Bên bán chịu rủi ro", "bên mua chịu rủi ro", "có thoả thuận khác hoặc luật có quy định khác",
    )),
    (586, 1, SELF_COMPENSATION, ("từ đủ mười tám tuổi trở lên gây thiệt hại",), ("phải tự bồi thường",)),
    (20, 1, ADULT_DEFINITION, ("từ đủ mười tám tuổi trở lên",), ("Người thành niên",)),
    (393, 2, SILENCE, ("Sự im lặng của bên được đề nghị",), (
        "không được coi là chấp nhận", "có thỏa thuận hoặc theo thói quen đã được xác lập giữa các bên",
    )),
])
def test_parts_follow_the_canonical_clause(article, number, clause, conditions, provisions):
    result = analyze(clause, article=article, number=number)
    condition, disposition = sections(result)
    assert all(part.casefold() in condition.casefold() for part in conditions)
    assert all(part.casefold() in disposition.casefold() for part in provisions)
    assert f"Khoản {number} Điều {article} BLDS 2015" in result.answer


@pytest.mark.parametrize(("clause", "conditions", "provisions"), [
    (
        "Quyết định chuyển giao có hiệu lực kể từ ngày ký, trừ trường hợp các bên có thỏa thuận khác.",
        ("Quyết định chuyển giao",), ("kể từ ngày ký", "trừ trường hợp các bên có thỏa thuận khác"),
    ),
    (
        "Đối với hợp đồng thuê tài sản, bên cho thuê chịu rủi ro cho đến khi tài sản được bàn giao; "
        "bên thuê chịu rủi ro kể từ khi nhận tài sản, trừ trường hợp có thỏa thuận khác.",
        ("hợp đồng thuê tài sản", "cho đến khi tài sản được bàn giao", "kể từ khi nhận tài sản"),
        ("bên cho thuê chịu rủi ro", "bên thuê chịu rủi ro", "trừ trường hợp có thỏa thuận khác"),
    ),
    (
        "Cá nhân từ đủ 21 tuổi gây thiệt hại thì người đó phải tự mình bồi thường, "
        "trừ trường hợp luật có quy định khác.",
        ("từ đủ 21 tuổi gây thiệt hại",), ("phải tự mình bồi thường", "trừ trường hợp luật có quy định khác"),
    ),
    (
        "Người giám hộ đủ tuổi là người từ đủ hai mươi mốt tuổi trở lên.",
        ("đủ hai mươi mốt tuổi trở lên",), ("Người giám hộ đủ tuổi",),
    ),
    (
        "Người gây thiệt hại thì phải tự bồi thường, trừ trường hợp có thỏa thuận khác thì làm theo thỏa thuận.",
        ("gây thiệt hại",), ("phải tự bồi thường", "thì làm theo thỏa thuận"),
    ),
    (
        "Chấp nhận đề nghị giao kết hợp đồng là sự trả lời về việc chấp nhận toàn bộ đề nghị.",
        ("sự trả lời",), ("Chấp nhận đề nghị giao kết hợp đồng",),
    ),
])
def test_statutory_shapes_generalize_beyond_the_original_article_numbers(clause, conditions, provisions):
    condition, disposition = sections(analyze(clause))
    assert all(part.casefold() in condition.casefold() for part in conditions)
    assert all(part.casefold() in disposition.casefold() for part in provisions)


@pytest.mark.parametrize("clause", [GIFT_EFFECT, RISK_TRANSFER, ADULT_DEFINITION])
def test_new_shapes_are_not_certified_from_unverified_evidence(clause):
    assert analyze(clause, verified=False).outcome == "clarification"


@pytest.mark.parametrize("clause", [
    "Bên bán chịu rủi ro đối với tài sản trước khi giao hàng, bên mua chịu rủi ro đối với tài sản sau.",
    "Hợp đồng tặng cho động sản có hiệu lực kể từ thời điểm ...",
    "Hợp đồng tặng cho động sản có hiệu lực kể từ thời điểm.",
    "Bên bán chịu rủi ro trước khi giao hàng, bên mua chịu rủi ro kể từ thời điểm.",
    "Việc chuyển giao có hiệu lực kể từ ngày ký, trừ trường hợp người vi phạm bị phạt tiền.",
])
def test_incomplete_or_penal_text_does_not_get_a_no_sanction_answer(clause):
    assert analyze(clause).outcome == "clarification"


@pytest.mark.parametrize("query", [
    "Phân tích cấu trúc quy phạm. Phân biệt điều kiện áp dụng và nghĩa vụ bồi thường.",
    "Tách ba bộ phận của quy phạm. Hãy phân biệt nghĩa vụ bồi thường với điều kiện phát sinh.",
    "Tách ba bộ phận của quy phạm. Phân biệt giả định với hệ quả pháp lý trong chính khoản này.",
    "Tách ba bộ phận của quy phạm. Ai chịu rủi ro ở hai giai đoạn được nêu?",
    "Phân tích cấu trúc quy phạm. Nêu cả ngoại lệ ngay trong phần quy định.",
])
def test_followup_about_the_internal_parts_can_use_the_evidence_answer(query):
    assert requests_clause_structure_only(query)


@pytest.mark.parametrize("query", [
    "Phân tích cấu trúc quy phạm. Phân biệt điều kiện áp dụng và nghĩa vụ bồi thường trong vụ của A.",
    "Phân tích cấu trúc quy phạm. Phân biệt điều kiện áp dụng và nghĩa vụ bồi thường. Áp dụng vào tình huống của B.",
    "Tách ba bộ phận của quy phạm. Ai chịu rủi ro nếu bên mua đánh rơi tài sản?",
])
def test_additional_application_question_still_requires_analysis(query):
    assert not requests_clause_structure_only(query)


@pytest.mark.parametrize(("clause", "false_claim"), [
    (GIFT_EFFECT, "Chế tài là hợp đồng vô hiệu trước khi giao tài sản."),
    (RISK_TRANSFER, "Tuy nhiên bên mua bị phạt tiền nếu nhận tài sản muộn."),
    (SELF_COMPENSATION, "Phải tự bồi thường là một chế tài của khoản này."),
    (ADULT_DEFINITION, "Khoản này quy định mức phạt tiền 500 nghìn đồng đối với người chưa đủ tuổi."),
    (SILENCE, "Không có chế tài trực tiếp nhưng có chế tài ngầm định là sự im lặng."),
])
def test_generated_draft_cannot_add_a_sanction_to_the_exact_clause(clause, false_claim):
    result = analyze(clause)
    sections(result)
    assert civil_grounding_issue(result, result.answer + "\n\n" + false_claim)
    assert civil_grounding_issue(result, result.answer) is None


def test_compensation_obligation_is_not_an_invented_penalty():
    result = analyze(SELF_COMPENSATION)
    sections(result)
    valid = (
        "**Giả định**\nNgười đủ 18 tuổi trở lên gây thiệt hại.\n"
        "**Quy định**\nNgười đó phải tự bồi thường.\n"
        "**Chế tài**\nKhoản này không quy định hình phạt hoặc chế tài riêng."
    )
    assert civil_grounding_issue(result, valid) is None
    mislabeled = valid.replace("Khoản này không quy định hình phạt hoặc chế tài riêng.", "Phải tự bồi thường.")
    assert civil_grounding_issue(result, mislabeled)
    with_denial = valid.replace(
        "Khoản này không quy định hình phạt hoặc chế tài riêng.",
        "Khoản này không quy định hình phạt. Người gây thiệt hại phải tự bồi thường.",
    )
    assert civil_grounding_issue(result, with_denial)




@pytest.mark.parametrize(("clause", "condition_context", "effect"), [
    (
        GIFT_EFFECT,
        "xét thời điểm phát sinh hiệu lực của hợp đồng tặng cho động sản",
        "mốc mặc định trong phạm vi khoản đang xét",
    ),
    (
        RISK_TRANSFER,
        "quan hệ mua bán tài sản giữa bên bán và bên mua",
        "có thoả thuận khác hoặc luật có quy định khác",
    ),
    (
        SELF_COMPENSATION,
        "gây thiệt hại",
        "hệ quả trách nhiệm dân sự của chính người gây thiệt hại khi có căn cứ phát sinh trách nhiệm bồi thường",
    ),
    (
        ADULT_DEFINITION,
        "từ đủ mười tám tuổi trở lên",
        "xác định tư cách người thành niên",
    ),
    (
        "Người chưa thành niên là người chưa đủ mười tám tuổi.",
        "chưa đủ mười tám tuổi",
        "xác định tư cách người chưa thành niên",
    ),
])
def test_analysis_explains_the_scope_and_role_of_the_exact_words(clause, condition_context, effect):
    condition, disposition = sections(analyze(clause))
    assert condition_context in condition.casefold()
    assert effect in disposition.casefold()


def test_timed_effect_keeps_the_default_and_does_not_add_an_unretrieved_exception():
    result = analyze(GIFT_EFFECT, article=458)
    condition, disposition = sections(result)
    assert "thỏa thuận khác" not in condition.casefold()
    assert disposition.startswith(GIFT_EFFECT)
    assert "đăng ký" not in result.answer.casefold()
    assert "khoản 2" not in result.answer.casefold()
    _, unconditional = sections(analyze("Quyết định chuyển giao có hiệu lực kể từ ngày ký."))
    assert "mặc định" not in unconditional.casefold()


def test_liability_rule_does_not_assume_the_condition_names_the_harm_causer():
    condition, disposition = sections(analyze(
        "Người bị thiệt hại do vật của người khác gây ra thì phải tự bồi thường."
    ))
    assert "người bị thiệt hại" in condition.casefold()
    assert "chính người gây thiệt hại" not in disposition.casefold()


def test_api_uses_verified_scope_and_repairs_a_mislabeled_compensation(tmp_path):
    calls = []
    incorrect = (
        "**Giả định**\nNgười đủ 18 tuổi trở lên gây thiệt hại.\n"
        "**Quy định**\nNgười đó phải tự bồi thường.\n"
        "**Chế tài**\nPhải tự bồi thường là một chế tài của khoản này.\n"
        "**Căn cứ:** Khoản 1 Điều 586 BLDS 2015."
    )

    def mock_chat(request):
        calls.append(request)
        payload = {"choices": [{"delta": {"content": incorrect}, "finish_reason": "stop"}]}
        return httpx.Response(200, text=f"data: {json.dumps(payload)}\n\ndata: [DONE]\n\n")

    config = CloudV2Settings(
        corpus_db_path=build_pinned_corpus(tmp_path / "corpus.db"),
        sessions_db_path=tmp_path / "sessions.db",
        load_neural_models=False,
    )
    upstream = CloudLLMClient("http://mock.invalid/v1", "fixture", transport=httpx.MockTransport(mock_chat))
    query = (
        "Phân tích cơ cấu quy phạm pháp luật ở khoản 1 Điều 586 BLDS 2015. "
        "Phân biệt điều kiện phát sinh và nghĩa vụ bồi thường trong chính khoản này."
    )
    with TestClient(create_app(settings=config, llm_client=upstream)) as client:
        for mode, expected_calls in (("AUTO", 0), ("QPPL_STRUCTURE", 2)):
            response = client.post("/api/v1/chat", json={"query": query, "stream": False, "archetype_mode": mode})
            assert response.status_code == 200
            result = response.json()
            telemetry = result["telemetry"]
            assert telemetry["outcome"] == "answer"
            assert telemetry["answer_source"] == "evidence_rule"
            audit = telemetry["guardrail"]
            assert audit["total_citations"] == audit["verified_count"] == 1
            assert audit["citations"][0]["source_verification_status"] == "verified_official"
            assert "Phải tự bồi thường." in result["answer"]
            assert "không nêu chế tài trực tiếp" in result["answer"]
            assert "không thực hiện nghĩa vụ bồi thường" in result["answer"]
            assert "là một chế tài" not in result["answer"]
            assert len(calls) == expected_calls

            if mode == "QPPL_STRUCTURE":
                rejected = telemetry["rejected_draft_audits"]
                assert [record["stage"] for record in rejected] == ["draft", "repair"]
                assert all("không nêu chế tài trực tiếp" in record["grounding_issue"] for record in rejected)


REGISTERED_GIFT = (
    "Khoản 2. Đối với động sản mà luật có quy định đăng ký quyền sở hữu thì hợp đồng tặng cho "
    "có hiệu lực kể từ thời điểm đăng ký."
)


@pytest.mark.parametrize(("clause", "companion", "number"), [
    (GIFT_EFFECT, REGISTERED_GIFT, 2),
    (
        "Hợp đồng thuê động sản có hiệu lực từ ngày bên thuê nhận tài sản, "
        "trừ khi có thỏa thuận khác.",
        "Khoản 3. Động sản phải đăng ký quyền sở hữu thì hợp đồng thuê có hiệu lực từ ngày "
        "đăng ký quyền sở hữu.",
        3,
    ),
])
def test_verified_registration_rule_scopes_the_default_without_merging_two_clauses(clause, companion, number):
    result = analyze(clause, comparison=companion)
    headings = result.answer.split("\n\n")
    assert "động sản mà luật không quy định đăng ký quyền sở hữu" in headings[1]
    assert headings[3].startswith(clause)
    assert "thời điểm đăng ký" not in headings[3]
    assert "không nêu chế tài trực tiếp" in headings[5]
    assert headings[6] == "**Căn cứ:** Khoản 1 Điều 300 BLDS 2015."
    assert headings[7] == "**Đối chiếu**"
    assert f"Khoản {number} Điều 300 BLDS 2015" in headings[8]


@pytest.mark.parametrize("companion", [
    REGISTERED_GIFT.replace("Khoản 2.", "Khoản 1."),
    REGISTERED_GIFT.replace("hợp đồng tặng cho", "hợp đồng mua bán"),
    REGISTERED_GIFT.replace("kể từ thời điểm đăng ký.", "kể từ thời điểm đăng ký..."),
    REGISTERED_GIFT + " Khoản 3. Bên chịu trách nhiệm phải trả phí.",
])
def test_registration_note_requires_a_distinct_complete_companion_for_the_same_transaction(companion):
    result = analyze(GIFT_EFFECT, comparison=companion)
    sections(result)
    assert "đăng ký" not in result.answer and "Đối chiếu" not in result.answer


@pytest.mark.parametrize(("mode", "stream", "expected_calls"), [
    ("AUTO", False, 0),
    ("AUTO", True, 0),
    ("QPPL_STRUCTURE", True, 2),
])
def test_api_cites_verified_registration_scope_without_expanding_the_target_clause(
    corpus, tmp_path, mode, stream, expected_calls,
):
    visible, saved, calls = exchange(
        corpus, tmp_path / "registration.db", mode=mode, stream=stream,
        query="Hãy tách ba bộ phận của quy phạm trong khoản 1 Điều 458 BLDS 2015.",
    )
    answer = visible["answer"]
    assert calls == expected_calls and visible["telemetry"]["answer_source"] == "evidence_rule"
    assert "động sản mà luật không quy định đăng ký quyền sở hữu" in answer
    assert "Khoản 2 Điều 458 BLDS 2015" in answer and "thời điểm đăng ký" in answer
    assert answer == saved["content"]
    audit = visible["telemetry"]["guardrail"]
    assert audit["verified_count"] == audit["total_citations"] == 2
    assert {c["clause_number"] for c in audit["citations"]} == {1, 2}
    assert all(c["source_verification_status"] == "verified_official" for c in audit["citations"])
    [gift_source] = [s for s in visible["provenance"]["statutory_hits"] if s["doc_id"] == "BLDS2015_D458"]
    assert gift_source["content"] == "Khoản 1. " + GIFT_EFFECT


def test_api_keeps_the_primary_rule_when_the_companion_is_not_indexed(corpus, tmp_path):
    reduced = tmp_path / "reduced.db"
    shutil.copyfile(corpus, reduced)
    with sqlite3.connect(reduced) as conn:
        conn.execute("DELETE FROM article_clauses WHERE clause_id = ?", ("BLDS2015_D458_K2",))
    visible, saved, calls = exchange(
        reduced, tmp_path / "missing-companion.db", mode="AUTO",
        query="Tách ba bộ phận của quy phạm tại khoản 1 Điều 458 Bộ luật Dân sự 2015.",
    )
    answer = visible["answer"]
    assert calls == 0 and visible["telemetry"]["answer_source"] == "evidence_rule"
    assert answer == saved["content"]
    assert GIFT_EFFECT in answer
    assert "đăng ký" not in answer and "Khoản 2" not in answer
    audit = visible["telemetry"]["guardrail"]
    assert audit["verified_count"] == audit["total_citations"] == 1


@pytest.mark.parametrize("clause", [
    SELF_COMPENSATION,
    "Cá nhân từ đủ 21 tuổi gây thiệt hại thì người đó phải tự mình bồi thường, "
    "trừ trường hợp luật có quy định khác.",
])
def test_self_compensation_distinguishes_the_trigger_from_failure_to_perform(clause):
    result = analyze(clause)
    condition, disposition = sections(result)
    sanction = result.answer.split("\n\n")[5]
    assert "gây thiệt hại" in condition
    assert "bồi thường" in disposition and "chính người gây thiệt hại" in disposition
    assert "không thực hiện nghĩa vụ bồi thường" in sanction


def test_self_compensation_does_not_certify_a_no_sanction_rule_over_a_separate_consequence():
    result = analyze(
        "Người gây thiệt hại thì phải tự bồi thường. "
        "Nếu không thực hiện nghĩa vụ bồi thường thì phải trả lãi."
    )
    assert result.outcome == "clarification" or "không nêu chế tài trực tiếp" not in result.answer
