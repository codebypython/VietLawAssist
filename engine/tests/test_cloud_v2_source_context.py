"""Open development probes for grounding in the passages supplied to a draft."""
import json

import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.quotation_check import source_context_issue
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("source-context") / "corpus.db")


OBJECT_QUERY = "Giải thích quy định về đối tượng của nghĩa vụ theo Điều 276 BLDS 2015."
OBJECT_RIGHT = "Theo khoản 2 Điều 276 BLDS 2015, đối tượng của nghĩa vụ phải được xác định."
OBJECT_WRONG = OBJECT_RIGHT.replace("phải được", "không cần được")

GUARANTEE_QUERY = (
    "Đúng hay sai? Bên bảo lãnh có thể cam kết bảo lãnh một phần nghĩa vụ "
    "theo khoản 1 Điều 336 BLDS 2015."
)
GUARANTEE_RULE = (
    "Theo khoản 1 Điều 336 BLDS 2015, bên bảo lãnh có thể cam kết bảo lãnh "
    "một phần hoặc toàn bộ nghĩa vụ cho bên được bảo lãnh."
)
GUARANTEE_RIGHT = "Đúng.\n\n" + GUARANTEE_RULE
GUARANTEE_WRONG = GUARANTEE_RIGHT.replace("có thể", "không thể")

RISK_QUERY = (
    "So sánh thời điểm chuyển rủi ro theo Điều 441 BLDS 2015 "
    "với chi phí vận chuyển theo Điều 442 BLDS 2015."
)
RISK_RULE = (
    "Điều 441 BLDS 2015 quy định rằng bên bán chịu rủi ro đối với tài sản trước khi tài sản "
    "được giao cho bên mua, bên mua chịu rủi ro đối với tài sản kể từ thời điểm nhận tài sản, "
    "trừ trường hợp có thoả thuận khác hoặc luật có quy định khác."
)
COST_RULE = (
    "Theo khoản 1 Điều 442 BLDS 2015, chi phí vận chuyển và chi phí liên quan đến việc "
    "chuyển quyền sở hữu do các bên thỏa thuận, trừ trường hợp pháp luật có quy định khác."
)
RISK_WRONG = RISK_RULE.replace("Điều 441", "Điều 442")
RISK_CLAUSE_WRONG = "Khoản 2 " + RISK_RULE[0].lower() + RISK_RULE[1:]
RISK_RIGHT = RISK_RULE + "\n\n" + COST_RULE


@pytest.mark.parametrize("query,wrong,right,mode", [
    (OBJECT_QUERY, OBJECT_WRONG, OBJECT_RIGHT, "GENERAL_THEORY"),
    (GUARANTEE_QUERY, GUARANTEE_WRONG, GUARANTEE_RIGHT, "TRUE_FALSE"),
    (RISK_QUERY, RISK_WRONG, RISK_RIGHT, "GENERAL_THEORY"),
    (RISK_QUERY, RISK_CLAUSE_WRONG, RISK_RIGHT, "GENERAL_THEORY"),
])
def test_existing_reference_with_false_attribution_is_repaired_in_sse_and_history(
    corpus, tmp_path, query, wrong, right, mode,
):
    visible, stored, calls = exchange(
        corpus, tmp_path / "context.db", query=query, mode="AUTO", stream=True, replies=(wrong, right),
    )
    telemetry = visible["telemetry"]
    assert telemetry["mode"] == mode
    assert calls == 2, (telemetry["answer_source"], visible["answer"])
    assert telemetry["answer_source"] == telemetry["final_provenance"]["answer_source"] == "llm_repaired"
    assert telemetry["self_repair_succeeded"]
    assert visible["answer"] == stored["content"] == right
    assert wrong not in visible["answer"]
    assert telemetry["guardrail"]["total_citations"] == telemetry["guardrail"]["verified_count"]
    assert "grounding_issue" not in telemetry["guardrail"]
    assert telemetry["guardrail"] == json.loads(stored["telemetry_json"])["guardrail"]
    assert telemetry["final_provenance"] == json.loads(stored["provenance_json"])


def test_unrepaired_source_contradiction_is_not_delivered(corpus, tmp_path):
    visible, stored, calls = exchange(
        corpus, tmp_path / "context.db", query=OBJECT_QUERY, mode="AUTO", stream=True,
        replies=(OBJECT_WRONG,),
    )
    assert calls == 2
    assert visible["telemetry"]["answer_source"] == "evidence_only"
    assert visible["telemetry"]["outcome"] == "fallback"
    assert OBJECT_WRONG not in visible["answer"]
    guardrail = visible["telemetry"]["guardrail"]
    assert guardrail["total_citations"] == guardrail["verified_count"] == 1
    assert "khoản 2 Điều 276" in guardrail["grounding_issue"]
    assert guardrail == json.loads(stored["telemetry_json"])["guardrail"]


@pytest.mark.parametrize("query,reply", [
    (OBJECT_QUERY, OBJECT_RIGHT),
    (GUARANTEE_QUERY, GUARANTEE_RIGHT),
    (RISK_QUERY, RISK_RIGHT),
    (
        OBJECT_QUERY,
        f"Phản ví dụ:\n\n{OBJECT_WRONG}\n\n{OBJECT_RIGHT}",
    ),
    (
        OBJECT_QUERY,
        f"Nhận định trong đề: “{OBJECT_WRONG}” là sai.\n\n{OBJECT_RIGHT}",
    ),
    (
        OBJECT_QUERY,
        f"{OBJECT_WRONG} Nhận định này không đúng.\n\n{OBJECT_RIGHT}",
    ),
    (
        RISK_QUERY,
        RISK_RIGHT + "\n\nVí dụ: nếu hợp đồng có thỏa thuận khác, thời điểm chịu rủi ro có thể thay đổi.",
    ),
    (
        RISK_QUERY,
        "Theo khoản 2 Điều 441 BLDS 2015, nếu tài sản phải đăng ký quyền sở hữu "
        "thì việc bàn giao chưa đương nhiên chuyển rủi ro sang bên mua.\n\n" + COST_RULE,
    ),
])
def test_correct_rules_examples_exceptions_and_rebuttals_do_not_trigger_repair(
    corpus, tmp_path, query, reply,
):
    visible, stored, calls = exchange(
        corpus, tmp_path / "context.db", query=query, mode="AUTO", stream=True, replies=(reply,),
    )
    assert calls == 1
    assert visible["telemetry"]["answer_source"] == "llm"
    assert visible["answer"] == stored["content"] == reply
    assert "grounding_issue" not in visible["telemetry"]["guardrail"]

def test_named_scope_must_have_complete_unambiguous_evidence():
    clause = "2. Đối tượng của nghĩa vụ phải được xác định."
    incomplete = source_article(276, clause + " […]")
    duplicate_law = source_article(276, clause, "BLHS2015")
    complete = source_article(276, clause)
    unspecified = OBJECT_WRONG.replace(" BLDS 2015", "")

    assert source_context_issue(OBJECT_WRONG, [incomplete]) is None
    assert source_context_issue(unspecified, [complete, duplicate_law]) is None
    assert source_context_issue(OBJECT_WRONG, [complete, duplicate_law])


def test_reversed_text_is_not_ground_for_repair_when_cited_scope_already_contains_it():
    source = source_article(336, "1. " + GUARANTEE_RULE.split(", ", 1)[1])
    wrong_scope = source_article(276, "1. " + GUARANTEE_RULE.split(", ", 1)[1])
    repeated_rule = GUARANTEE_RULE.replace(
        "Theo khoản 1 Điều 336 BLDS 2015,", "Khoản 1 Điều 276 BLDS 2015 quy định rằng"
    )

    assert source_context_issue(repeated_rule, [source, wrong_scope]) is None


def test_cited_clause_can_incorporate_a_sibling_clause_by_reference():
    provision = source_article(
        441,
        "1. " + RISK_RULE.split("quy định rằng ", 1)[1] + "\n"
        "2. Thời điểm chịu rủi ro đối với tài sản được áp dụng theo khoản 1 Điều này.",
    )

    assert source_context_issue(RISK_CLAUSE_WRONG, [provision]) is None


def test_completeness_check_uses_the_condition_and_exception_with_the_predicate():
    sentence = (
        "2. Nghĩa vụ bảo lãnh bao gồm cả tiền lãi trên nợ gốc, tiền phạt, tiền bồi thường thiệt "
        "hại, lãi trên số tiền chậm trả, trừ trường hợp có thoả thuận khác."
    )
    scope = source_article(336, sentence)
    entire_negated = "Theo khoản 2 Điều 336 BLDS 2015, " + sentence[3:].replace(
        "Nghĩa vụ bảo lãnh bao gồm", "nghĩa vụ bảo lãnh không bao gồm"
    )
    conditional = (
        "Theo khoản 2 Điều 336 BLDS 2015, nếu có thoả thuận khác, nghĩa vụ bảo lãnh "
        "không bao gồm phần tiền lãi trên nợ gốc theo thoả thuận đó."
    )

    assert source_context_issue(entire_negated, [scope])
    assert source_context_issue(conditional, [scope]) is None


def source_article(number, content, law_code="BLDS2015"):
    return RetrievedDoc(
        doc_id=f"{law_code}_D{number}",
        doc_type="article",
        title=f"Điều {number}",
        law_code=law_code,
        article_number=number,
        content=content,
    )


def test_quoted_citation_label_rejects_wrong_existing_article_and_persists_repair(corpus, tmp_path):
    query = "So sánh bảo lãnh theo Điều 335 và phạm vi bảo lãnh theo Điều 336 BLDS 2015."
    rule = GUARANTEE_RULE.split(", ", 1)[1].capitalize()
    right = f'**BLDS2015, Điều 336:** “{rule}”'
    wrong = right.replace("Điều 336", "Điều 335")
    visible, stored, calls = exchange(
        corpus, tmp_path / "quote-label.db", query=query, mode="AUTO", stream=True, replies=(wrong, right),
    )
    telemetry = visible["telemetry"]
    assert calls == 2
    assert telemetry["answer_source"] == "llm_repaired"
    assert telemetry["self_repair_succeeded"]
    assert visible["answer"] == stored["content"] == right
    assert wrong not in visible["answer"]
    assert telemetry["guardrail"]["total_citations"] == telemetry["guardrail"]["verified_count"] == 1
    assert telemetry["guardrail"] == json.loads(stored["telemetry_json"])["guardrail"]
