"""Check boundaries between primary, comparative and course evidence."""
import json

import pytest
from fastapi.testclient import TestClient

from engine.tests.test_cloud_v2_qppl_final_audit import fixture_provider
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.qppl_rules import inspect_qppl
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


REWARD = "Phân tích giả định, quy định và chế tài của khoản 2 Điều 572 BLDS 2015 về hứa thưởng."
TORT = (
    "Anh Lâm 32 tuổi, có đầy đủ năng lực. Khi sửa mái, anh không chằng buộc vật liệu dù có nghĩa vụ "
    "và đủ điều kiện làm. Anh không thấy trước hậu quả dù phải thấy trước và có thể thấy trước. "
    "Vật liệu rơi trực tiếp làm hư hỏng tài sản của người khác, thiệt hại thực tế đã xác định. "
    "Không có bất khả kháng hoặc lỗi của bên bị thiệt hại. Phân tích cấu thành vi phạm pháp luật "
    "và xác định loại vi phạm."
)


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    path = tmp_path_factory.mktemp("coverage") / "corpus.db"
    build_vietlaw_db(path)
    with CorpusStore(path) as store:
        yield RAGPipelineV2(store), path


def search(engine, query, **options):
    return engine[0].retrieve(query, mode=detect_archetype_mode(query), **options)


def posted(engine, tmp_path, q):
    requests = []
    settings = CloudV2Settings(corpus_db_path=engine[1], sessions_db_path=tmp_path / "sessions.db",
                               load_neural_models=False)
    with TestClient(create_app(settings=settings, llm_client=fixture_provider(requests))) as client:
        result = client.post("/api/v1/chat", json={
            "query": q, "session_id": "evidence", "stream": True, "archetype_mode": "AUTO",
        })
        assert result.status_code == 200 and "data: [DONE]" in result.text
        events = [json.loads(s[6:]) for s in result.text.splitlines() if s.startswith("data: {")]
        final = [e["content"] for e in events if e["type"] in {"answer", "answer_replace"}][-1]
        assert final == client.app.state.session_store.get_session_turns("evidence")[-1]["content"]
        messages = [json.loads(r.content)["messages"][0]["content"] for r in requests]
        assert messages
        return messages, final


@pytest.mark.parametrize("note", [
    " Đối chiếu thêm trường hợp nhiều người cùng hoàn thành công việc vào cùng một thời điểm.",
    " Đối chiếu với khoản 3 Điều 572 BLDS 2015 về việc hoàn thành cùng lúc.",
])
def test_separate_reward_comparison_reaches_all_requests(engine, tmp_path, note):
    query = REWARD + note
    bundle = search(engine, query)
    assert not bundle.abstain.should_abstain
    main = bundle.evidence[0]
    assert main.exact_match and main.article_number == 572
    assert "hoàn thành đầu tiên" in main.content and "chia đều" not in main.content
    assert main.comparison_content.startswith("Khoản 3.") and "chia đều" in main.comparison_content
    decision = inspect_qppl(query, bundle.evidence)
    assert decision.outcome == "answer", decision
    posts, final = posted(engine, tmp_path, query)
    for body in posts:
        assert main.content in body and main.comparison_content in body and "Căn cứ đối chiếu" in body
    assert final == decision.answer
    assert "chia đều" in final and "hoàn thành đầu tiên" in final


def test_primary_alone_remains_restricted(engine):
    doc = search(engine, REWARD).evidence[0]
    assert doc.comparison_content is None and "chia đều" not in doc.content


def test_civil_fault_with_injury_to_anothers_property(engine, tmp_path):
    result = search(engine, TORT)
    docs = {d.doc_id: d for d in result.evidence}
    assert set(docs) == {
        "BLDS2015_D584", "BLDS2015_D585", "BLDS2015_D586",
        "PR_GT_PLDC_VPPL_ELEMENTS", "TH_CH05_SEC04_ERROR_CLASSIFICATION",
    }
    assert not any(d.exact_match for d in docs.values())
    assert "property_damage_scope" not in result.telemetry
    assert len(result.formatted_context) <= 6500
    assert "CẨU THẢ" in docs["TH_CH05_SEC04_ERROR_CLASSIFICATION"].content
    assert "Về ý chí" in docs["TH_CH05_SEC04_ERROR_CLASSIFICATION"].content
    assert "Chủ thể" in docs["TH_CH05_SEC04_ERROR_CLASSIFICATION"].content
    posts, _ = posted(engine, tmp_path, TORT)
    for body in posts:
        assert all(d.content in body for d in docs.values())
    assert len(search(engine, TORT, top_k=2).evidence) <= 2


def test_budget_does_not_silently_drop_requested_comparison(engine):
    narrow = RAGPipelineV2(engine[0].store, max_context_chars=295)
    query = REWARD + " Đối chiếu với khoản 3 Điều 572 BLDS 2015."
    bundle = narrow.retrieve(query, mode=detect_archetype_mode(query))
    assert bundle.missing_citations and bundle.abstain.should_abstain
    assert not bundle.formatted_context
