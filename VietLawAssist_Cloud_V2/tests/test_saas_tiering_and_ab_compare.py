"""Tests for SaaS 3-tier commercialization, billing orders, admin analytics, and 7B vs 14B A/B isolation."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

_RUNTIME_CORPUS_DB = Path(__file__).resolve().parent.parent / "runtime_data" / "vietlaw_v2.db"
_ADMIN_SECRET = "test-admin-secret-123"


class MockTierLLM:
    """Isolated mock LLM tracking exact calls per worker (7B vs 14B)."""

    def __init__(self, label: str, *, fail: bool = False) -> None:
        self.label = label
        self.fail = fail
        self.calls: List[Dict[str, Any]] = []

    async def check_ready(self) -> Dict[str, Any]:
        return {
            "ready": not self.fail,
            "endpoint": f"http://mock-{self.label}:8000/v1",
            "model": f"vietlaw-{self.label}",
            "served_models": [f"vietlaw-{self.label}"] if not self.fail else [],
            "detail": "OK" if not self.fail else "Down",
        }

    def chat_sync(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 1400,
    ) -> str:
        self.calls.append({"messages": messages, "temperature": temperature, "max_tokens": max_tokens})
        if self.fail:
            raise CloudLLMError("LLM_UNREACHABLE", f"{self.label} offline", retryable=True)
        return (
            f"**Kết luận ({self.label}):** Đúng theo Điều 21 Bộ luật Dân sự 2015. "
            "Người từ đủ 6 đến chưa đủ 15 tuổi khi xác lập giao dịch dân sự phục vụ nhu cầu sinh hoạt hàng ngày "
            "phù hợp với lứa tuổi thì không cần người đại diện theo pháp luật đồng ý."
        )

    async def stream_chat(
        self,
        *,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int = 2048,
    ) -> AsyncIterator[Dict[str, Any]]:
        self.calls.append({"messages": messages, "temperature": temperature})
        if self.fail:
            raise CloudLLMError("LLM_UNREACHABLE", f"{self.label} offline", retryable=True)
        yield {"type": "delta", "content": "<think>Suy nghĩ nội bộ</think>"}
        yield {"type": "delta", "content": f"**Kết luận ({self.label}):** "}
        yield {"type": "delta", "content": "Đúng theo Điều 21 Bộ luật Dân sự 2015."}
        yield {"type": "usage", "prompt_tokens": 50, "completion_tokens": 18}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


@pytest.fixture()
def saas_env(tmp_path: Path):
    if not _RUNTIME_CORPUS_DB.exists():
        pytest.skip("vietlaw_v2.db not found in runtime_data")

    corpus = CorpusStore(_RUNTIME_CORPUS_DB)
    sessions = SessionStore(tmp_path / "sessions_saas.db")
    rag_7b = RAGPipelineV2(corpus)
    rag_14b = RAGPipelineV2(corpus)
    llm_7b = MockTierLLM("7b")
    llm_14b = MockTierLLM("14b")

    settings = CloudV2Settings(
        corpus_db_path=_RUNTIME_CORPUS_DB,
        sessions_db_path=tmp_path / "sessions_saas.db",
        load_neural_models=False,
    )
    app = create_app(
        settings=settings,
        corpus_store=corpus,
        session_store=sessions,
        rag_pipeline=rag_14b,
        llm_client=llm_14b,
        model_backends={
            "vietlaw-7b": {
                "rag_pipeline": rag_7b,
                "llm_client": llm_7b,
                "model_name": "vietlaw-7b",
                "label": "VietLaw 7B Tiêu chuẩn",
            },
            "vietlaw-14b": {
                "rag_pipeline": rag_14b,
                "llm_client": llm_14b,
                "model_name": "vietlaw-14b",
                "label": "VietLaw 14B Chuyên sâu",
            },
        },
    )

    ops_store = OpsStore({}, {}, {}, admin_secret=_ADMIN_SECRET)
    warmup_calls: List[str] = []
    register_ops_routes(
        app,
        ops_store,
        trigger_warmup=lambda target="14b": warmup_calls.append(target),
        set_demo_mode=lambda enabled, mins, w14=True, w7=False: None,
    )

    with TestClient(app) as client:
        yield {
            "client": client,
            "ops": ops_store,
            "llm_7b": llm_7b,
            "llm_14b": llm_14b,
            "warmup_calls": warmup_calls,
        }


def _register_and_login(client: TestClient, username: str, password: str = "pass1234") -> Dict[str, Any]:
    res = client.post("/api/v1/auth/register", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["user"]


def _admin_login(client: TestClient) -> None:
    res = client.post("/api/v1/admin/login", json={"password": _ADMIN_SECRET})
    assert res.status_code == 200, res.text


def test_free_tier_entitlements_and_zero_cross_wakeup(saas_env: Dict[str, Any]) -> None:
    client: TestClient = saas_env["client"]
    llm_7b: MockTierLLM = saas_env["llm_7b"]
    llm_14b: MockTierLLM = saas_env["llm_14b"]

    user = _register_and_login(client, "free_student")
    assert user["plan"] == "FREE"
    assert user["credits"] == 5

    # 1. FREE cannot call 14B -> 403 plan_upgrade_required, credits untouched
    res_14b = client.post(
        "/api/v1/chat",
        json={"query": "Điều 21 Bộ luật Dân sự 2015 quy định gì?", "model_type": "vietlaw-14b"},
    )
    assert res_14b.status_code == 403
    assert res_14b.json()["code"] == "plan_upgrade_required"
    assert len(llm_14b.calls) == 0

    # 2. FREE cannot call A/B Compare -> 403 plan_upgrade_required
    res_cmp = client.post(
        "/api/v1/chat/compare",
        json={"query": "Điều 21 Bộ luật Dân sự 2015 quy định gì?"},
    )
    assert res_cmp.status_code == 403
    assert res_cmp.json()["code"] == "plan_upgrade_required"

    # 3. FREE calls 7B (stream=True) -> 200, deducts 1 credit, NEVER wakes 14B
    res_7b = client.post(
        "/api/v1/chat",
        json={"query": "Điều 21 Bộ luật Dân sự 2015 quy định gì?", "model_type": "vietlaw-7b", "stream": True},
    )
    assert res_7b.status_code == 200
    assert len(llm_7b.calls) == 1
    assert len(llm_14b.calls) == 0

    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["credits"] == 4


def test_plus_tier_14b_costs_2_credits_and_blocks_ab(saas_env: Dict[str, Any]) -> None:
    client: TestClient = saas_env["client"]
    llm_7b: MockTierLLM = saas_env["llm_7b"]
    llm_14b: MockTierLLM = saas_env["llm_14b"]

    _register_and_login(client, "plus_student")
    _admin_login(client)
    res_plan = client.post(
        "/api/v1/admin/users/plus_student/plan",
        json={"plan": "PLUS", "grant_cycle_credits": True, "duration_days": 30},
    )
    assert res_plan.status_code == 200
    assert res_plan.json()["user"]["plan"] == "PLUS"
    assert res_plan.json()["user"]["credits"] == 65  # 5 signup + 60 PLUS cycle

    res_cmp = client.post("/api/v1/chat/compare", json={"query": "Tuổi chịu TNHS?"})
    assert res_cmp.status_code == 403
    assert res_cmp.json()["code"] == "plan_upgrade_required"

    res_14b = client.post(
        "/api/v1/chat",
        json={"query": "Điều 21 Bộ luật Dân sự 2015 quy định gì?", "model_type": "vietlaw-14b"},
    )
    assert res_14b.status_code == 200
    assert len(llm_14b.calls) == 1
    assert len(llm_7b.calls) == 0

    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["credits"] == 63  # 65 - 2


def test_pro_tier_ab_compare_and_5xx_refund(saas_env: Dict[str, Any]) -> None:
    client: TestClient = saas_env["client"]
    llm_7b: MockTierLLM = saas_env["llm_7b"]
    llm_14b: MockTierLLM = saas_env["llm_14b"]

    _register_and_login(client, "pro_student")
    _admin_login(client)
    client.post(
        "/api/v1/admin/users/pro_student/plan",
        json={"plan": "PRO", "grant_cycle_credits": True, "duration_days": 30},
    )

    # Run A/B compare -> costs 3 credits and calls both 7B and 14B
    res_cmp = client.post(
        "/api/v1/chat/compare",
        json={"query": "Người từ đủ 6 đến chưa đủ 15 tuổi mua vở bằng tiền tiêu vặt có cần cha mẹ đồng ý không?"},
    )
    assert res_cmp.status_code == 200, res_cmp.text
    body = res_cmp.json()
    assert body["left_7b"]["model_key"] == "vietlaw-7b"
    assert body["right_14b"]["model_key"] == "vietlaw-14b"
    assert "7b" in body["left_7b"]["answer"]
    assert "14b" in body["right_14b"]["answer"]
    assert len(llm_7b.calls) == 1
    assert len(llm_14b.calls) == 1

    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["credits"] == 202  # 205 - 3

    # Simulate 503 when workers fail -> auto-refund 3 credits
    llm_7b.fail = True
    llm_14b.fail = True
    res_fail = client.post(
        "/api/v1/chat/compare",
        json={"query": "Câu hỏi test hoàn tiền 5xx"},
    )
    assert res_fail.status_code == 503
    me_after = client.get("/api/v1/auth/me").json()
    assert me_after["user"]["credits"] == 202  # refunded cleanly


def test_insufficient_credits_for_compare_returns_402(saas_env: Dict[str, Any]) -> None:
    client: TestClient = saas_env["client"]
    ops: OpsStore = saas_env["ops"]

    _register_and_login(client, "low_pro")
    ops.set_user_plan("low_pro", "PRO", grant_cycle_credits=False)
    ops.consume_credit("low_pro", cost=3, note="test")
    assert ops.get_user("low_pro")["credits"] == 2

    res = client.post("/api/v1/chat/compare", json={"query": "Test thiếu lượt A/B"})
    assert res.status_code == 402
    assert res.json()["code"] == "insufficient_credits"
    assert ops.get_user("low_pro")["credits"] == 2


def test_upgrade_order_flow_and_business_analytics(saas_env: Dict[str, Any]) -> None:
    client: TestClient = saas_env["client"]

    _register_and_login(client, "buyer_user")
    ord_res = client.post("/api/v1/billing/orders", json={"target_plan": "PRO", "payment_method": "vietqr_demo"})
    assert ord_res.status_code == 200
    order = ord_res.json()["order"]
    assert order["status"] == "PENDING"
    assert order["amount_vnd"] == 60000

    # Duplicate PENDING order for same target_plan -> idempotently returns existing order
    dup_res = client.post("/api/v1/billing/orders", json={"target_plan": "PRO"})
    assert dup_res.status_code == 200
    assert dup_res.json()["order"]["order_id"] == order["order_id"]

    _admin_login(client)
    rev_res = client.post(
        f"/api/v1/admin/orders/{order['order_id']}/review",
        json={"action": "approve", "note": "Đã nhận CK"},
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["order"]["status"] == "APPROVED"

    rev_again = client.post(
        f"/api/v1/admin/orders/{order['order_id']}/review",
        json={"action": "reject"},
    )
    assert rev_again.status_code == 409

    seed_blocked = client.post("/api/v1/admin/seed-demo-accounts")
    assert seed_blocked.status_code == 403
    assert client.patch("/api/v1/admin/config", json={"allow_demo_seed": True}).status_code == 200
    seed_res = client.post("/api/v1/admin/seed-demo-accounts")
    assert seed_res.status_code == 200
    assert {a["username"] for a in seed_res.json()["accounts"]} == {"demo_free", "demo_plus", "demo_pro"}

    dash = client.get("/api/v1/admin/dashboard").json()
    analytics = dash["business_analytics"]
    assert analytics["total_revenue_vnd"] == 60000
    assert analytics["orders_summary"]["approved"] == 1
    assert analytics["plan_distribution"]["PRO"] >= 2
    assert analytics["plan_distribution"]["PLUS"] >= 1
    assert analytics["plan_distribution"]["FREE"] >= 1
    assert "14b" in dash["gpu"]["workers"]
    assert "7b" in dash["gpu"]["workers"]


def test_lazy_expiry_downgrade_and_admin_config_validation(saas_env: Dict[str, Any]) -> None:
    client: TestClient = saas_env["client"]
    ops: OpsStore = saas_env["ops"]

    _register_and_login(client, "expiring_user")
    ops.set_user_plan("expiring_user", "PRO", grant_cycle_credits=True, duration_days=30)
    raw = ops._get(ops._users, "expiring_user")
    raw["plan_expires_at"] = time.time() - 10
    ops._set(ops._users, "expiring_user", raw)

    user = ops.get_user("expiring_user")
    assert user is not None
    assert user["plan"] == "FREE"
    assert user["credits"] == 205

    _admin_login(client)
    bad_cfg = client.patch("/api/v1/admin/config", json={"plus_credits": 0})
    assert bad_cfg.status_code == 422

    ok_cfg = client.patch("/api/v1/admin/config", json={"enable_14b_worker": False})
    assert ok_cfg.status_code == 200
    assert ok_cfg.json()["config"]["enable_14b_worker"] is False

    ops.set_user_plan("expiring_user", "PRO", grant_cycle_credits=False)
    res_disabled = client.post(
        "/api/v1/chat",
        json={"query": "Test khi tắt 14B", "model_type": "vietlaw-14b"},
    )
    assert res_disabled.status_code == 503
    assert res_disabled.json()["code"] == "model_disabled"


def test_tier_rate_limit_free_vs_pro(saas_env: Dict[str, Any]) -> None:
    client: TestClient = saas_env["client"]
    ops: OpsStore = saas_env["ops"]

    _register_and_login(client, "burst_free")
    for _ in range(3):
        r = client.post("/api/v1/chat", json={"query": "Điều 21 BLDS?", "model_type": "vietlaw-7b"})
        assert r.status_code == 200

    r4 = client.post("/api/v1/chat", json={"query": "Điều 21 BLDS?", "model_type": "vietlaw-7b"})
    assert r4.status_code == 429

    ops.set_user_plan("burst_free", "PRO", grant_cycle_credits=True)
    r5 = client.post("/api/v1/chat", json={"query": "Điều 21 BLDS?", "model_type": "vietlaw-7b"})
    assert r5.status_code == 200


def test_pure_asgi_streaming_deltas_and_dashboard_users_cache(saas_env: Dict[str, Any]) -> None:
    import json as _json

    client: TestClient = saas_env["client"]
    _register_and_login(client, "stream_student")

    res = client.post(
        "/api/v1/chat",
        json={"query": "Điều 21 Bộ luật Dân sự 2015 quy định gì?", "model_type": "vietlaw-7b", "stream": True},
    )
    assert res.status_code == 200
    events = []
    for line in res.text.splitlines():
        if not line.startswith("data: "):
            continue
        raw = line[6:].strip()
        if raw == "[DONE]":
            continue
        events.append(_json.loads(raw))

    types = [e.get("type") for e in events]
    assert "delta" in types
    assert "answer" in types
    assert types.index("delta") < types.index("answer")
    delta_text = "".join(e.get("content", "") for e in events if e.get("type") == "delta")
    assert "Suy nghĩ nội bộ" not in delta_text
    assert "<think>" not in delta_text
    assert "Điều 21 Bộ luật Dân sự 2015" in delta_text

    # Dashboard includes users list and invalidates cache immediately on mutation
    _admin_login(client)
    dash1 = client.get("/api/v1/admin/dashboard").json()
    assert "users" in dash1
    assert any(u["username"] == "stream_student" and u["credits"] == 4 for u in dash1["users"])

    topup_res = client.post("/api/v1/admin/users/stream_student/topup", json={"delta": 10, "note": "test cache"})
    assert topup_res.status_code == 200
    dash2 = client.get("/api/v1/admin/dashboard").json()
    assert any(u["username"] == "stream_student" and u["credits"] == 14 for u in dash2["users"])
