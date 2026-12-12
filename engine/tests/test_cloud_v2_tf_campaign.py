"""TRUE_FALSE discrimination, verified scope and application integration."""
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    audit_citations_against_corpus,
    resolve_symbolic_reply,
)
from VietLawAssist_Cloud_V2.backend.tf_verifier import tf_verdict_issue
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


MODE = ArchetypeMode.TRUE_FALSE


@pytest.fixture(scope="module")
def corpus(tmp_path_factory) -> Path:
    return build_pinned_corpus(tmp_path_factory.mktemp("tf-campaign") / "corpus.db")


@pytest.mark.parametrize(("answer", "contradiction"), [
    ('**SAI.**\nDo đó, nhận định rằng "yêu cầu đã kịp thời" là đúng.', True),
    ("**ĐÚNG.**\n\n**Kết luận:** Nhận định trên là sai.", True),
    ("**ĐÚNG.**\n\n**Kết luận**\nSAI.", True),
    ("SAI.\n**ĐÚNG.**\nMột bản giải thích khác.", True),
    ("Nhận định sai. Vì vậy, mệnh đề nêu trên là đúng.", True),
    ("SAI. Nhận định này là đúng vì đã có thỏa thuận trước đó.", True),
    ("SAI. Theo một cách hiểu, nhận định trên là đúng. Cách hiểu đó không phù hợp.", False),
    ('ĐÚNG. Phản ví dụ cho "nhận định này là sai" là trường hợp đã thỏa thuận.', False),
    ("ĐÚNG. Nếu có tình tiết khác thì nhận định trên là sai.", False),
    ("SAI. Đây là việc sử dụng tài sản sai mục đích.", False),
    ("Kết luận: Nhận định này là đúng. Căn cứ là Điều 393.", False),
    ("SAI. Người nêu nhận định “Mệnh đề này đúng.” đã nhầm.", False),
    ("SAI. Trong phản ví dụ, mệnh đề này là đúng với một trường hợp riêng.", False),
])
def test_verdict_checks_only_explicit_claims_about_the_exam_proposition(answer, contradiction):
    assert tf_verdict_issue(answer)[1] is contradiction


@pytest.mark.parametrize(("query", "article", "verdict"), [
    ("Tòa án chỉ được áp dụng thời hiệu trong vụ án dân sự nếu một bên yêu cầu trước khi Tòa án cấp sơ thẩm ra bản án.", 149, "ĐÚNG"),
    ("Khi đã hết thời hiệu khởi kiện vụ án dân sự, Tòa án tự động áp dụng thời hiệu dù không đương sự nào yêu cầu.", 149, "SAI"),
    ("Tòa án không được tự áp dụng thời hiệu trong vụ án dân sự nếu không có yêu cầu của các bên.", 149, "ĐÚNG"),
    ("Dù thời hiệu khởi kiện vụ án dân sự đã hết, chỉ riêng sự kiện đó chưa đủ để Tòa án áp dụng thời hiệu. Phải có yêu cầu của một bên trước khi Tòa án cấp sơ thẩm ra bản án.", 149, "ĐÚNG"),
    ("Im lặng của bên được đề nghị không bao giờ được coi là chấp nhận đề nghị giao kết hợp đồng.", 393, "SAI"),
    ("Trong mọi trường hợp, im lặng của bên được đề nghị đều được xem là chấp nhận đề nghị giao kết hợp đồng.", 393, "SAI"),
    ("Không phải mọi trường hợp im lặng của bên được đề nghị đều được xem là chấp nhận đề nghị giao kết hợp đồng.", 393, "ĐÚNG"),
    ("Không phải mọi trường hợp im lặng đều không được xem là chấp nhận đề nghị giao kết hợp đồng.", 393, "ĐÚNG"),
    ("Im lặng của bên được đề nghị không được coi là chấp nhận giao kết hợp đồng, trừ trường hợp có thỏa thuận hoặc thói quen đã được xác lập giữa các bên.", 393, "ĐÚNG"),
    ("Bên vi phạm nghĩa vụ trong hợp đồng dân sự luôn được miễn trách nhiệm dân sự nếu việc vi phạm do sự kiện bất khả kháng.", 351, "SAI"),
    ("Các bên trong hợp đồng dân sự được phép thỏa thuận hợp pháp rằng bên giao hàng vẫn chịu trách nhiệm dân sự khi giao hàng chậm do sự kiện bất khả kháng.", 351, "ĐÚNG"),
    ("Các bên trong hợp đồng dân sự không được phép thỏa thuận hợp pháp rằng bên giao hàng vẫn chịu trách nhiệm dân sự khi giao hàng chậm do sự kiện bất khả kháng.", 351, "SAI"),
    ("Trong hợp đồng dân sự các bên đã thỏa thuận hợp pháp rằng bên cung cấp vẫn chịu trách nhiệm nếu giao hàng trễ do sự kiện bất khả kháng. Pháp luật dân sự cho phép áp dụng thỏa thuận này.", 351, "ĐÚNG"),
    ("Trong hợp đồng dân sự các bên đã thỏa thuận hợp pháp rằng bên cung cấp vẫn chịu trách nhiệm nếu giao hàng trễ do sự kiện bất khả kháng. Pháp luật dân sự không cho phép áp dụng thỏa thuận này.", 351, "SAI"),
    ("Điều khoản không rõ ràng của hợp đồng theo mẫu thì bên đưa ra hợp đồng phải chịu bất lợi khi giải thích điều khoản đó.", 405, "ĐÚNG"),
    ("Khi điều khoản của hợp đồng theo mẫu không rõ ràng, bên chấp nhận chịu bất lợi khi giải thích vì đã ký.", 405, "SAI"),
])
def test_verified_statutory_conditions_flip_with_polarity(corpus, query, article, verdict):
    question = f"Nhận định đúng hay sai? {query}"
    with CorpusStore(corpus) as store:
        docs = store.exact_article_lookup("BLDS2015", article)
        reply = resolve_symbolic_reply(MODE, question, db_path=corpus, evidence=docs)
    assert reply and reply.source == "symbolic"
    assert reply.answer.startswith(f"**{verdict}.**\n")
    assert f"khoản 2 Điều {article}".lower() in reply.answer.lower()
    assert reply.anchor["citations"] == [f"Khoản 2 Điều {article} BLDS 2015"]
    assert reply.anchor["source_ids"] == [f"BLDS2015_D{article}"]


@pytest.mark.parametrize("query", [
    "Im lặng của bị can trong hợp đồng lời khai được coi là nhận tội.",
    "Im lặng của bên đề nghị luôn được xem là chấp nhận đề nghị giao kết hợp đồng.",
    "Im lặng của bên được đề nghị không được coi là chấp nhận đề nghị giao kết hợp đồng, trừ trường hợp có thỏa thuận và thói quen đã được xác lập giữa các bên.",
    "Tòa án chỉ áp dụng thời hiệu trong vụ án dân sự nếu Viện kiểm sát gửi yêu cầu trước khi Tòa án cấp sơ thẩm ra bản án.",
    "Theo Bộ luật Dân sự 2015, bên vi phạm nghĩa vụ trong hợp đồng dân sự luôn được miễn trách nhiệm dân sự nếu việc vi phạm không phải do một sự kiện bất khả kháng.",
    "Im lặng của bên được đề nghị là chấp nhận hợp đồng lao động trong mọi trường hợp.",
    "Theo BLDS 2005, mọi trường hợp im lặng đều là chấp nhận đề nghị giao kết hợp đồng.",
    "Hợp đồng xác lập năm 2016. Im lặng của bên được đề nghị trong mọi trường hợp được coi là chấp nhận đề nghị giao kết hợp đồng.",
    "Điều 390 BLDS 2015 quy định mọi im lặng đều được coi là chấp nhận đề nghị giao kết hợp đồng.",
    "Tòa án chỉ áp dụng thời hiệu trong vụ án dân sự khi có yêu cầu, đồng thời luôn tự động đình chỉ vụ án.",
    "Tòa án chỉ áp dụng thời hiệu trong vụ án dân sự nếu không bên nào yêu cầu trước khi Tòa án cấp sơ thẩm ra bản án.",
    "Các bên trong hợp đồng dân sự được phép thỏa thuận hợp pháp rằng bên giao vẫn chịu trách nhiệm nếu chậm giao hàng do sự kiện bất khả kháng. Giao dịch này còn có hiệu lực khi vi phạm hình thức.",
    "Bất kỳ trường hợp im lặng của bên được đề nghị đều được coi là chấp nhận đề nghị giao kết hợp đồng. Hợp đồng thương mại có thể vô hiệu.",
    "Khi điều khoản không rõ ràng bên đưa ra hợp đồng theo mẫu có thể yêu cầu Tòa án tuyên hợp đồng vô hiệu. Bên đưa ra hợp đồng phải chịu bất lợi khi giải thích điều khoản đó.",
    "Hai bên thỏa thuận rằng bên giao chậm theo hợp đồng thương mại vẫn chịu trách nhiệm dân sự do sự kiện bất khả kháng.",
    "Bên trong hợp đồng dân sự chậm giao hàng trùng thời điểm bất khả kháng nên không phải chịu trách nhiệm.",
    "Bên trong hợp đồng dân sự có đề xuất thỏa thuận sẽ vẫn chịu trách nhiệm dân sự khi vi phạm nghĩa vụ do bất khả kháng.",
])
def test_outside_scope_falls_through_without_a_symbolic_claim(corpus, query):
    with CorpusStore(corpus) as store:
        articles = [store.exact_article_lookup("BLDS2015", number)[0] for number in (149, 393, 351, 405)]
        reply = resolve_symbolic_reply(MODE, "Đúng hay sai? " + query, db_path=corpus, evidence=articles)
    assert reply is None


def test_verified_article_and_clause_are_required(corpus):
    query = "Đúng hay sai? Mọi im lặng đều được coi là chấp nhận đề nghị giao kết hợp đồng."
    with CorpusStore(corpus) as store:
        good = store.exact_article_lookup("BLDS2015", 393)[0]
        unverified = good.model_copy(update={"verification_status": "curated_unverified"})
        incomplete = good.model_copy(update={"content": "1. Quy định về giao kết hợp đồng."})
    for evidence in ([], [unverified], [incomplete]):
        assert resolve_symbolic_reply(MODE, query, db_path=corpus, evidence=evidence) is None
    assert resolve_symbolic_reply(MODE, query, db_path=corpus, evidence=[good]) is not None


def test_audit_detects_contradiction_even_where_statute_is_unknown(corpus):
    with CorpusStore(corpus) as store:
        result = audit_citations_against_corpus(
            "**SAI.**\nVì vậy, nhận định trên là đúng.", store,
            query="Nhận định đúng hay sai? Pháp luật hình thành vì duy nhất một nguyên nhân.", mode=MODE,
        )
    guard = result["guardrail"]
    assert guard["claim_entailment"] == "CONTRADICTED"
    assert guard["grounding_issue"]



def test_auto_stream_persists_the_supported_verdict(corpus, tmp_path):
    import json

    import httpx
    from fastapi.testclient import TestClient

    from VietLawAssist_Cloud_V2.backend.app import create_app
    from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
    from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
    from VietLawAssist_Cloud_V2.backend.session_store import SessionStore

    posts = []

    def unexpected_llm_post(request: httpx.Request) -> httpx.Response:
        posts.append(request.url.path)
        return httpx.Response(500)

    gateway = CloudLLMClient("http://scripted-gateway/v1", "fixture",
                             transport=httpx.MockTransport(unexpected_llm_post))
    settings = CloudV2Settings(
        corpus_db_path=corpus,
        sessions_db_path=tmp_path / "tf-sessions.db",
        load_neural_models=False,
    )
    query = ("Nhận định đúng hay sai và giải thích. Khi xét một vụ án dân sự, "
             "Tòa án chưa thể áp dụng thời hiệu chỉ do thời hiệu khởi kiện đã hết. "
             "Phải có yêu cầu của ít nhất một bên trước khi Tòa án cấp sơ thẩm ra bản án.")
    session_id = "tf-verified-sse"
    with TestClient(create_app(settings=settings, llm_client=gateway)) as api:
        stream = api.post("/api/v1/chat", json={
            "query": query, "archetype_mode": "AUTO", "stream": True, "session_id": session_id,
        })
        assert stream.status_code == 200
        lines = [line[6:] for line in stream.text.splitlines() if line.startswith("data: ")]
        assert lines[-1] == "[DONE]"
        assert posts == []
        events = {event["type"]: event for line in lines[:-1] if (event := json.loads(line))}
        assert events["telemetry"]["data"]["mode"] == "TRUE_FALSE"
        assert events["telemetry"]["data"]["answer_source"] == "symbolic"
        assert events["answer"]["content"].startswith("**ĐÚNG.**")
        sessions = SessionStore(settings.sessions_db_path)
        try:
            assert sessions.get_session_turns(session_id)[-1]["content"] == events["answer"]["content"]
        finally:
            sessions.close()
