from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


@pytest.fixture(scope="module")
def law_grounding_db(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("p605") / "vietlaw_v2.db"
    build_vietlaw_db(path)
    return path


INTENTIONAL_ASSAULT = (
    "Sau cãi vã, Bình chủ động đấm Nam, tỷ lệ thương tật 24%. "
    "Hãy phân tích cấu thành vi phạm pháp luật."
)
NEGLIGENT_INJURY = (
    "Do vô ý khi dọn nhà, Thu làm rơi vật nặng khiến bạn bị thương, "
    "tỷ lệ tổn thương cơ thể 42%. Hãy xác định vi phạm pháp luật."
)
WITNESS_CONDITIONS = (
    "người lập nói ý chí cuối cùng trước ít nhất hai người làm chứng, "
    "họ ngay sau đó ghi chép và cùng ký tên hoặc điểm chỉ."
)
NECESSARY_WITNESSES = (
    "Đúng hay sai: Di chúc miệng chỉ hợp pháp nếu " + WITNESS_CONDITIONS
)
SUFFICIENT_WITNESSES = (
    "Đúng hay sai: Di chúc bằng lời nói chỉ cần " + WITNESS_CONDITIONS
)
CALENDAR_DAYS = (
    "Đúng hay sai: Chữ ký người làm chứng di chúc miệng phải được chứng thực trong 5 ngày theo lịch."
)
ORAL_WILL_RULE = (
    "Khoản 5 Điều 630 BLDS quy định ít nhất hai người làm chứng phải ghi chép ngay, cùng ký tên "
    "hoặc điểm chỉ và chữ ký hoặc điểm chỉ phải được công chứng viên hoặc cơ quan có thẩm quyền "
    "chứng thực xác nhận trong 05 ngày làm việc."
)


@pytest.mark.parametrize(
    ("law", "article", "clause", "expected"),
    [
        ("BLHS2015", 134, 1, "từ 11% đến 30%"),
        ("BLHS2015", 138, 2, "61% trở lên"),
        ("BLHS2015", 138, 3, "mỗi người 61% trở lên"),
        ("BLDS2015", 630, 4, "công chứng, chứng thực"),
        ("BLDS2015", 630, 5, "05 ngày làm việc"),
    ],
)
def test_current_provisions_have_decisive_clauses(law_grounding_db, law, article, clause, expected):
    with CorpusStore(law_grounding_db) as store:
        docs = store.exact_article_lookup(law, article, clause_number=clause)
    assert len(docs) == 1
    assert expected in docs[0].content
    assert docs[0].verification_status == "verified_official"


@pytest.mark.parametrize(
    ("query", "required_id", "precedence_id"),
    [
        (INTENTIONAL_ASSAULT, "BLHS2015_D134", "BLHS2015_D138"),
        (NEGLIGENT_INJURY, "BLHS2015_D138", "BLHS2015_D134"),
        (NECESSARY_WITNESSES, "BLDS2015_D630", "BLDS2015_D629"),
        (SUFFICIENT_WITNESSES, "BLDS2015_D630", "BLDS2015_D629"),
    ],
)
def test_fts_reserves_decisive_source(law_grounding_db, query, required_id, precedence_id):
    with CorpusStore(law_grounding_db) as store:
        bundle = RAGPipelineV2(store).retrieve(query, mode=detect_archetype_mode(query))
    evidence_ids = [doc.doc_id for doc in bundle.evidence]
    assert not bundle.abstain.should_abstain
    assert required_id in bundle.telemetry["rubric_context_ids"]
    assert required_id in evidence_ids
    if precedence_id in evidence_ids:
        assert evidence_ids.index(required_id) < evidence_ids.index(precedence_id)
    if required_id == "BLDS2015_D630":
        assert "05 ngày làm việc" in bundle.formatted_context


def test_fault_topic_preserves_missing_explicit_clause(law_grounding_db):
    query = INTENTIONAL_ASSAULT + " Áp dụng khoản 99 Điều 134 BLHS."
    with CorpusStore(law_grounding_db) as store:
        bundle = RAGPipelineV2(store).retrieve(query, mode=ArchetypeMode.VPPL_ELEMENTS)
    assert bundle.abstain.should_abstain
    assert "Khoản 99" in bundle.missing_citations[0]


@pytest.mark.parametrize(
    "query",
    [
        "Một người làm bạn bị thương, tỷ lệ thương tật 40%. Hãy xác định vi phạm pháp luật.",
        "Hà cố ý đấm My. Lân vô ý gây thương tích cho Hà. Hãy phân tích cấu thành vi phạm pháp luật.",
        "Phân biệt yếu tố lỗi cố ý và vô ý khi gây thương tích. Phân tích cấu thành vi phạm pháp luật.",
        "Tú vô ý gây thương tích do vi phạm quy tắc nghề nghiệp. Hãy xác định vi phạm pháp luật.",
    ],
)
def test_non_unique_or_special_fault_is_not_forced(law_grounding_db, query):
    with CorpusStore(law_grounding_db) as store:
        mode = detect_archetype_mode(query)
        assert mode == ArchetypeMode.VPPL_ELEMENTS
        bundle = RAGPipelineV2(store).retrieve(query, mode=mode)
        report = audit_citations_against_corpus(
            "Cần làm rõ yếu tố lỗi và quy định áp dụng.", store, query=query, mode=mode,
        )["guardrail"]
    assert {"BLHS2015_D134", "BLHS2015_D138"}.isdisjoint(bundle.telemetry["rubric_context_ids"])
    assert "grounding_issue" not in report
    assert report["claim_entailment"] == "NOT_CHECKED"


@pytest.mark.parametrize(
    ("query", "answer", "status", "grounding_issue"),
    [
        (INTENTIONAL_ASSAULT, "Hành vi phạm tội vô ý gây thương tích theo Điều 138 BLHS.", "CONTRADICTED", True),
        (NEGLIGENT_INJURY, "Tội cố ý gây thương tích theo Điều 134 BLHS.", "NOT_CHECKED", True),
        (
            INTENTIONAL_ASSAULT,
            "Kết luận áp dụng Điều 138 BLHS. Điều 134 BLHS quy định về cố ý.",
            "CONTRADICTED", True,
        ),
        (
            INTENTIONAL_ASSAULT,
            "Áp dụng Điều 134 BLHS. Không áp dụng Điều 138 BLHS vì điều đó quy định trường hợp vô ý.",
            "NOT_CHECKED", False,
        ),
        (NECESSARY_WITNESSES, "SAI. " + ORAL_WILL_RULE, "CONTRADICTED", True),
        (NECESSARY_WITNESSES, "**ĐÚNG.** " + ORAL_WILL_RULE, "NOT_CHECKED", False),
        (SUFFICIENT_WITNESSES, "SAI. " + ORAL_WILL_RULE, "NOT_CHECKED", False),
        (SUFFICIENT_WITNESSES, "ĐÚNG. " + ORAL_WILL_RULE, "CONTRADICTED", True),
        (CALENDAR_DAYS, "SAI. " + ORAL_WILL_RULE, "NOT_CHECKED", False),
        (CALENDAR_DAYS, "ĐÚNG. Hạn là 05 ngày theo lịch.", "CONTRADICTED", True),
        (
            NECESSARY_WITNESSES,
            "ĐÚNG. Theo khoản 5 Điều 630 BLDS phải có hai người làm chứng.",
            "NOT_CHECKED", True,
        ),
        (
            "Nhận định: Di chúc miệng mặc nhiên bị hủy khi người lập vẫn sống, minh mẫn sau ba tháng.",
            "ĐÚNG. Căn cứ khoản 2 Điều 629 BLDS.",
            "NOT_CHECKED", False,
        ),
    ],
)
def test_guardrail_checks_problem_specific_claim_and_citation(law_grounding_db, query, answer, status, grounding_issue):
    with CorpusStore(law_grounding_db) as store:
        bundle = RAGPipelineV2(store).retrieve(query, mode=detect_archetype_mode(query))
        result = audit_citations_against_corpus(
            answer,
            store,
            allowed_doc_ids={doc.doc_id for doc in bundle.evidence},
            allow_corpus_expansion=True,
            query=query,
            mode=bundle.mode,
        )
    assert result["guardrail"]["claim_entailment"] == status
    assert ("grounding_issue" in result["guardrail"]) == grounding_issue


@pytest.mark.parametrize(
    ("query", "draft", "revision", "source"),
    [
        (
            INTENTIONAL_ASSAULT,
            "Kết luận áp dụng Điều 138 BLHS. Điều 134 BLHS quy định về cố ý.",
            "Áp dụng Điều 134 BLHS vì người thực hiện cố ý gây thương tích.",
            "llm_repaired",
        ),
        (
            NECESSARY_WITNESSES,
            "SAI. " + ORAL_WILL_RULE,
            "ĐÚNG. " + ORAL_WILL_RULE,
            "llm_repaired",
        ),
        (
            NECESSARY_WITNESSES,
            "SAI. " + ORAL_WILL_RULE,
            "SAI. " + ORAL_WILL_RULE,
            "evidence_only",
        ),
    ],
)
def test_chat_checks_both_draft_and_single_repair(law_grounding_db, tmp_path, query, draft, revision, source):
    class ScriptedModel:
        def __init__(self):
            self.outputs = iter((draft, revision))
            self.calls = []

        async def stream_chat(self, *, messages, temperature, max_tokens=2048):
            self.calls.append(messages)
            yield {"type": "delta", "content": next(self.outputs)}
            yield {"type": "finish", "finish_reason": "stop", "done": True}

    model = ScriptedModel()
    settings = CloudV2Settings(
        corpus_db_path=law_grounding_db, sessions_db_path=tmp_path / "sessions.db", load_neural_models=False,
    )
    with TestClient(create_app(settings=settings, llm_client=model)) as client:
        response = client.post("/api/v1/chat", json={"query": query, "stream": False})
    assert response.status_code == 200
    payload = response.json()
    assert len(model.calls) == 2
    assert payload["telemetry"]["answer_source"] == source
    assert payload["telemetry"]["self_repair_attempted"]
    if query == NECESSARY_WITNESSES:
        assert any("Q là điều kiện cần" in message["content"] for message in model.calls[0])
        assert "điều kiện cần vẫn đúng khi điều luật còn đặt ra điều kiện khác" in model.calls[1][-1]["content"]
    if source == "llm_repaired":
        assert payload["answer"] == revision
    else:
        assert payload["telemetry"]["outcome"] == "fallback"
        assert "SAI." not in payload["answer"]
