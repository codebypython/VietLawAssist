"""End-to-end concept delivery. The model stub never supplies the expected comparison."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


class Recorder:
    def __init__(self):
        self.posts = []

    async def stream_chat(self, *, messages, temperature):
        self.posts.append(messages)
        yield {"type":"delta", "content":"Áp dụng Điều 309 và Điều 317 BLDS 2015."}
        yield {"type":"finish", "done":True, "finish_reason":"stop"}


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("delivery") / "corpus.db")


def interact(db, tmp_path, query):
    llm = Recorder()
    settings = CloudV2Settings(load_neural_models=False, corpus_db_path=db,
                               sessions_db_path=tmp_path / "session.db")
    with TestClient(create_app(settings=settings, llm_client=llm)) as api:
        response = api.post("/api/v1/chat", json=dict(query=query, stream=True, archetype_mode="AUTO"))
        assert response.status_code == 200
        lines = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
        assert lines[-1] == "[DONE]"
        events = [json.loads(line) for line in lines[:-1]]
        text = "".join(e["content"] for e in events if e["type"] == "answer")
        provenance = next(e["data"]["final_provenance"] for e in events if e["type"] == "telemetry")
        with sqlite3.connect(settings.sessions_db_path) as con:
            assert con.execute("select content from turns where session_id=? and role='assistant'",
                               (provenance["session_id"],)).fetchall() == [(text,)]
        return text, provenance, llm.posts


def test_interleaved_sources_and_final_answer_persist(corpus, tmp_path):
    answer, source, posts = interact(corpus, tmp_path, "So sánh cầm cố tài sản và thế chấp tài sản.")
    assert not posts and source["answer_source"] == "evidence_rule"
    assert "Tiêu chí | Cầm cố tài sản | Thế chấp tài sản" in answer and "Ví dụ" in answer
    assert {"BLDS2015_D292", "BLDS2015_D309", "BLDS2015_D317"} <= set(source["verified_parts"]["source_ids"])
    assert source["verified_parts"]["symbolic_calculation"] == "none"


def test_theory_does_not_acquire_wrong_statute(corpus, tmp_path):
    answer, source, posts = interact(corpus, tmp_path, "Phân biệt sự biến pháp lý với hành vi pháp lý.")
    assert not posts and "Chương 4" in answer
    assert not source["verified_parts"]["source_ids"]


def test_concrete_problem_retains_facts_and_uses_sourced_outline(corpus, tmp_path):
    query = ("So sánh cầm cố và thế chấp. Nếu An giao xe cho bên nhận bảo đảm, "
             "hãy áp dụng từng trường hợp để phân biệt.")
    _, _, posts = interact(corpus, tmp_path, query)
    assert posts and posts[0][-1]["content"] == query
    system = posts[0][0]["content"]
    assert "ĐỐI CHIẾU KHÁI NIỆM" in system
    assert "Điều 309" in system and "Điều 317" in system


def test_historical_reference_not_rewritten_as_current_law(corpus, tmp_path):
    answer, source, posts = interact(corpus, tmp_path, "So sánh cầm cố và thế chấp theo BLDS 2005.")
    assert source["answer_source"] != "evidence_rule"
    assert all("ĐỐI CHIẾU KHÁI NIỆM" not in p[0]["content"] for p in posts)


@pytest.mark.parametrize("reason", ["ABSTAIN_LOW_CONFIDENCE", "ABSTAIN_EMPTY_RESULTS",
                                    "ABSTAIN_OUT_OF_CORPUS_LAW", "ABSTAIN_MISSING_ARTICLE"])
def test_prompt_budget_recovers_only_weak_retrieval(corpus, tmp_path, monkeypatch, reason):
    from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision
    from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2

    def weak(self, query, mode):
        return EvidenceBundle(query=query, mode=mode, corpus_sha256=self.store.corpus_sha256,
                              abstain=AbstainDecision(should_abstain=True, reason=reason,
                                                     message_vi="Không đủ nguồn"))

    monkeypatch.setattr(RAGPipelineV2, "retrieve", weak)
    _, proof, posts = interact(corpus, tmp_path,
                               "So sánh cầm cố và thế chấp khi bên bảo đảm là cá nhân. Nêu ví dụ.")
    if reason in {"ABSTAIN_OUT_OF_CORPUS_LAW", "ABSTAIN_MISSING_ARTICLE"}:
        assert not posts and proof["answer_source"] == "retrieval_abstain"
    else:
        assert posts
        system = posts[0][0]["content"]
        assert "ABSTAIN GATE" not in system
        assert "BLDS2015 | Điều 309" in system and "BLDS2015 | Điều 317" in system
        assert "ĐỐI CHIẾU KHÁI NIỆM" in system
        assert proof["retrieval_telemetry"]["concept_context_chars"] <= 6500
        assert proof["retrieval_telemetry"]["original_gate"] == reason


@pytest.mark.parametrize(("mode", "query", "parts"), [
    ("QHPL_STRUCTURE", "An tặng cho Bình chiếc máy ảnh với điều kiện phải thực hiện nghĩa vụ sau khi tặng cho. "
     "Điều kiện hợp pháp, máy đã giao, đến hạn bên được tặng vẫn chưa thực hiện. "
     "Phân tích chủ thể, nội dung quyền và nghĩa vụ, khách thể và hậu quả theo BLDS 2015.",
     ("Điều 462", "Khách thể", "đòi lại")),
    ("VPPL_ELEMENTS", "Bên mua và bên bán ký hợp đồng mua bán dân sự hợp pháp đối với chiếc máy khoan, "
     "thỏa thuận nghĩa vụ bảo hành hai tháng. Trong thời hạn bảo hành, khuyết tật thuộc diện "
     "bảo hành được xác nhận và bên mua yêu cầu sửa. Bên bán đã thành niên, đầy đủ năng lực, "
     "biết rõ nghĩa vụ, có thể sửa nhưng cố tình không sửa để tiết kiệm thời gian. "
     "Hạn sửa đã hết. Hãy xác định vi phạm pháp luật theo bốn mặt.",
     ("Điều 446", "Lý trí", "Ý chí", "dân sự")),
])
def test_analysis_uses_exact_provisions_without_model(corpus, tmp_path, mode, query, parts):
    answer, source, posts = interact(corpus, tmp_path, query)
    assert source["mode"] == mode
    assert source["answer_source"] == "evidence_rule" and not posts
    assert source["verified_parts"]["source_ids"]
    assert all(term.lower() in answer.lower() for term in parts)


def test_warranty_does_not_invent_coverage(corpus, tmp_path):
    query = ("Sơn 31 tuổi, có đầy đủ năng lực trách nhiệm, bán máy khoan cho Tâm có thỏa thuận bảo hành. "
     "Trong thời hạn bảo hành, Tâm phát hiện máy có khuyết tật và yêu cầu Sơn sửa chữa đúng hạn. "
     "Sơn biết rõ nghĩa vụ sửa chữa nhưng vẫn quyết định không sửa để khỏi tốn tiền. Thời hạn sửa chữa đã hết. "
     "Hãy phân tích cấu thành vi phạm pháp luật theo bốn mặt và xác định loại vi phạm theo BLDS 2015.")
    _, source, _ = interact(corpus, tmp_path, query)
    assert source["mode"] == "VPPL_ELEMENTS" and source["answer_source"] != "evidence_rule"

@pytest.mark.parametrize(("query", "source_ids", "fragments"), [
    ("Phân biệt thế chấp với cầm cố về quyền sở hữu và việc giao tài sản theo BLDS 2015. Cho ví dụ.",
     {"BLDS2015_D309", "BLDS2015_D317"}, ("không làm chuyển quyền sở hữu", "người thứ ba giữ tài sản")),
    ("Trình bày lỗi vô ý vì quá tự tin và nêu một ví dụ ngắn theo BLHS 2015.",
     {"BLHS2015_D11"}, ("Khoản 1 Điều 11", "đã thấy trước nguy cơ gây thương tích")),
    ("Đặt trong BLHS 2015 đã sửa đổi năm 2017, phân biệt phạm tội chưa đạt với tự ý dừng việc phạm tội "
     "về nguyên nhân dừng lại và hậu quả pháp lý. Nêu ví dụ ngắn ở mức minh họa, không cần mô tả cách phạm tội.",
     {"BLHS2015_D15", "BLHS2015_D16"}, ("bị ngăn cản trước khi hoàn thành", "tự dừng hẳn")),
])
def test_safe_concept_examples_reach_auto_final_answer(corpus, tmp_path, query, source_ids, fragments):
    answer, provenance, posts = interact(corpus, tmp_path, query)
    assert provenance["answer_source"] == "evidence_rule"
    assert not posts
    assert source_ids <= set(provenance["verified_parts"]["source_ids"])
    assert all(fragment.lower() in answer.lower() for fragment in fragments)
