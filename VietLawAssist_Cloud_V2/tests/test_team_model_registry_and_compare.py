"""Tests for Team Model Registry, ModelProfile prompt adapters, and Dynamic 2-4 Model Compare."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient, CloudLLMError
from VietLawAssist_Cloud_V2.backend.model_registry import (
    DEFAULT_XML_4PART_SYSTEM_PROMPT,
    ModelProfile,
    RegisteredModelSpec,
    build_profiled_messages,
    make_xml_4part_profile,
    slice_evidence_bundle,
    strip_reasoning_blocks,
)
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2

_RUNTIME_CORPUS_DB = Path(__file__).resolve().parent.parent / "runtime_data" / "vietlaw_v2.db"
_ADMIN_SECRET = "test-admin-secret-team-registry"


def _dummy_bundle() -> EvidenceBundle:
    docs = [
        RetrievedDoc(
            doc_id=f"BLDS2015_ART_{i}",
            doc_type="article",
            law_code="BLDS_2015",
            law_name="Bộ luật Dân sự 2015",
            article_number=i,
            chapter="Chương I",
            chapter_number=1,
            title=f"Điều {i}",
            content=f"Nội dung mẫu Điều {i} Bộ luật Dân sự 2015. " * 20,
        )
        for i in range(1, 6)
    ]
    return EvidenceBundle(
        query="Test",
        mode=ArchetypeMode.FREE_CHAT,
        evidence=docs,
        formatted_context="RAW_CONTEXT",
        corpus_sha256="dummy_sha",
        abstain=AbstainDecision(
            should_abstain=False,
            reason=AbstainReason.PASS_EVIDENCE,
            message_vi="OK",
        ),
    )


def test_profiled_messages_xml_4part_and_raw_and_slice() -> None:
    bundle = _dummy_bundle()
    prof = make_xml_4part_profile()
    sliced = slice_evidence_bundle(
        bundle,
        top_k=prof.rag_top_k,
        max_chars=prof.rag_max_context_chars,
        use_rag=prof.use_rag,
    )
    assert len(sliced.evidence) == 3
    assert len(sliced.formatted_context) <= prof.rag_max_context_chars

    history = [
        {"role": "user", "content": "Hỏi cũ 1"},
        {"role": "assistant", "content": "Đáp cũ 1"},
        {"role": "user", "content": "Hỏi cũ 2"},
        {"role": "assistant", "content": "Đáp cũ 2"},
    ]
    msgs = build_profiled_messages(
        query="Hỏi mới về Điều 21?",
        mode=ArchetypeMode.FREE_CHAT,
        evidence_bundle=sliced,
        symbolic_anchor=None,
        profile=prof,
        history=history,
    )
    assert msgs[0]["role"] == "system"
    assert msgs[0]["content"] == DEFAULT_XML_4PART_SYSTEM_PROMPT
    # max_history_turns=1 -> only 2 history messages retained
    assert len(msgs) == 4
    assert msgs[1]["content"] == "Hỏi cũ 2"
    assert msgs[-1]["role"] == "user"
    assert "<context>" in msgs[-1]["content"]
    assert "<user_query>\nHỏi mới về Điều 21?\n</user_query>" in msgs[-1]["content"]

    raw_prof = ModelProfile(prompt_format="raw", use_rag=False, custom_system_prompt="")
    raw_sliced = slice_evidence_bundle(bundle, top_k=2, max_chars=500, use_rag=False)
    assert raw_sliced.evidence == []
    assert raw_sliced.formatted_context == ""
    raw_msgs = build_profiled_messages(
        query="Câu hỏi raw",
        mode=ArchetypeMode.FREE_CHAT,
        evidence_bundle=raw_sliced,
        symbolic_anchor=None,
        profile=raw_prof,
    )
    assert raw_msgs == [{"role": "user", "content": "Câu hỏi raw"}]
    assert strip_reasoning_blocks("<think>abc</think>Trả lời", prof) == "Trả lời"


def test_cloud_llm_client_chat_sync_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("model") == "fail-model":
                return httpx.Response(503, text="Backend unavailable")
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "Kết quả đồng bộ OK"}}]},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = CloudLLMClient("http://mock.local/v1", "pbl6e-3b", api_key="secret", transport=transport)
    out = client.chat_sync([{"role": "user", "content": "Hi"}])
    assert out == "Kết quả đồng bộ OK"

    bad_client = CloudLLMClient("http://mock.local/v1", "fail-model", transport=transport)
    with pytest.raises(CloudLLMError) as exc_info:
        bad_client.chat_sync([{"role": "user", "content": "Hi"}])
    assert exc_info.value.code == "LLM_HTTP_503"


def test_ops_store_custom_model_crud_and_secret_masking() -> None:
    store = OpsStore({}, {}, {}, admin_secret=_ADMIN_SECRET)
    saved = store.upsert_custom_model(
        {
            "id": "team-pbl6e-3b",
            "label": "Nhóm 3B (pbl6e)",
            "author": "NhtPhmm56mm",
            "base_model": "Qwen/Qwen2.5-3B-Instruct",
            "base_url": "https://pre-train--vietlaw-team-3b.modal.run/v1/",
            "served_model_name": "pbl6e-3b",
            "api_key": "super-secret-bearer-token",
            "visibility": "pro_admin",
            "profile": make_xml_4part_profile().model_dump(),
        }
    )
    assert "api_key" not in saved
    assert saved["has_api_key"] is True
    assert saved["base_url"] == "https://pre-train--vietlaw-team-3b.modal.run/v1"

    # Updating without api_key preserves existing secret
    updated = store.upsert_custom_model(
        {
            "id": "team-pbl6e-3b",
            "label": "Nhóm 3B v2",
            "base_url": "https://pre-train--vietlaw-team-3b.modal.run/v1",
            "served_model_name": "pbl6e-3b",
            "visibility": "pro_admin",
        }
    )
    assert updated["label"] == "Nhóm 3B v2"
    assert updated["has_api_key"] is True
    internal = store.get_custom_model("team-pbl6e-3b", include_secrets=True)
    assert internal is not None
    assert internal["api_key"] == "super-secret-bearer-token"

    # Visibility filtering
    assert store.list_visible_models(plan="FREE", is_admin=False) == [
        m for m in store.list_visible_models(plan="FREE", is_admin=False) if not m["is_custom"]
    ]
    assert any(m["id"] == "team-pbl6e-3b" for m in store.list_visible_models(plan="PRO", is_admin=False))
    assert any(m["id"] == "team-pbl6e-3b" for m in store.list_visible_models(plan="FREE", is_admin=True))

    assert store.delete_custom_model("team-pbl6e-3b") is True
    assert store.get_custom_model("team-pbl6e-3b") is None


class _MockBuiltInLLM:
    def __init__(self, label: str) -> None:
        self.label = label
        self.calls: List[Dict[str, Any]] = []

    async def check_ready(self) -> Dict[str, Any]:
        return {"ready": True, "model": self.label, "served_models": [self.label], "detail": "OK"}

    def chat_sync(self, messages: List[Dict[str, str]], *, temperature: float = 0.0, max_tokens: int = 1400) -> str:
        self.calls.append({"messages": messages})
        return f"**{self.label}:** Đúng theo Điều 21 Bộ luật Dân sự 2015."

    async def stream_chat(
        self, *, messages: List[Dict[str, str]], temperature: float, max_tokens: int = 2048
    ) -> AsyncIterator[Dict[str, Any]]:
        self.calls.append({"messages": messages})
        yield {"type": "delta", "content": f"**{self.label}:** Đúng theo Điều 21 Bộ luật Dân sự 2015."}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


class _CountingRAG(RAGPipelineV2):
    def __init__(self, store: CorpusStore) -> None:
        super().__init__(store)
        self.retrieve_count = 0

    def retrieve(self, query: str, mode: Any = None, top_k: int = 6, **kwargs: Any) -> EvidenceBundle:
        self.retrieve_count += 1
        return super().retrieve(query, mode=mode, top_k=top_k, **kwargs)


def test_dynamic_compare_visibility_shared_rag_and_partial_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not _RUNTIME_CORPUS_DB.exists():
        pytest.skip("vietlaw_v2.db not found in runtime_data")

    corpus = CorpusStore(_RUNTIME_CORPUS_DB)
    sessions = SessionStore(tmp_path / "sessions_team.db")
    rag_primary = _CountingRAG(corpus)
    llm_7b = _MockBuiltInLLM("7b")
    llm_14b = _MockBuiltInLLM("14b")

    settings = CloudV2Settings(
        corpus_db_path=_RUNTIME_CORPUS_DB,
        sessions_db_path=tmp_path / "sessions_team.db",
        load_neural_models=False,
    )
    app = create_app(
        settings=settings,
        corpus_store=corpus,
        session_store=sessions,
        rag_pipeline=rag_primary,
        llm_client=llm_14b,
        model_backends={
            "vietlaw-7b": {"rag_pipeline": rag_primary, "llm_client": llm_7b, "model_name": "vietlaw-7b", "label": "7B"},
            "vietlaw-14b": {"rag_pipeline": rag_primary, "llm_client": llm_14b, "model_name": "vietlaw-14b", "label": "14B"},
        },
    )
    ops_store = OpsStore({}, {}, {}, admin_secret=_ADMIN_SECRET)
    register_ops_routes(app, ops_store)

    recorded_team_payloads: List[Dict[str, Any]] = []

    def mock_chat_sync(self: CloudLLMClient, messages: List[Dict[str, str]], **kwargs: Any) -> str:
        if self.model == "down-7b":
            raise CloudLLMError("LLM_UNREACHABLE", "Connection refused")
        recorded_team_payloads.append({"model": self.model, "messages": messages})
        return (
            "### 1. Tóm tắt vấn đề pháp lý\nTest.\n"
            "### 2. Căn cứ pháp lý\n- Điều 21 Bộ luật Dân sự 2015\n"
            "### 3. Phân tích chi tiết từng ý\nPhân tích.\n"
            "### 4. Kết luận\nĐúng."
        )

    async def mock_check_ready(self: CloudLLMClient, **kwargs: Any) -> Dict[str, Any]:
        return {"ready": True, "endpoint": self.base_url, "model": self.model, "served_models": [self.model], "detail": "OK"}

    monkeypatch.setattr(CloudLLMClient, "chat_sync", mock_chat_sync)
    monkeypatch.setattr(CloudLLMClient, "check_ready", mock_check_ready)

    with TestClient(app) as client, TestClient(app) as user_client:
        # Admin login + register 2 team models (one online, one offline)
        assert client.post("/api/v1/admin/login", json={"password": _ADMIN_SECRET}).status_code == 200
        r_add1 = client.post(
            "/api/v1/admin/models",
            json={
                "id": "team-pbl6e-3b",
                "label": "Nhóm 3B (pbl6e)",
                "base_url": "https://pre-train--vietlaw-team-3b.modal.run/v1",
                "served_model_name": "pbl6e-3b",
                "api_key": "k-secret",
                "visibility": "pro_admin",
                "profile": make_xml_4part_profile().model_dump(),
            },
        )
        assert r_add1.status_code == 200
        assert "api_key" not in r_add1.json()["model"]

        r_add2 = client.post(
            "/api/v1/admin/models",
            json={
                "id": "team-down-7b",
                "label": "Nhóm 7B (Offline)",
                "base_url": "https://pre-train--vietlaw-team-7b.modal.run/v1",
                "served_model_name": "down-7b",
                "visibility": "pro_admin",
                "profile": make_xml_4part_profile().model_dump(),
            },
        )
        assert r_add2.status_code == 200

        # Admin probe works
        r_probe = client.post("/api/v1/admin/models/team-pbl6e-3b/probe")
        assert r_probe.status_code == 200
        assert r_probe.json()["ok"] is True

        # Register a FREE user (separate client so admin cookie is not mixed)
        assert user_client.post("/api/v1/auth/register", json={"username": "freeuser1", "password": "password123"}).status_code == 200
        me_free = user_client.get("/api/v1/auth/me").json()
        assert not any(m["is_custom"] for m in me_free["available_models"])

        # FREE user cannot invoke pro_admin team model
        r_free_chat = user_client.post("/api/v1/chat", json={"query": "Điều 21 BLDS", "model_type": "team-pbl6e-3b", "stream": False})
        assert r_free_chat.status_code == 403

        # Upgrade user to PRO
        assert client.post(
            "/api/v1/admin/users/freeuser1/plan",
            json={"plan": "PRO", "grant_cycle_credits": True, "duration_days": 30, "note": "test"},
        ).status_code == 200

        me_pro = user_client.get("/api/v1/auth/me").json()
        assert any(m["id"] == "team-pbl6e-3b" for m in me_pro["available_models"])

        # PRO user runs 4-model compare (one model fails, others succeed; RAG called ONCE)
        r_cmp = user_client.post(
            "/api/v1/chat/compare",
            json={
                "query": "Nhận định: Người từ đủ 6 tuổi đến chưa đủ 15 tuổi tự xác lập mọi giao dịch dân sự?",
                "model_keys": ["vietlaw-7b", "vietlaw-14b", "team-pbl6e-3b", "team-down-7b"],
            },
        )
        assert r_cmp.status_code == 200
        payload = r_cmp.json()
        assert rag_primary.retrieve_count == 1
        assert len(payload["results"]) == 4
        assert payload["left_7b"]["model_key"] == "vietlaw-7b"
        assert payload["right_14b"]["model_key"] == "vietlaw-14b"

        by_key = {r["model_key"]: r for r in payload["results"]}
        assert by_key["team-pbl6e-3b"]["status"] == "answer"
        assert by_key["team-pbl6e-3b"]["prompt_format"] == "xml_context_4part"
        assert by_key["team-pbl6e-3b"]["verified_citations_count"] >= 1
        assert by_key["team-down-7b"]["status"] == "error"

        # Verify XML <context> format was sent to team-pbl6e-3b
        assert len(recorded_team_payloads) == 1
        sent_msgs = recorded_team_payloads[0]["messages"]
        assert "<system_instruction>" in sent_msgs[0]["content"]
        assert "<context>" in sent_msgs[-1]["content"]
        assert "<user_query>" in sent_msgs[-1]["content"]
