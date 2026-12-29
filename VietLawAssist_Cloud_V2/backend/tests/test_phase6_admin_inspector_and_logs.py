from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore


class _FakeLLM:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def check_ready(self) -> Dict[str, Any]:
        return {"ready": True, "model": "fake-awq", "served_models": ["fake-awq"], "detail": "ok"}

    def chat_sync(
        self, messages: List[Dict[str, str]], *, temperature: float = 0.05, max_tokens: int = 1400
    ) -> str:
        if self.fail:
            raise RuntimeError("ReadTimeout from simulated worker")
        return "Sai. Không phải mọi hành vi trái pháp luật đều là vi phạm pháp luật vì cần đủ 4 yếu tố cấu thành."


def _build_app(tmp_path: Path, *, fail_llm: bool = False):
    repo_root = Path(__file__).resolve().parents[2]
    corpus_db = repo_root / "runtime_data" / "vietlaw_v2.db"
    if not corpus_db.exists():
        pytest.skip("vietlaw_v2.db not present")
    settings = CloudV2Settings(
        vllm_model="fake-awq",
        model_first=True,
        legacy_evidence_rules=False,
        hybrid_symbolic_parser=True,
        v3_enabled=False,
        load_neural_models=False,
        corpus_db_path=corpus_db,
        sessions_db_path=tmp_path / "sessions.db",
        dense_index_dir=repo_root / "runtime_data" / "indices",
        frontend_dist_dir=tmp_path / "no_dist",
    )
    app = create_app(settings=settings, llm_client=_FakeLLM(fail=fail_llm))
    app.state.allowed_origins = ("http://testserver",)
    ops = OpsStore({}, {}, {}, admin_secret="super_secret_admin_123")
    register_ops_routes(app, ops)
    return app, ops


def test_normalize_team_model_authors_and_humanize_error_detail(tmp_path: Path) -> None:
    _, ops = _build_app(tmp_path)
    ops._set(
        ops._config,
        "custom_models",
        {
            "team-pbl6e-3b": {
                "id": "team-pbl6e-3b",
                "label": "VietLaw 3B - beta",
                "author": "NhtPhmm56mm",
                "base_model": "Qwen/Qwen2.5-3B-Instruct",
                "transport": "openai_http",
                "base_url": "https://example.com/v1",
                "served_model_name": "pbl6e-3b",
                "visibility": "pro_admin",
                "enabled": True,
                "credit_cost": 1,
            },
            "team-thanh-7b": {
                "id": "team-thanh-7b",
                "label": "VietLaw 7B - beta",
                "author": "huybong",
                "base_model": "Qwen/Qwen2.5-7B-Instruct",
                "transport": "openai_http",
                "base_url": "https://example.com/v1",
                "served_model_name": "thanh-7b",
                "visibility": "pro_admin",
                "enabled": True,
                "credit_cost": 1,
            },
        },
    )
    models = {m["id"]: m for m in ops.list_custom_models()}
    assert models["team-pbl6e-3b"]["author"] == "nhatpham"
    assert models["team-thanh-7b"]["author"] == "phuthanh"

    ops.record_error(500, "/api/v1/chat", "127.0.0.1", "u1", "unhandled errors in a TaskGroup (1 sub-exception)")
    ops.record_error(504, "/api/v1/chat", "127.0.0.1", "u1", "httpx.ReadTimeout: timed out")
    errs = ops._get(ops._stats, "recent_errors", [])
    assert errs[-2]["detail"] == "Lỗi xử lý đồng thời trên máy chủ"
    assert errs[-1]["detail"] == "Hết thời gian phản hồi từ máy chủ AI"


def test_pipeline_trace_single_compare_and_refund(tmp_path: Path) -> None:
    app, ops = _build_app(tmp_path)
    with TestClient(app, base_url="http://testserver") as client:
        hdr = {"Origin": "http://testserver"}

        # Unauthenticated -> 401
        r_unauth = client.post(
            "/api/v1/admin/pipeline-trace",
            json={"query": "Test", "model_keys": ["vietlaw-7b"]},
            headers=hdr,
        )
        assert r_unauth.status_code == 401

        # Seed reviewer user with 10 credits
        ops.register_user("trace_reviewer", "TracePass1!", ip="127.0.0.1")
        ops.set_user_role("trace_reviewer", "reviewer", actor="super_admin")
        ops.adjust_credits("trace_reviewer", 5, actor="super_admin", note="Seed")
        u0 = ops.get_user("trace_reviewer")
        assert u0 is not None
        start_credits = int(u0["credits"])

        assert client.post(
            "/api/v1/admin/login",
            json={"username": "trace_reviewer", "password": "TracePass1!"},
            headers=hdr,
        ).status_code == 200

        # Single model trace -> deducts 1 credit & returns 7 ordered steps
        r_single = client.post(
            "/api/v1/admin/pipeline-trace",
            json={
                "query": "Nhận định: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
                "archetype_mode": "TRUE_FALSE",
                "model_keys": ["vietlaw-7b"],
            },
            headers=hdr,
        )
        assert r_single.status_code == 200
        d1 = r_single.json()
        assert d1["credits_charged"] == 1
        assert d1["credits_remaining"] == start_credits - 1
        assert len(d1["results"]) == 1
        step_ids = [s["id"] for s in d1["results"][0]["steps"]]
        assert step_ids == [
            "preprocess",
            "rag_retrieve",
            "rerank_abstain",
            "symbolic",
            "llm_generate",
            "guardrail_repair",
            "final_output",
        ]
        for step in d1["results"][0]["steps"]:
            assert isinstance(step["input_vi"], str) and step["input_vi"].strip()
            assert isinstance(step["process_vi"], str) and step["process_vi"].strip()
            assert isinstance(step["output_vi"], str) and step["output_vi"].strip()
            assert isinstance(step["input_data"], dict)
            assert isinstance(step["output_data"], dict)

        # Compare 2 models -> deducts 3 credits & returns 2 branches
        r_cmp = client.post(
            "/api/v1/admin/pipeline-trace",
            json={
                "query": "Nhận định: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
                "archetype_mode": "TRUE_FALSE",
                "model_keys": ["vietlaw-7b", "vietlaw-14b"],
            },
            headers=hdr,
        )
        assert r_cmp.status_code == 200
        d2 = r_cmp.json()
        assert d2["credits_charged"] == 3
        assert d2["credits_remaining"] == start_credits - 4
        assert len(d2["results"]) == 2

    # Failing LLM refunds credits automatically
    app_fail, ops_fail = _build_app(tmp_path / "fail_case", fail_llm=True)
    with TestClient(app_fail, base_url="http://testserver") as client_f:
        hdr = {"Origin": "http://testserver"}
        ops_fail.register_user("trace_fail", "TracePass1!", ip="127.0.0.1")
        ops_fail.set_user_role("trace_fail", "reviewer", actor="super_admin")
        before = int(ops_fail.get_user("trace_fail")["credits"])
        assert client_f.post(
            "/api/v1/admin/login",
            json={"username": "trace_fail", "password": "TracePass1!"},
            headers=hdr,
        ).status_code == 200
        r_err = client_f.post(
            "/api/v1/admin/pipeline-trace",
            json={"query": "Giải thích Điều 12 BLHS 2015.", "model_keys": ["vietlaw-7b"]},
            headers=hdr,
        )
        assert r_err.status_code == 200
        df = r_err.json()
        assert df["credits_charged"] == 0
        assert df["credits_remaining"] == before
        assert df["results"][0]["status"] == "error"
