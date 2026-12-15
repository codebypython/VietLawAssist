"""Regression coverage for source-grounded civil transaction form assertions."""

import pytest

from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.backend.tf_verifier import civil_test_source_requirements, tf_verdict_issue
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_v3_chat import body, db, server

MODE = ArchetypeMode.TRUE_FALSE
SOURCES = ((119, 1), (119, 2), (117, 2))


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("tf-forms") / "corpus.db")


@pytest.mark.parametrize(("assertion", "expected"), [
    ("Nếu luật không bắt buộc hình thức cụ thể thì giao dịch dân sự có thể được thể hiện bằng lời nói", "ĐÚNG"),
    ("Khi luật không yêu cầu một hình thức nhất định, giao dịch dân sự có thể xác lập bằng lời nói", "ĐÚNG"),
    ("Giao dịch dân sự có thể giao kết bằng miệng nếu pháp luật không quy định hình thức bắt buộc", "ĐÚNG"),
    ("Trong trường hợp pháp luật không quy định hình thức cụ thể, giao dịch dân sự không thể được xác lập bằng lời nói", "SAI"),
    ("Giao dịch dân sự không thể thể hiện bằng lời nói khi luật không đặt ra yêu cầu về hình thức", "SAI"),
    ("Nếu luật không quy định về hình thức thì giao dịch dân sự có thể được thể hiện bằng hành vi cụ thể", "ĐÚNG"),
    ("Giao dịch dân sự có thể xác lập bằng văn bản nếu luật không bắt buộc hình thức cụ thể", "ĐÚNG"),
])
def test_conditional_form_requires_form_and_validity_provisions(corpus, assertion, expected):
    question = f"Đúng hay sai: “{assertion}.” Nêu căn cứ và một ví dụ."
    parsed = parse_legal_query(question, mode=MODE)
    assert civil_test_source_requirements(parsed) == SOURCES
    with CorpusStore(corpus) as store:
        docs = [*store.exact_article_lookup("BLDS2015", 119), *store.exact_article_lookup("BLDS2015", 117)]
    reply = resolve_symbolic_reply(MODE, question, db_path=corpus, evidence=docs)
    assert reply.source == "symbolic"
    assert reply.answer.startswith(f"**{expected}.**")
    assert reply.anchor["verdict"] == expected
    assert "Khoản 1 Điều 119" in reply.answer
    assert "Khoản 2 Điều 117" in reply.answer
    assert "VÍ DỤ" in reply.answer.upper().replace("PHẢN ", "")


@pytest.mark.parametrize("question", [
    "Đúng hay sai: Khi luật quy định hình thức bắt buộc, giao dịch dân sự vẫn có thể được thể hiện bằng lời nói.",
    "Đúng hay sai: Nếu luật không bắt buộc hình thức cụ thể thì giao dịch dân sự bằng lời nói luôn có hiệu lực.",
    "Đúng hay sai: Nếu luật không bắt buộc hình thức cụ thể thì mọi giao dịch dân sự có thể được thể hiện bằng lời nói.",
    "Đúng hay sai: “Nếu luật không bắt buộc hình thức cụ thể thì giao dịch dân sự có thể được thể hiện bằng lời nói.” Đồng thời người 4 tuổi có thể tự xác lập mọi giao dịch.",
    "Theo BLDS 2005, nếu luật không bắt buộc hình thức cụ thể thì giao dịch dân sự có thể được thể hiện bằng lời nói. Đúng hay sai?",
    "Đúng hay sai: “Theo Điều 117 BLHS 2015, nếu luật không bắt buộc hình thức cụ thể thì giao dịch dân sự có thể được thể hiện bằng lời nói.”",
    "Điều 119 quy định: “Nếu luật không bắt buộc hình thức cụ thể thì giao dịch dân sự có thể được thể hiện bằng lời nói.” Đúng hay sai?",
])
def test_form_rule_leaves_other_conditions_and_composite_claims_undecided(question):
    assert civil_test_source_requirements(parse_legal_query(question, mode=MODE)) == ()


def test_form_rule_locks_answer_and_rejects_reversed_verdict(corpus):
    question = "Đúng hay sai: Nếu luật không yêu cầu về hình thức thì giao dịch dân sự có thể thể hiện bằng lời nói."
    with CorpusStore(corpus) as store:
        provided = store.exact_article_lookup("BLDS2015", 119)
        full = [*provided, *store.exact_article_lookup("BLDS2015", 117)]
    incomplete = resolve_symbolic_reply(MODE, question, db_path=corpus, evidence=provided)
    assert incomplete.source == "clarification"
    verified = resolve_symbolic_reply(MODE, question, db_path=corpus, evidence=full)
    wrong = "SAI. Điều 119 BLDS 2015 có liệt kê lời nói là một hình thức của giao dịch dân sự."
    assert review_draft(
        mode=MODE.value, question=question, draft=wrong, reference=verified.answer, anchor=verified.anchor,
    )
    assert review_draft(
        mode=MODE.value, question=question, draft=verified.answer, reference=verified.answer,
        anchor=verified.anchor,
    ) is None


@pytest.mark.parametrize(("following", "conflict"), [
    ("Vì vậy, phát biểu trên là sai.", True),
    ("Do đó, câu nói “giao dịch có thể thể hiện bằng lời nói” là sai.", True),
    ("Tóm lại, đánh giá trên là đúng.", False),
    ("Nếu luật yêu cầu công chứng thì phát biểu trên là sai.", False),
    ("Trong phản ví dụ, câu nói “đã lập bằng văn bản” là sai.", False),
])
def test_scoped_final_labels(following, conflict):
    assert tf_verdict_issue("ĐÚNG.\n\n" + following)[1] is conflict


@pytest.mark.parametrize("repair_succeeds", [True, False])
def test_api_routes_conditional_form_to_the_writer_and_releases_only_verified_verdict(db, server, repair_succeeds):
    client, worker = server
    question = (
        "Đúng hay sai: “Nếu pháp luật không yêu cầu một hình thức nhất định thì "
        "giao dịch dân sự có thể được thể hiện bằng lời nói.” Nêu căn cứ và một ví dụ."
    )
    with CorpusStore(db) as store:
        evidence = [*store.exact_article_lookup("BLDS2015", 119), *store.exact_article_lookup("BLDS2015", 117)]
    right = resolve_symbolic_reply(MODE, question, db_path=db, evidence=evidence).answer
    wrong = (
        "SAI. Theo khoản 1 Điều 119 BLDS 2015, giao dịch có thể được thể hiện bằng lời nói. "
        "Theo khoản 2 Điều 119 BLDS 2015 và khoản 2 Điều 117 BLDS 2015, các bên phải tuân thủ hình thức "
        "khi luật có quy định. Do đó, nhận định trên là sai."
    )
    worker.drafts = [wrong, right if repair_succeeds else wrong]
    received = client.post("/api/v1/chat", json=body(question, as_of="2026-12-14", archetype_mode=MODE.value))
    assert received.status_code == 200
    packet = received.json()
    assert packet["answer"].startswith("**ĐÚNG.**")
    assert wrong not in packet["answer"]
    telemetry = packet["telemetry"]
    assert telemetry["model_attempted"] and len(worker.calls) == 2
    assert telemetry["repaired"] is repair_succeeds
    assert telemetry["model_fallback"] is not repair_succeeds
    assert "ĐÚNG" in str(worker.calls[0])
