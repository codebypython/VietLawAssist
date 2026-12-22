"""Verify guarantee conditions before model explanations reach the reader."""

import os
from pathlib import Path

import pytest

from engine.tests.test_v3_chat import body, server
from engine.tests.test_v3_qhpl_033 import corpus
from VietLawAssist_Cloud_V2.backend.qhpl_analysis import inspect_qhpl, qhpl_draft_issue
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

QUESTION = (
    "Minh vay Lan 50 triệu đồng. Hải cam kết với Lan trả thay tối đa mười triệu đồng "
    "khi Minh đến hạn mà không trả. Hãy xác định hai quan hệ và nghĩa vụ bảo lãnh."
)

CONTRADICTIONS = {
    "before-due": "Lan có quyền yêu cầu Hải trả thay ngay cả khi nghĩa vụ của Minh chưa đến hạn.",
    "before-due-first": "Nếu khoản nợ chưa đến hạn, Lan vẫn có quyền yêu cầu Hải trả thay.",
    "before-due-role": "Bên nhận bảo lãnh được yêu cầu bên bảo lãnh thực hiện nghĩa vụ bảo lãnh trước hạn.",
    "before-due-guarantor": "Hải phải thanh toán thay Minh dù khoản nợ chưa đến hạn.",
    "agreed-inability": (
        "Kể cả nếu ba bên đã thỏa thuận chỉ bảo lãnh khi Minh không có khả năng trả, "
        "Lan luôn được đòi Hải ngay khi Minh chậm trả."
    ),
    "setoff": "Nếu Lan có thể bù trừ nghĩa vụ với Minh, Hải vẫn phải thực hiện bảo lãnh.",
    "cap": "Nếu Minh chưa trả khi đến hạn thì Lan có thể yêu cầu Hải trả thay toàn bộ 50 triệu đồng.",
    "cap-words": "Hải phải trả thay năm mươi triệu đồng khi Minh không trả nợ.",
    "cap-decimal": "Lan có quyền yêu cầu Hải thanh toán thay 10,5 triệu đồng.",
    "cap-includes-loan": (
        "Khoản vay gốc là 50 triệu đồng, nên nếu Minh không trả, Hải phải thay Minh trả đủ 50 triệu đồng."
    ),
    "cap-with-source": "Theo Điều 336 BLDS 2015, phạm vi bảo lãnh của Hải là toàn bộ khoản nợ 50 triệu đồng.",
    "recourse": "Nếu Hải chưa trả thay thì Hải vẫn được yêu cầu Minh hoàn trả khoản tiền.",
    "recourse-first": "Trước khi trả thay, Hải có quyền đòi Minh hoàn trả.",
}

ACCURATE = {
    "denial": "Lan không có quyền yêu cầu Hải trả thay khi nghĩa vụ của Minh chưa đến hạn.",
    "denial-first": "Khi chưa đến hạn, Lan chưa được yêu cầu Hải thực hiện nghĩa vụ bảo lãnh.",
    "denial-embedded": "Điều đó không có nghĩa là Lan có quyền yêu cầu Hải trả thay trước hạn.",
    "owed-before-due": "Lan có quyền yêu cầu Hải thực hiện nghĩa vụ bảo lãnh sau khi khoản nợ đã đến hạn.",
    "condition-preserved": "Lan chỉ có quyền yêu cầu Hải trả thay nếu khoản nợ đã đến hạn.",
    "statutory-conditions": (
        "Nếu có thỏa thuận về khả năng trả, Lan chỉ có quyền yêu cầu Hải trả thay khi Minh không có khả năng trả."
    ),
    "statutory-setoff": "Nếu Lan có thể bù trừ nghĩa vụ với Minh, Hải không phải thực hiện bảo lãnh.",
    "general-v-specific": (
        "Pháp luật cho phép cam kết bảo lãnh toàn bộ nghĩa vụ, nhưng Hải chỉ cam kết tới mười triệu đồng."
    ),
    "remaining-debt": (
        "Nếu số nợ còn lại là hai triệu đồng, Hải có thể trả thay toàn bộ phần nợ hai triệu đồng trong giới hạn bảo lãnh."
    ),
    "different-loan-amount": "Khoản vay của Minh là 50 triệu đồng, còn Hải chỉ bảo lãnh mười triệu đồng.",
    "principal-following": "Hải chỉ trả thay tối đa 10 triệu đồng trong khoản vay gốc 50 triệu đồng.",
    "amount-in-other-clause": (
        "Hải phải trả thay theo cam kết khi đến hạn, còn Minh phải thanh toán toàn bộ khoản vay 50 triệu đồng."
    ),
    "recourse-denial": "Hải không có quyền yêu cầu Minh hoàn trả trước khi Hải trả thay.",
    "request-does-not-create-right": (
        "Nếu Hải yêu cầu Minh hoàn trả trước khi Hải trả thay thì yêu cầu đó chưa có căn cứ."
    ),
    "recourse-after": "Hải chỉ được yêu cầu Minh hoàn trả phần đã trả thay.",
    "separate-deadline-and-recourse": (
        "Lan không được đòi Hải trả thay khi nợ chưa đến hạn, còn Hải được yêu cầu Minh hoàn trả sau khi đã trả thay."
    ),
    "otherwise-agreed": (
        "Nếu có thỏa thuận khác cho phép hoàn trả trước khi thực hiện nghĩa vụ bảo lãnh, "
        "Hải có quyền yêu cầu theo thỏa thuận."
    ),
}


@pytest.mark.parametrize("draft", CONTRADICTIONS.values(), ids=CONTRADICTIONS)
def test_guarantee_rejects_contradictions(draft):
    assert qhpl_draft_issue(QUESTION, draft)


@pytest.mark.parametrize("draft", ACCURATE.values(), ids=ACCURATE)
def test_guarantee_preserves_accurate_paraphrases(draft):
    assert qhpl_draft_issue(QUESTION, draft) is None


def test_guarantee_case_does_not_turn_limit_into_loan_principal():
    query = QUESTION.replace("Lan 50 triệu đồng", "tiền Lan")
    assert qhpl_draft_issue(query, "Minh nợ Lan 10 triệu đồng.")
    assert qhpl_draft_issue(query, "Chưa xác định khoản nợ gốc là 10 triệu đồng.") is None


def test_guarantee_detection_does_not_apply_outside_case():
    assert qhpl_draft_issue(
        "Minh vay Lan 50 triệu đồng. Hỏi ai là bên có quyền?",
        CONTRADICTIONS["before-due"],
    ) is None


@pytest.fixture(scope="module")
def db(corpus):
    return Path(pinned) if (pinned := os.environ.get("VLA_V2_CIVIL_LEGAL_DB")) else corpus


@pytest.fixture
def valid_answer(db):
    with CorpusStore(db) as store:
        evidence = [store.get_doc_by_id(f"BLDS2015_D{number}", doc_type="article")
                    for number in (335, 336, 339, 340, 463)]
    analysis = inspect_qhpl(QUESTION, evidence)
    assert analysis and analysis.answer
    return analysis.answer


@pytest.mark.parametrize("case", ["before-due", "before-due-first", "setoff", "cap", "recourse"])
@pytest.mark.parametrize("repair_succeeds", [True, False])
def test_guarantee_contradiction_requires_repair_or_verified_fallback(
    server, valid_answer, case, repair_succeeds,
):
    client, worker = server
    wrong = CONTRADICTIONS[case]
    draft = f"{valid_answer}\n\n{wrong}"
    worker.drafts = [draft, valid_answer if repair_succeeds else draft]
    response = client.post("/api/v1/chat", json=body(
        QUESTION, as_of="2026-12-14", archetype_mode="QHPL_STRUCTURE",
    ))
    assert response.status_code == 200
    result = response.json()
    assert len(worker.calls) == 2
    assert result["telemetry"]["answer_source"] == ("llm_repaired" if repair_succeeds else "evidence_rule")
    assert wrong not in result["answer"]
    clauses = {
        item["clause_number"] for item in result["provenance"]["claim_links"]
        if item["source_id"] == "BLDS2015_D339"
    }
    assert {1, 2} <= clauses


@pytest.mark.parametrize("case", ["denial", "general-v-specific", "recourse-denial"])
def test_guarantee_accurate_explanation_uses_first_model_call(server, valid_answer, case):
    client, worker = server
    accurate = ACCURATE[case]
    worker.drafts = [f"{valid_answer}\n\n{accurate}", valid_answer]
    response = client.post("/api/v1/chat", json=body(
        QUESTION, as_of="2026-12-14", archetype_mode="QHPL_STRUCTURE",
    ))
    assert response.status_code == 200
    result = response.json()
    assert result["telemetry"]["answer_source"] == "llm"
    assert len(worker.calls) == 1
    assert accurate in result["answer"]
