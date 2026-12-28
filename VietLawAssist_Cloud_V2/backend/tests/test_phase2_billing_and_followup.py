from __future__ import annotations

from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore


class _FakeLLM:
    async def check_ready(self) -> Dict[str, Any]:
        return {"ready": True, "model": "fake-awq", "served_models": ["fake-awq"], "detail": "ok"}

    async def stream_chat(
        self, *, messages: List[Dict[str, str]], temperature: float = 0.05, max_tokens: int = 1400
    ) -> AsyncIterator[Dict[str, Any]]:
        yield {"type": "delta", "content": "Phân tích chia di sản thừa kế theo Điều 651 BLDS 2015."}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


def _build_app(tmp_path: Path, *, inheritance_follow_up: bool = True):
    repo_root = Path(__file__).resolve().parents[2]
    corpus_db = repo_root / "runtime_data" / "vietlaw_v2.db"
    if not corpus_db.exists():
        pytest.skip("vietlaw_v2.db not present")
    settings = CloudV2Settings(
        vllm_model="fake-awq",
        model_first=True,
        legacy_evidence_rules=False,
        hybrid_symbolic_parser=True,
        inheritance_follow_up=inheritance_follow_up,
        v3_enabled=False,
        load_neural_models=False,
        corpus_db_path=corpus_db,
        sessions_db_path=tmp_path / "sessions.db",
        dense_index_dir=repo_root / "runtime_data" / "indices",
        frontend_dist_dir=tmp_path / "no_dist",
    )
    app = create_app(settings=settings, llm_client=_FakeLLM())
    app.state.allowed_origins = ("http://testserver",)
    ops = OpsStore({}, {}, {}, admin_secret="super_secret_admin_123")
    register_ops_routes(app, ops)
    return app, ops


def test_cancel_order_lifecycle_and_security(tmp_path: Path) -> None:
    app, ops = _build_app(tmp_path)
    with TestClient(app, base_url="http://testserver") as client:
        hdr = {"Origin": "http://testserver"}

        # Unauthenticated -> 401
        r_unauth = client.post("/api/v1/billing/orders/ORD_NONE/cancel", headers=hdr)
        assert r_unauth.status_code == 401

        # Register user A & create order
        assert client.post("/api/v1/auth/register", json={"username": "student_a", "password": "Password1!"}, headers=hdr).status_code == 200
        r_ord = client.post("/api/v1/billing/orders", json={"target_plan": "PLUS"}, headers=hdr)
        assert r_ord.status_code == 200
        order_id = r_ord.json()["order"]["order_id"]

        # CSRF check: mismatched Origin -> 403
        r_csrf = client.post(
            f"/api/v1/billing/orders/{order_id}/cancel",
            headers={"Origin": "http://evil.example"},
        )
        assert r_csrf.status_code == 403

        # Non-existent order -> 404
        r_404 = client.post("/api/v1/billing/orders/ORD_MISSING_999/cancel", headers=hdr)
        assert r_404.status_code == 404

        # Cancel by another user -> 403
        client_b = TestClient(app, base_url="http://testserver")
        assert client_b.post("/api/v1/auth/register", json={"username": "student_b", "password": "Password2!"}, headers=hdr).status_code == 200
        r_403 = client_b.post(f"/api/v1/billing/orders/{order_id}/cancel", headers=hdr)
        assert r_403.status_code == 403

        # Owner cancels PENDING order -> 200
        r_ok = client.post(f"/api/v1/billing/orders/{order_id}/cancel", headers=hdr)
        assert r_ok.status_code == 200
        cancelled = r_ok.json()["order"]
        assert cancelled["status"] == "CANCELLED"
        assert cancelled["admin_note"] == "Người dùng tự hủy đơn"

        # Cancelling again -> 409
        r_409 = client.post(f"/api/v1/billing/orders/{order_id}/cancel", headers=hdr)
        assert r_409.status_code == 409

        # Owner can create a fresh order after cancelling
        r_ord2 = client.post("/api/v1/billing/orders", json={"target_plan": "PRO"}, headers=hdr)
        assert r_ord2.status_code == 200
        order_id2 = r_ord2.json()["order"]["order_id"]
        ops.review_order(order_id2, "approve", "OK")

        # Cannot cancel an already APPROVED order -> 409
        r_409_approved = client.post(f"/api/v1/billing/orders/{order_id2}/cancel", headers=hdr)
        assert r_409_approved.status_code == 409


def test_inheritance_followup_missing_session_falls_back_cleanly(tmp_path: Path) -> None:
    app, _ = _build_app(tmp_path, inheritance_follow_up=True)
    with TestClient(app, base_url="http://testserver") as client:
        hdr = {"Origin": "http://testserver"}
        assert client.post("/api/v1/auth/register", json={"username": "inherit_user", "password": "Password1!"}, headers=hdr).status_code == 200

        for action in ("continue", "auto"):
            resp = client.post(
                "/api/v1/chat",
                json={
                    "query": "Ông A chết để lại di sản 900 triệu, vợ còn sống và 2 con. Chia thừa kế?",
                    "session_id": f"missing_sess_{action}",
                    "inheritance_case_action": action,
                },
                headers=hdr,
            )
            assert resp.status_code == 200
            assert "event: done" in resp.text or "data:" in resp.text
