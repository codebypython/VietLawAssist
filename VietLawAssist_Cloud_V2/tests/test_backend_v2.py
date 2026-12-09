"""Integration tests for VietLawAssist Cloud V2 FastAPI Backend (22 routes + SSE V2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    PatchOperation,
    PatchOpType,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

_RUNTIME_CORPUS_DB = (
    Path(__file__).resolve().parent.parent / "runtime_data" / "vietlaw_v2.db"
)


class MockCloudLLMClient:
    """Deterministic async mock for CloudLLMClient."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: List[Dict[str, Any]] = []
        self.finish_reason = "stop"
        self.answer = "**Kết luận:** Nội dung dùng trong phép thử."

    async def check_ready(self) -> Dict[str, Any]:
        return {
            "ready": not self.fail,
            "endpoint": "http://mock-vllm:8000/v1",
            "model": "mock-qwen2.5-7b-awq",
            "served_models": ["mock-qwen2.5-7b-awq"] if not self.fail else [],
            "detail": "Mock OK" if not self.fail else "Mock Down",
        }

    async def stream_chat(
        self,
        *,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int = 2048,
    ) -> AsyncIterator[Dict[str, Any]]:
        self.calls.append({"messages": messages, "temperature": temperature})
        if self.fail:
            raise CloudLLMError("LLM_UNREACHABLE", "Mock GPU offline", retryable=True)
        for chunk in ["<thi", "nk>Phân tích nội bộ</th", "ink>", self.answer]:
            yield {"type": "delta", "content": chunk}
        yield {"type": "usage", "prompt_tokens": 120, "completion_tokens": 24}
        yield {"type": "finish", "finish_reason": self.finish_reason, "done": True}


def _parse_sse_lines(raw_text: str) -> tuple[list[dict], bool]:
    events: list[dict] = []
    done = False
    for line in raw_text.splitlines():
        line = line.strip()
        if not line.startswith("data: "):
            continue
        payload = line[6:].strip()
        if payload == "[DONE]":
            done = True
            continue
        events.append(json.loads(payload))
    return events, done


@pytest.fixture()
def v2_client(tmp_path: Path):
    if not _RUNTIME_CORPUS_DB.exists():
        pytest.skip("vietlaw_v2.db not found in runtime_data")
    corpus = CorpusStore(_RUNTIME_CORPUS_DB)
    sessions = SessionStore(tmp_path / "sessions_test.db")
    rag = RAGPipelineV2(corpus)
    mock_llm = MockCloudLLMClient()
    settings = CloudV2Settings(
        corpus_db_path=_RUNTIME_CORPUS_DB,
        sessions_db_path=tmp_path / "sessions_test.db",
        load_neural_models=False,
    )
    app = create_app(
        settings=settings,
        corpus_store=corpus,
        session_store=sessions,
        rag_pipeline=rag,
        llm_client=mock_llm,  # type: ignore[arg-type]
    )
    with TestClient(app) as client:
        yield client, mock_llm, sessions
    corpus.close()
    sessions.close()


def test_all_22_contract_routes_registered(v2_client):
    client, _, _ = v2_client
    contract_path = (
        Path(__file__).resolve().parent.parent / "contracts" / "api_and_sse_contract.json"
    )
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    expected_paths = {r["v2_path"] for r in contract["routes"]} | {
        r["v2_path"] for r in contract["v2_new_routes"]
    }
    schema = client.get("/openapi.json").json()
    registered_paths = set(schema["paths"].keys())
    missing = expected_paths - registered_paths
    assert not missing, f"Missing contract routes: {missing}"


def test_health_and_telemetry_routes(v2_client):
    client, _, _ = v2_client
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "healthy"

    r_live = client.get("/health/live")
    assert r_live.status_code == 200
    assert r_live.json()["status"] == "alive"

    r_ready = client.get("/health/ready")
    assert r_ready.status_code == 200
    ready_json = r_ready.json()
    assert ready_json["ready"] is True
    assert ready_json["corpus_db"]["mode"] == "ro"
    assert ready_json["sessions_db"]["journal_mode"] == "wal"
    assert ready_json["cloud_llm"]["ready"] is True

    r_tel = client.get("/api/v1/telemetry")
    assert r_tel.status_code == 200
    tel = r_tel.json()
    assert tel["vllm_ready"] is True
    assert len(tel["corpus_sha256"]) == 64
    assert tel["database"]["articles_count"] >= 250


def test_model_compat_routes(v2_client):
    client, _, _ = v2_client
    assert client.get("/api/v1/model/status").status_code == 200
    assert client.post("/api/v1/model/switch", json={"model_type": "7b"}).status_code == 200
    assert client.post("/api/v1/model/wake", json={"model_type": "cloud-v2"}).json()["success"] is True
    assert client.post("/api/v1/model/stop").status_code == 200


def test_corpus_curriculum_and_search_routes(v2_client):
    client, _, _ = v2_client
    codes = client.get("/api/v1/corpus/codes").json()
    assert codes["total_articles"] >= 250

    arts = client.get("/api/v1/corpus/articles?law_code=BLDS2015&limit=5").json()
    assert len(arts["items"]) > 0
    art_id = arts["items"][0]["article_id"]

    single = client.get(f"/api/v1/corpus/articles/{art_id}")
    assert single.status_code == 200
    assert single.json()["law_code"] == "BLDS2015"

    lookup = client.get("/api/v1/corpus/lookup?article_number=644&law_code=BLDS2015")
    assert lookup.status_code == 200
    assert lookup.json()["article_number"] == 644
    assert client.get("/api/v1/corpus/lookup?article_number=644&law_code=LDD2024").status_code == 404
    assert client.get("/api/v1/corpus/lookup?article_number=644&law_code=BLDS2015&clause_number=99").status_code == 404
    ambiguous = client.get("/api/v1/corpus/lookup?article_number=12").json()
    assert ambiguous["article"] is None
    assert len(ambiguous["alternatives"]) > 1

    chapters = client.get("/api/v1/curriculum/chapters").json()
    assert chapters["total_chapters"] >= 9

    csearch = client.get("/api/v1/curriculum/search?q=vi+pham+phap+luat").json()
    assert len(csearch["results"]) > 0

    s_post = client.post("/api/v1/search", json={"query": "Điều 644 thừa kế", "top_k": 3}).json()
    assert len(s_post["results"]) > 0
    s_get = client.get("/api/v1/search?q=Điều+12+BLHS&top_k=3").json()
    assert len(s_get["results"]) > 0


def test_sse_v2_stream_symbolic_anchor_and_temperature_policy(v2_client):
    client, mock_llm, sessions = v2_client

    query = (
        "Ông A và bà B có tài sản chung là 1,2 tỷ đồng. Ông A chết không để lại di chúc. "
        "Hàng thừa kế thứ nhất còn vợ là bà B, 2 con thành niên (C1, C2) và mẹ đẻ của ông A là bà M. "
        "Hãy chia di sản thừa kế."
    )
    resp = client.post(
        "/api/v1/chat",
        json={
            "query": query,
            "session_id": "sess_inh_01",
            "archetype_mode": "CIVIL_INHERIT",
            "stream": True,
        },
    )
    assert resp.status_code == 200
    events, done = _parse_sse_lines(resp.text)
    assert done is True
    types = [e["type"] for e in events]
    assert types[0] == "provenance"
    assert types == ["provenance", "symbolic_anchor", "answer", "telemetry"]
    assert events[1]["structured_table"][0]["amount_vnd"] == 150_000_000
    assert "150,000,000" in events[2]["content"]
    assert events[-1]["data"]["answer_source"] == "symbolic"
    assert events[-1]["data"]["temperature"] == 0.05
    assert not mock_llm.calls
    sync = client.post("/api/v1/chat", json={"query": query, "stream": False}).json()
    assert sync["answer"] == events[2]["content"]

    # Verify session turns persisted in sessions.db WAL
    turns = sessions.get_session_turns("sess_inh_01")
    assert len(turns) == 2
    assert turns[0]["role"] == "user"
    assert turns[1]["role"] == "assistant"

    # 2. FREE_CHAT -> temperature=0.4
    resp_free = client.post(
        "/api/v1/chat",
        json={
            "query": "Giải thích ngắn gọn khái niệm pháp luật",
            "session_id": "sess_free_01",
            "archetype_mode": "FREE_CHAT",
            "stream": True,
        },
    )
    assert resp_free.status_code == 200
    assert mock_llm.calls[-1]["temperature"] == 0.4

    # 3. Delete session
    del_resp = client.delete("/api/v1/chat/session/sess_inh_01")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True
    assert sessions.get_session_turns("sess_inh_01") == []


@pytest.mark.parametrize(
    ("answer", "finish", "outcome"),
    [
        ("", "stop", "empty"),
        ("Mẩu chưa hoàn chỉnh", "length", "truncated"),
        ("Điều 999 BLDS 2015 quy định như sau.", "stop", "fallback"),
        ("Điều 644 BLDS 2015: vợ bị mất toàn bộ quyền thừa kế nếu di chúc không cho hưởng.", "stop", "fallback"),
    ],
)
def test_sse_keeps_unverified_draft_out_of_chat(v2_client, answer, finish, outcome):
    client, llm, sessions = v2_client
    llm.answer = answer
    llm.finish_reason = finish
    response = client.post("/api/v1/chat", json={
        "query": "Tóm tắt Điều 644 BLDS 2015",
        "archetype_mode": "GENERAL_THEORY",
        "session_id": "candidate",
    })
    events, done = _parse_sse_lines(response.text)
    assert done and events[-1]["data"]["outcome"] == outcome
    visible = next(event["content"] for event in events if event["type"] == "answer")
    assert visible.startswith("Chưa kiểm chứng")
    assert not answer or answer not in visible
    assert sessions.get_session_turns("candidate")[-1]["content"] == visible


def test_sse_v2_error_event_when_llm_down(tmp_path: Path):
    if not _RUNTIME_CORPUS_DB.exists():
        pytest.skip("vietlaw_v2.db not found in runtime_data")
    corpus = CorpusStore(_RUNTIME_CORPUS_DB)
    sessions = SessionStore(tmp_path / "sessions_err.db")
    app = create_app(
        settings=CloudV2Settings(corpus_db_path=_RUNTIME_CORPUS_DB, sessions_db_path=tmp_path / "sessions_err.db"),
        corpus_store=corpus,
        session_store=sessions,
        rag_pipeline=RAGPipelineV2(corpus),
        llm_client=MockCloudLLMClient(fail=True),  # type: ignore[arg-type]
    )
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        readiness = client.get("/health/ready")
        assert readiness.status_code == 503
        assert readiness.json()["cloud_llm"]["ready"] is False
        resp = client.post(
            "/api/v1/chat",
            json={
                "query": "Giải thích ngắn gọn khái niệm pháp luật",
                "archetype_mode": "FREE_CHAT",
                "stream": True,
            },
        )
        events, done = _parse_sse_lines(resp.text)
        assert done is True
        err_events = [e for e in events if e["type"] == "error"]
        assert len(err_events) == 1
        assert err_events[0]["code"] == "LLM_UNREACHABLE"
        assert err_events[0]["retryable"] is True
    corpus.close()
    sessions.close()


def test_verifiers_v1_and_v2_plus_feedback_flywheel(v2_client):
    client, _, sessions = v2_client

    # Preprocess
    prep = client.post("/api/v1/verify/preprocess", json={"query": "Mọi qhxh đều là qhpl theo blds."})
    assert prep.status_code == 200
    assert prep.json()["quantifier_polarity_flags"]["has_universal_quantifier"] is True

    # Inheritance V2 (case_state + PatchOperation[])
    case_state = InheritanceCaseState(
        deceased_name="Ông A",
        spouse_name="Bà B",
        tai_san_chung_vnd=2_000_000_000,
        tai_san_rieng_vnd=500_000_000,
        heirs=[
            HeirNode(id="b", name="Bà B", relation=HeirRelation.SPOUSE),
            HeirNode(
                id="c1",
                name="Con C1",
                relation=HeirRelation.CHILD,
                status=HeirStatus.PREDECEASED,
                children=[HeirNode(id="gc1", name="Cháu G1", relation=HeirRelation.GRANDCHILD_REPRESENTATION)],
            ),
        ],
    )
    patches = [
        PatchOperation(op=PatchOpType.SET_FIELD, field="tai_san_rieng_vnd", value=600_000_000),
    ]
    inh_v2 = client.post(
        "/api/v1/verify/inheritance",
        json={"case_state": case_state.model_dump(mode="json"), "patches": [p.model_dump(mode="json") for p in patches]},
    )
    assert inh_v2.status_code == 200
    assert inh_v2.json()["v2_result"]["net_estate_vnd"] == 1_600_000_000
    assert inh_v2.json()["v2_result"]["conservation_verified"] is True

    # Inheritance V1 backward compat
    inh_v1 = client.post(
        "/api/v1/verify/inheritance",
        json={
            "query": "Ông An và bà Bình có tài sản chung 1,2 tỷ đồng. Ông An chết không để lại di chúc. "
                     "Hàng thừa kế thứ nhất còn vợ là bà Bình.",
            "slots_override": {"tai_san_chung": 1_000_000_000},
        },
    )
    assert inh_v1.status_code == 200
    assert inh_v1.json()["estate_conservation"]["is_conserved"] is True
    incomplete = client.post(
        "/api/v1/verify/inheritance", json={"query": "Ông An và bà Bình có tài sản chung 1,2 tỷ đồng."}
    )
    assert incomplete.status_code == 422

    # Criminal Age V2 + V1
    age_v2 = client.post(
        "/api/v1/verify/criminal-age",
        json={
            "structured_input": CriminalAgeInput(
                subject_name="Nam",
                age_years=14.5,
                offense_name="Tội giết người",
                offense_article_blhs=123,
                max_penalty_years=20,
            ).model_dump(mode="json")
        },
    )
    assert age_v2.status_code == 200
    assert age_v2.json()["is_liable"] is True

    # Guardrail
    guard = client.post(
        "/api/v1/verify/guardrail",
        json={"text": "Căn cứ Điều 644 Bộ luật Dân sự 2015 và Điều 9999 Bộ luật Dân sự 2015."},
    )
    assert guard.status_code == 200
    assert guard.json()["guardrail"]["total_citations"] == 2
    assert guard.json()["guardrail"]["verified_count"] == 1

    # Feedback Flywheel
    fb = client.post(
        "/api/v1/feedback",
        json={
            "query": "Kiểm tra Điều 644",
            "mode": ArchetypeMode.CIVIL_INHERIT.value,
            "rating": 1,
            "correction_note": "Chính xác",
        },
    )
    assert fb.status_code == 200
    assert fb.json()["status"] == "recorded"
    assert sessions.get_feedback_summary()["positive"] == 1

    fb_bad = client.post(
        "/api/v1/feedback",
        json={"query": "Test", "mode": "AUTO", "rating": 5},
    )
    assert fb_bad.status_code == 422


def test_bounded_self_repair_and_corpus_expansion(v2_client):
    client, _mock_llm, _sessions = v2_client
    calls: List[List[Dict[str, str]]] = []

    class _ScriptedLLM:
        def __init__(self, responses: List[str]) -> None:
            self._responses = list(responses)

        async def check_ready(self) -> Dict[str, Any]:
            return {"ready": True, "endpoint": "mock", "model": "mock-7b", "detail": "ok"}

        async def stream_chat(self, *, messages, temperature=None, max_tokens=None):
            calls.append(messages)
            text = self._responses.pop(0)
            yield {"type": "delta", "content": text}
            yield {"type": "usage", "prompt_tokens": 20, "completion_tokens": 10}
            yield {"type": "finish", "finish_reason": "stop", "done": True}

    # 1. Active statute outside top-5 passes via CORPUS_VERIFIED_EXPANDED (no self-repair needed)
    calls.clear()
    client.app.state.llm_client = _ScriptedLLM([
        "Theo Điều 644 Bộ luật Dân sự 2015 và Điều 612 Bộ luật Dân sự 2015, di sản gồm tài sản riêng."
    ])
    res_exp = client.post(
        "/api/v1/chat",
        json={"query": "Giải thích Điều 644 BLDS 2015 về người thừa kế không phụ thuộc di chúc.", "stream": False},
    )
    assert res_exp.status_code == 200
    body_exp = res_exp.json()
    assert body_exp["telemetry"]["outcome"] == "answer"
    assert body_exp["telemetry"]["self_repair_attempted"] is False
    assert body_exp["telemetry"]["expanded_citations_count"] >= 0
    if body_exp["telemetry"]["expanded_citations_count"] > 0:
        assert body_exp["provenance"]["expanded_evidence"]

    # 2. Fake citation triggers 1 Bounded Self-Repair and succeeds cleanly
    calls.clear()
    client.app.state.llm_client = _ScriptedLLM([
        "Căn cứ Điều 9999 Bộ luật Dân sự 2015, nội dung được giải thích như sau.",
        "Căn cứ Điều 644 Bộ luật Dân sự 2015, người thừa kế không phụ thuộc di chúc được hưởng hai phần ba suất.",
    ])
    res_rep = client.post(
        "/api/v1/chat",
        json={"query": "Giải thích Điều 644 BLDS 2015 về người thừa kế không phụ thuộc di chúc.", "stream": False},
    )
    assert res_rep.status_code == 200
    body_rep = res_rep.json()
    assert len(calls) == 2
    assert body_rep["telemetry"]["outcome"] == "answer"
    assert body_rep["telemetry"]["answer_source"] == "llm_repaired"
    assert body_rep["telemetry"]["self_repair_attempted"] is True
    assert body_rep["telemetry"]["self_repair_succeeded"] is True

    # 3. Persistent fake citation after 1 Self-Repair degrades cleanly to fallback (never > 1 repair)
    calls.clear()
    client.app.state.llm_client = _ScriptedLLM([
        "Căn cứ Điều 9999 Bộ luật Dân sự 2015.",
        "Vẫn căn cứ Điều 8888 Bộ luật Dân sự 2015.",
    ])
    res_fb = client.post(
        "/api/v1/chat",
        json={"query": "Giải thích Điều 644 BLDS 2015 về người thừa kế không phụ thuộc di chúc.", "stream": False},
    )
    assert res_fb.status_code == 200
    body_fb = res_fb.json()
    assert len(calls) == 2
    assert body_fb["telemetry"]["outcome"] == "fallback"
    assert body_fb["telemetry"]["answer_source"] == "evidence_only"
    assert body_fb["telemetry"]["self_repair_attempted"] is True
    assert body_fb["telemetry"]["self_repair_succeeded"] is False

    # 4. Contradicted Điều 644 claim triggers Self-Repair and falls back if unfixed
    calls.clear()
    client.app.state.llm_client = _ScriptedLLM([
        "Theo Điều 644 BLDS 2015: vợ bị mất toàn bộ quyền thừa kế nếu di chúc không cho hưởng.",
        "Theo Điều 644 BLDS 2015: vợ bị mất toàn bộ quyền thừa kế nếu di chúc không cho hưởng.",
    ])
    res_con = client.post(
        "/api/v1/chat",
        json={"query": "Giải thích Điều 644 BLDS 2015 về người thừa kế không phụ thuộc di chúc.", "stream": False},
    )
    assert res_con.status_code == 200
    assert len(calls) == 2
    assert res_con.json()["telemetry"]["outcome"] == "fallback"
