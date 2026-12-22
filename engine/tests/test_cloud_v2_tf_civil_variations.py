"""Civil TRUE_FALSE decisions on capacity, deposit and reward."""
import json

import pytest
from fastapi.testclient import TestClient

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import fixture_provider
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.tf_verifier import (
    civil_test_source_requirements,
    verified_civil_test,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("tf-variations") / "corpus.db")


@pytest.fixture(scope="module")
def sources(corpus):
    with CorpusStore(corpus) as store:
        return {
            article: store.exact_article_lookup("BLDS2015", article)[0]
            for article in (16, 17, 21, 328, 457, 570, 572)
        }


def assess(question, evidence):
    return verified_civil_test(parse_legal_query(question, mode=ArchetypeMode.TRUE_FALSE), evidence)


CAPACITY = (
    "Bé Linh 4 tuổi. Nhận định đúng hay sai? "
    "Vì còn nhỏ nên Linh chưa có năng lực pháp luật dân sự và không thể nhận tặng cho tài sản riêng."
)
DEPOSIT = (
    "Đúng hay sai? Để bảo đảm ký hợp đồng thuê phòng, Quỳnh đã đặt cọc hợp pháp 2,5 triệu đồng cho Tuấn. "
    "Tuấn tự từ chối ký hợp đồng, không có thỏa thuận khác và không có trở ngại khách quan. "
    "Tuấn chỉ phải hoàn lại 2,5 triệu đồng."
)
REWARD = (
    "Đúng hay sai theo BLDS 2015? Ba người thực hiện độc lập cùng một công việc được hứa thưởng. "
    "Cả ba hoàn thành cùng lúc và đều đạt yêu cầu. Người hứa thưởng phải trả toàn bộ phần thưởng cho mỗi người."
)


@pytest.mark.parametrize(("question", "article", "conclusion", "fragments"), [
    (CAPACITY, 16, False, ("từ khi sinh ra", "4 tuổi", "người đại diện theo pháp luật")),
    (
        "Nhận định sau đúng hay sai? Trẻ em 10 tuổi vẫn có năng lực pháp luật dân sự "
        "và có thể được tặng cho tài sản riêng.",
        16, True, ("sở hữu tài sản", "sinh hoạt hằng ngày"),
    ),
    (DEPOSIT, 328, False, ("2,5 triệu đồng", "5 triệu đồng", "Quỳnh", "Tuấn")),
    (
        DEPOSIT.replace("chỉ phải hoàn lại 2,5 triệu đồng", "phải trả tổng cộng 5.000.000 đồng"),
        328, True, ("2,5 triệu đồng", "5 triệu đồng"),
    ),
    (
        "Đúng hay sai? Sơn đã đặt cọc 750.000 đồng cho Như để bảo đảm giao kết hợp đồng mua xe. "
        "Như không từ chối ký hợp đồng. Sơn tự từ chối ký hợp đồng, không có thỏa thuận khác. "
        "Như được giữ tiền cọc.",
        328, True, ("750.000 đồng", "bên đặt cọc (Sơn) từ chối", "Như"),
    ),
    (
        "Đúng hay sai? Bình đặt cọc 7 triệu đồng cho Hương để bảo đảm thực hiện hợp đồng. "
        "Hương đơn phương từ chối thực hiện hợp đồng, không có thỏa thuận khác. "
        "Hương phải trả lại tiền cọc và một khoản tương đương giá trị tài sản đặt cọc.",
        328, True, ("14 triệu đồng",),
    ),
    (REWARD, 572, False, ("chia đều", "một phần ba")),
    (
        REWARD.replace("Người hứa thưởng phải trả toàn bộ phần thưởng cho mỗi người",
                       "Mỗi người hoàn thành đều được nhận toàn bộ phần thưởng đã công bố"),
        572, False, ("chia đều", "một phần ba"),
    ),
    (
        REWARD.replace("Người hứa thưởng phải trả toàn bộ phần thưởng cho mỗi người",
                       "Phần thưởng phải chia đều cho bốn người"),
        572, False, ("chia đều", "một phần ba"),
    ),
    (
        REWARD.replace("phải trả toàn bộ", "không phải trả toàn bộ").replace("cùng lúc", "đồng thời"),
        572, True, ("chia đều", "một phần ba"),
    ),
    (
        "Đúng hay sai? Hai người hoàn thành cùng một công việc được hứa thưởng vào cùng thời điểm, "
        "mỗi người thực hiện độc lập và cả hai đều đạt yêu cầu. "
        "Phần thưởng phải chia đều cho hai người.",
        572, True, ("chia đều",),
    ),
    (
        "Đúng hay sai? Nhiều người thực hiện độc lập cùng một công việc được hứa thưởng và đều đạt yêu cầu. "
        "Có một người hoàn thành trước những người còn lại. "
        "Phần thưởng phải chia đều cho tất cả những người hoàn thành.",
        572, False, ("người hoàn thành đầu tiên",),
    ),
    (
        "Đúng hay sai? Theo yêu cầu của người hứa thưởng, nhiều người cộng tác để hoàn thành công việc được hứa thưởng. "
        "Phần thưởng được chia theo mức đóng góp của mỗi người.",
        572, True, ("mức đóng góp",),
    ),
])
def test_verdict_applies_verified_statute_to_changed_facts(sources, question, article, conclusion, fragments):
    decision = assess(question, list(sources.values()))
    assert decision is not None
    assert (decision.article, decision.conclusion) == (article, conclusion)
    assert decision.render().startswith("**ĐÚNG.**" if conclusion else "**SAI.**")
    assert all(fragment in decision.explanation for fragment in fragments)
    assert decision.counterexample


@pytest.mark.parametrize("question", [
    CAPACITY.replace("tài sản riêng", "tài sản riêng và bị phạt hành chính"),
    "Đúng hay sai? Bào thai sáu tháng đã có năng lực pháp luật dân sự đầy đủ vì có thể hưởng thừa kế.",
    "Đúng hay sai? Bé 4 tuổi có năng lực pháp luật dân sự và được tự ký mọi hợp đồng tặng cho.",
    "Bé Duyên 5 tuổi. Nhận định đúng hay sai? Người giám hộ chưa có năng lực pháp luật dân sự.",
    "Đúng hay sai? Vì con mới 5 tuổi nên mẹ chưa có năng lực pháp luật dân sự.",
    DEPOSIT.replace("không có thỏa thuận khác", "có thỏa thuận khác về xử lý tiền cọc"),
    DEPOSIT.replace("không có trở ngại khách quan", "việc ký hợp đồng không thể thực hiện do lũ"),
    DEPOSIT.replace("Tuấn tự từ chối ký hợp đồng", "Tuấn không từ chối ký hợp đồng"),
    DEPOSIT.replace("Tuấn chỉ phải hoàn lại", "Người môi giới chỉ phải hoàn lại"),
    REWARD.replace("đều đạt yêu cầu", "hai người không đạt yêu cầu"),
    REWARD.replace("độc lập", "cộng tác với nhau"),
    REWARD.replace("cùng lúc", "trong cùng ngày"),
    REWARD + " Người hứa thưởng còn phải bồi thường thiệt hại.",
])
def test_defer_on_materially_different_or_ambiguous_claim(sources, question):
    assert assess(question, list(sources.values())) is None


@pytest.mark.parametrize(("question", "article", "clause"), [
    (CAPACITY, 16, 3), (DEPOSIT, 328, 2), (REWARD, 572, 3),
])
def test_source_plan_needs_active_verified_content(sources, question, article, clause):
    parsed = parse_legal_query(question, mode=ArchetypeMode.TRUE_FALSE)
    assert (article, clause) in civil_test_source_requirements(parsed)
    missing = [doc for n, doc in sources.items() if n != article]
    assert assess(question, missing) is None
    assert assess(question, [*missing, sources[article].model_copy(update={"verification_status": "curated_unverified"})]) is None
    assert assess(question, [*missing, sources[article].model_copy(update={"content": "1. Đã sửa nội dung."})]) is None


@pytest.mark.parametrize(("question", "articles"), [
    (CAPACITY, {16, 17, 21, 457}), (DEPOSIT, {328}), (REWARD, {570, 572}),
])
def test_chat_retrieves_the_decisive_articles_and_skips_the_model(corpus, tmp_path, question, articles):
    calls = []
    settings = CloudV2Settings(
        corpus_db_path=corpus, sessions_db_path=tmp_path / "session.db", load_neural_models=False,
    )
    with TestClient(create_app(settings=settings, llm_client=fixture_provider(calls))) as client:
        response = client.post("/api/v1/chat", json={"query": question})
        assert response.status_code == 200
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
    assert response.text.endswith("data: [DONE]\n\n")
    assert not calls
    assert [item["type"] for item in events] == ["provenance", "symbolic_anchor", "answer", "telemetry"]
    assert events[-2]["content"].startswith("**SAI.**")
    result = events[-1]["data"]
    assert result["outcome"] == "answer" and result["answer_source"] == "symbolic"
    assert articles <= {hit["article_number"] for hit in result["final_provenance"]["statutory_hits"]}


def test_capacity_covers_both_endpoints(sources):
    assert "chấm dứt khi" in assess(CAPACITY, list(sources.values())).render()


def test_equal_rewards_are_distinct_from_priority_and_working_together(sources):
    decision = assess(REWARD, list(sources.values()))
    reply = decision.render()
    assert all(term in reply for term in ("độc lập", "đầu tiên", "cộng tác", "đóng góp"))
    assert {(572, 2), (572, 3), (572, 4)} <= set(decision.required_sources)
