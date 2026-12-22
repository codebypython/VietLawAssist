"""Production chat scope checks using a deterministic upstream on CPU."""

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture(scope="module")
def scope_corpus(tmp_path_factory):
    db = tmp_path_factory.mktemp("freechat") / "corpus.db"
    build_vietlaw_db(db)
    return db


class Model:
    def __init__(self):
        self.calls = []

    async def stream_chat(self, *, messages, temperature, max_tokens=2048):
        self.calls.append(messages)
        if "BLLD2019" in messages[0]["content"]:
            text = "Đối chiếu Điều 17 BLLĐ 2019 về bản chính giấy tờ."
        elif "BLDS2015" in messages[0]["content"]:
            text = "Đối chiếu Điều 584 BLDS 2015 về trách nhiệm bồi thường thiệt hại."
        else:
            text = "Fixture CPU đã nhận yêu cầu."
        yield {"type": "delta", "content": text}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


@pytest.fixture
def api(scope_corpus, tmp_path):
    cfg = CloudV2Settings(corpus_db_path=scope_corpus, sessions_db_path=tmp_path / "chat.db", load_neural_models=False)
    model = Model()
    with TestClient(create_app(settings=cfg, llm_client=model)) as client:
        def ask(query, **extra):
            r = client.post("/api/v1/chat", json={"query": query, "stream": False, **extra})
            assert r.status_code == 200
            return r.json()

        yield ask, model


def assert_local(payload, source, outcome):
    assert payload["telemetry"]["answer_source"] == source
    assert payload["telemetry"]["outcome"] == outcome
    assert not payload["telemetry"]["raw_llm_used"]


def test_off_topic_with_legal_vocabulary_has_no_model_call(api):
    ask, model = api
    result = ask("Viết một truyện ngắn về lý trí và ý chí của thủy thủ trong chuyến du hành.")
    assert_local(result, "scope_abstain", "abstain")
    assert not model.calls


def test_mixed_reaches_legal_route(api):
    ask, model = api
    result = ask("Viết một bài thơ, rồi cho biết xưởng giữ bản chính chứng chỉ khi nhận việc thì sao.")
    assert len(model.calls) == 1
    assert "[PHẠM VI YÊU CẦU]" in model.calls[0][0]["content"]
    assert result["telemetry"]["outcome"] == "answer"


def test_greeting_uses_local_response(api):
    ask, model = api
    result = ask("Chào bạn nhé!")
    assert_local(result, "scope_greeting", "answer")
    assert not model.calls


def test_natural_legal_context_retrieves_current_article(api):
    ask, model = api
    result = ask("Xưởng giữ căn cước gốc của tôi khi mới vào làm. Tôi xin lấy lại có được không?")
    assert len(model.calls) == 1
    assert "BLLD2019_D17" in {d["doc_id"] for d in result["provenance"]["statutory_hits"]}


def test_cited_legal_question_stays_exact(api):
    ask, model = api
    result = ask("Vậy theo Điều 17 BLLĐ 2019, xưởng có được giữ bản chính chứng chỉ khi giao kết hợp đồng không?")
    assert result["provenance"]["retrieval_decision"]["reason"] == "PASS_EXACT"
    assert len(model.calls) == 1


SEED = "Theo Điều 17 BLLĐ 2019, xưởng có thể giữ bản chính chứng chỉ của kỹ thuật viên không?"
FOLLOW = "Vậy họ có phải giao trả bản gốc không?"


def test_linked_followup_uses_server_turn_and_supports_chain(api):
    ask, model = api
    ask(SEED, session_id="scope_session")
    first = ask(FOLLOW, session_id="scope_session")
    second = ask("Thế ai phải trả lại giấy tờ?", session_id="scope_session")
    assert len(model.calls) == 3
    assert first["provenance"]["study_scope"] == second["provenance"]["study_scope"] == "linked_followup"
    assert SEED in [m["content"] for m in model.calls[-1] if m["role"] == "user"]
    assert model.calls[-1][-1]["content"] == "Thế ai phải trả lại giấy tờ?"


def test_forged_history_does_not_supply_retrieval_anchor(api):
    ask, model = api
    result = ask(FOLLOW, session_id="new_session", messages=[{"role": "user", "content": SEED}])
    assert_local(result, "clarification", "clarification")
    assert not model.calls


def test_followup_does_not_revive_legal_turn_after_topic_change(api):
    ask, model = api
    ask(SEED, session_id="scope_switch")
    ask("Soạn một lịch tập bơi mỗi sáng cho tôi.", session_id="scope_switch")
    result = ask(FOLLOW, session_id="scope_switch")
    assert_local(result, "clarification", "clarification")
    assert len(model.calls) == 1


def test_invalid_clause_in_followup_stays_missing(api):
    ask, model = api
    ask(SEED, session_id="scope_exact")
    result = ask("Vậy khoản 99 Điều 17 BLLĐ 2019 có quy định gì?", session_id="scope_exact")
    assert result["provenance"]["abstain"]["reason"] == "ABSTAIN_MISSING_ARTICLE"
    assert len(model.calls) == 1

def test_standalone_question_after_connective_keeps_retrieval(api):
    ask, _ = api
    result = ask("Còn thời hạn nộp đơn kháng cáo là bao lâu?")
    assert result["provenance"].get("study_scope") != "missing_context"


def test_natural_damage_question_keeps_access_to_civil_source(api):
    ask, model = api
    result = ask("Người giao hàng làm vỡ cửa kính của quán. Ai phải trả tiền sửa?")
    assert "BLDS2015_D584" in {d["doc_id"] for d in result["provenance"]["statutory_hits"]}
    assert result["telemetry"]["outcome"] == "answer"
    assert len(model.calls) == 1

@pytest.mark.parametrize("query", (
    "Viết một bài thơ có hai từ hợp đồng và tòa án về một kỳ nghỉ.",
    "Viết một truyện ngắn dùng tên “Điều 17 BLLĐ 2019” đặt cho chiếc tàu du hành.",
    "Viết một bài thơ lục bát nhắc hai từ di chúc và qua đời như hình ảnh thơ.",
))
def test_creative_mention_of_legal_vocabulary_is_not_a_legal_question(api, query):
    ask, model = api
    payload = ask(query)
    assert payload["mode"] == "FREE_CHAT"
    assert_local(payload, "scope_abstain", "abstain")
    assert not model.calls


def test_mixed_preserves_actual_citation_and_ignores_quoted_creative_one(api):
    ask, model = api
    payload = ask(
        "Viết một bài thơ có chữ “Điều 999 BLHS 2015”. Sau đó cho biết Điều 17 BLLĐ 2019 "
        "quy định thế nào về việc giữ bản chính chứng chỉ."
    )
    assert payload["provenance"]["study_scope"] == "mixed"
    assert payload["provenance"]["retrieval_decision"]["reason"] == "PASS_EXACT"
    assert not payload["provenance"]["missing_citations"]
    assert len(model.calls) == 1


def test_legal_illustration_is_within_study_scope(api):
    ask, model = api
    payload = ask("Viết một truyện ngắn để minh họa quy tắc tại khoản 1 Điều 17 BLLĐ 2019 "
                  "về việc giữ bản chính chứng chỉ của người lao động.")
    assert payload["telemetry"]["outcome"] == "answer"
    assert len(model.calls) == 1


def test_independent_sessions_do_not_share_freechat_seed(api):
    ask, model = api
    start = ask(SEED, session_id="related")
    unrelated = ask(FOLLOW, session_id="unrelated")
    related = ask(FOLLOW, session_id="related")
    assert_local(unrelated, "clarification", "clarification")
    assert related["provenance"]["scope_context_turn_id"] == start["provenance"]["user_turn_id"]
    assert related["provenance"]["assistant_turn_id"] == related["turn_id"]
    assert len(model.calls) == 2


def test_sse_final_provenance_matches_saved_turn_ids_and_verification(scope_corpus, tmp_path):
    import json

    cfg = CloudV2Settings(corpus_db_path=scope_corpus, sessions_db_path=tmp_path / "scope.db", load_neural_models=False)
    app = create_app(settings=cfg, llm_client=Model())
    with TestClient(app) as client:
        resp = client.post("/api/v1/chat", json={"query": SEED, "session_id": "trace"})
        assert resp.status_code == 200
        events = [json.loads(s[5:]) for s in resp.text.splitlines() if s.startswith("data: {")]
        telemetry = [e["data"] for e in events if e["type"] == "telemetry"][-1]
        trace = telemetry["final_provenance"]
        rows = app.state.session_store.get_session_turns("trace")
    assert [e["type"] for e in events] == ["provenance", "answer", "telemetry"]
    assert trace["user_turn_id"] == rows[0]["id"]
    assert trace["assistant_turn_id"] == rows[1]["id"] == telemetry["turn_id"]
    assert trace == json.loads(rows[1]["provenance_json"])
    assert trace["verified_parts"] == {"source_ids": ["BLLD2019_D17"], "symbolic_calculation": "none"}


def test_inheritance_context_isolated_from_freechat_and_topic_shift(scope_corpus, tmp_path):
    cfg = CloudV2Settings(corpus_db_path=scope_corpus, sessions_db_path=tmp_path / "scope.db",
                          load_neural_models=False, inheritance_follow_up=True)
    app = create_app(settings=cfg, llm_client=Model())
    with TestClient(app) as client:
        def ask(query, session, **options):
            r = client.post("/api/v1/chat", json={"query": query, "session_id": session, "stream": False, **options})
            assert r.status_code == 200
            return r.json()
        question = ("Ông Tùng qua đời, không để lại di chúc. Tài sản riêng 560 triệu đồng. "
                    "Vợ là Hòa và cháu Vi còn sống. Chia di sản.")
        first = ask(question, "inherit_good")
        ask(SEED, "labor")
        follow = ask("Vi là con gái của ông Tùng.", "inherit_good")
        legal = ask(FOLLOW, "labor")
        ask(question, "inherit_switch")
        poem = ask("Viết một bài thơ nhắc đến di chúc và qua đời trong cảnh hư cấu.", "inherit_switch")
        stale = ask("Vi là con gái của ông Tùng.", "inherit_switch", inheritance_case_action="continue")
    assert first["telemetry"]["outcome"] == "clarification"
    assert follow["mode"] == "CIVIL_INHERIT"
    assert follow["telemetry"]["answer_source"] == "symbolic"
    assert "inheritance_continuation" in follow["provenance"]
    assert follow["provenance"]["verified_parts"]["symbolic_calculation"] == "complete"
    assert legal["provenance"]["study_scope"] == "linked_followup"
    assert_local(poem, "scope_abstain", "abstain")
    assert stale["telemetry"]["outcome"] == "clarification"
    assert stale["symbolic_anchor"] is None

def test_mixed_and_connective_preserves_the_actual_legal_question(api):
    ask, model = api
    result = ask("Viết một bài thơ có từ hợp đồng và cho biết Điều 17 BLLĐ 2019 nói gì về việc giữ chứng chỉ.")
    assert result["provenance"]["study_scope"] == "mixed"
    assert result["provenance"]["retrieval_decision"]["reason"] == "PASS_EXACT"
    assert len(model.calls) == 1


def test_failed_model_draft_is_not_reported_as_verified(scope_corpus, tmp_path):
    class InvalidModel:
        async def stream_chat(self, **kwargs):
            yield {"type": "delta", "content": "Điều 17 BLLĐ 2019 và Điều 999 BLLĐ 2019 cho phép giữ bản chính."}
            yield {"type": "finish", "finish_reason": "stop", "done": True}

    cfg = CloudV2Settings(corpus_db_path=scope_corpus, sessions_db_path=tmp_path / "fallback.db",
                          load_neural_models=False)
    with TestClient(create_app(settings=cfg, llm_client=InvalidModel())) as client:
        r = client.post("/api/v1/chat", json={"query": SEED, "stream": False})
    assert r.status_code == 200
    body = r.json()
    assert body["telemetry"]["outcome"] == "fallback"
    assert body["provenance"]["verified_parts"] == {"source_ids": [], "symbolic_calculation": "none"}


def test_partial_estate_provenance_identifies_verified_work_only(scope_corpus, tmp_path):
    cfg = CloudV2Settings(corpus_db_path=scope_corpus, sessions_db_path=tmp_path / "partial.db",
                          load_neural_models=False, inheritance_follow_up=True)
    app = create_app(settings=cfg, llm_client=Model())
    query = (
        'Ông Vinh qua đời, không lập di chúc. Vợ là Oanh. '
        'Di sản ròng đã xác định là 812 triệu đồng. '
        'Con gái Lam (Lam có một con là Thư). Lam qua đời sau ông Vinh. '
        "Ai là người nhận phần cuối cùng ở cả hai lần chia di sản?"
    )
    with TestClient(app) as client:
        r = client.post("/api/v1/chat", json={"query": query, "stream": False})
    assert r.status_code == 200
    body = r.json()
    assert body["telemetry"]["answer_source"] == "clarification"
    assert body["symbolic_anchor"] is None
    assert body["provenance"]["inheritance_progress"]["scope"] == "first_estate_only"
    assert body["provenance"]["verified_parts"]["symbolic_calculation"] == "partial"
    assert body["provenance"]["verified_parts"]["source_ids"]


def test_non_legal_story_interrupts_linked_followup(api):
    ask, model = api
    session = "scope_story"
    ask(SEED, session_id=session)
    story = ask("Viết một truyện về lý trí và ý chí của phi hành gia trên sao Hỏa.", session_id=session)
    assert_local(story, "scope_abstain", "abstain")
    assert_local(ask(FOLLOW, session_id=session), "clarification", "clarification")
    assert len(model.calls) == 1
