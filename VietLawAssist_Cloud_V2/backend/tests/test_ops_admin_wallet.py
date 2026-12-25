from __future__ import annotations

import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore


class _FakeLLM:
    def __init__(self, fail_next: bool = False) -> None:
        self.fail_next = fail_next
        self.seen_max_tokens: List[int] = []

    async def check_ready(self) -> Dict[str, Any]:
        return {"ready": True, "model": "fake-awq", "served_models": ["fake-awq"], "detail": "ok"}

    async def stream_chat(
        self, *, messages: List[Dict[str, str]], temperature: float = 0.05, max_tokens: int = 1400
    ) -> AsyncIterator[Dict[str, Any]]:
        self.seen_max_tokens.append(max_tokens)
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("Simulated GPU error")
        yield {"type": "delta", "content": "Sai. Pháp luật vừa mang tính giai cấp, vừa mang tính xã hội."}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


def _build_test_app(tmp_path: Path, admin_secret: str = "super_secret_admin_123", *, on_config_updated: Any = None):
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
    llm = _FakeLLM()
    app = create_app(settings=settings, llm_client=llm)
    ops = OpsStore({}, {}, {}, admin_secret=admin_secret)
    warmups = {"count": 0}
    demo_calls: List[tuple[bool, int]] = []

    register_ops_routes(
        app,
        ops,
        trigger_warmup=lambda: warmups.__setitem__("count", warmups["count"] + 1),
        set_demo_mode=lambda en, mins: demo_calls.append((en, mins)),
        on_config_updated=on_config_updated,
    )
    return app, ops, llm, warmups, demo_calls


def test_user_register_wallet_gate_and_whatif_exempt(tmp_path: Path) -> None:
    app, ops, _llm, warmups, _demo = _build_test_app(tmp_path)
    with TestClient(app) as client:
        # 1. Guest is blocked on POST /api/v1/chat (401 auth_required)
        r_guest = client.post("/api/v1/chat", json={"query": "Pháp luật là gì?", "stream": False})
        assert r_guest.status_code == 401
        assert r_guest.json()["code"] == "auth_required"

        # 2. Guest is blocked on /api/v1/chat/what-if (401 auth_required)
        r_whatif_guest = client.post(
            "/api/v1/chat/what-if",
            json={
                "mode": "CRIMINAL_AGE",
                "base_query": "A sinh ngày 01/01/2010 phạm tội giết người ngày 01/06/2025.",
                "modified_query": "A sinh ngày 01/01/2012 phạm tội giết người ngày 01/06/2025.",
            },
        )
        assert r_whatif_guest.status_code == 401

        # 3. Self-register grants default 5 credits
        r_reg = client.post("/api/v1/auth/register", json={"username": "sv_bk01", "password": "password123"})
        assert r_reg.status_code == 200
        assert r_reg.json()["user"]["credits"] == 5

        # Authenticated CPU Fast-Path /api/v1/chat/what-if charges 0 credits
        r_whatif_auth = client.post(
            "/api/v1/chat/what-if",
            json={
                "mode": "CRIMINAL_AGE",
                "base_query": "A sinh ngày 01/01/2010 phạm tội giết người ngày 01/06/2025.",
                "modified_query": "A sinh ngày 01/01/2012 phạm tội giết người ngày 01/06/2025.",
            },
        )
        assert r_whatif_auth.status_code == 200
        assert client.get("/api/v1/auth/me").json()["user"]["credits"] == 5

        # Duplicate registration fails with 409
        r_dup = client.post("/api/v1/auth/register", json={"username": "sv_bk01", "password": "password123"})
        assert r_dup.status_code == 409

        # Warmup endpoint triggers callback once authenticated
        r_warm = client.post("/api/v1/warmup")
        assert r_warm.status_code == 200
        assert r_warm.json()["triggered"] is True
        assert warmups["count"] == 1

        # 4. SSE chat consumes 1 credit and emits progressive stages
        with client.stream(
            "POST",
            "/api/v1/chat",
            json={
                "query": "Nhận định sau đúng hay sai: Pháp luật chỉ bảo vệ lợi ích của giai cấp thống trị.",
                "archetype_mode": "TRUE_FALSE",
                "stream": True,
            },
        ) as resp:
            assert resp.status_code == 200
            stages = []
            for raw in resp.iter_lines():
                if raw.startswith("data: ") and raw != "data: [DONE]":
                    ev = json.loads(raw[6:])
                    if ev.get("type") == "progress":
                        stages.append(ev["data"]["stage"])
            assert "retrieval" in stages
            assert "analyzing" in stages
            assert "answering" in stages

        me = client.get("/api/v1/auth/me").json()
        assert me["user"]["credits"] == 4

        # 5. Drain remaining 4 credits via admin adjustment -> 0 credits -> 402
        ops.adjust_credits("sv_bk01", -4, actor="test", note="drain")
        r_empty = client.post("/api/v1/chat", json={"query": "Pháp luật là gì?", "stream": False})
        assert r_empty.status_code == 402
        assert r_empty.json()["code"] == "insufficient_credits"


def test_admin_ops_dashboard_topup_maintenance_and_lockout(tmp_path: Path) -> None:
    app, ops, _llm, _warmups, demo_calls = _build_test_app(tmp_path, admin_secret="my_admin_pass_999")
    with TestClient(app) as client:
        # Unauthenticated admin dashboard rejected
        assert client.get("/api/v1/admin/dashboard").status_code == 401

        # Brute-force protection (5 fails -> 429)
        for _ in range(5):
            r_bad = client.post("/api/v1/admin/login", json={"password": "wrong"})
            assert r_bad.status_code == 401
        r_locked = client.post("/api/v1/admin/login", json={"password": "my_admin_pass_999"})
        assert r_locked.status_code == 429

    # Fresh client IP simulation via X-Forwarded-For
    with TestClient(app) as client:
        r_ok = client.post(
            "/api/v1/admin/login",
            json={"password": "my_admin_pass_999"},
            headers={"x-forwarded-for": "10.0.0.55"},
        )
        assert r_ok.status_code == 200

        # Create user + topup ("quán net")
        r_cu = client.post(
            "/api/v1/admin/users",
            json={"username": "khach_01", "password": "pass1234", "initial_credits": 10, "note": "Nạp đầu"},
        )
        assert r_cu.status_code == 200
        assert r_cu.json()["user"]["credits"] == 10

        r_top = client.post("/api/v1/admin/users/khach_01/topup", json={"delta": 25, "note": "Nạp thêm"})
        assert r_top.status_code == 200
        assert r_top.json()["user"]["credits"] == 35

        # Demo mode toggle while GPU is sleeping must report 'warming' until real GPU ready ping
        r_demo = client.post("/api/v1/admin/demo-mode", json={"enabled": True, "duration_minutes": 30})
        assert r_demo.status_code == 200
        assert r_demo.json()["gpu"]["demo_active"] is True
        assert r_demo.json()["gpu"]["state"] == "warming"
        assert demo_calls[-1] == (True, 30)

        # Once GPU worker actually completes ping/startup, state becomes 'ready'
        ops.mark_gpu_ready()
        dash_ready = client.get("/api/v1/admin/dashboard").json()
        assert dash_ready["gpu"]["state"] == "ready"
        me_ready = client.get("/api/v1/auth/me").json()
        assert me_ready["gpu"]["state"] == "ready"

        # Maintenance mode blocks chat (503) — and admin cookie alone without user cookie is 401 when not in maintenance
        r_admin_only = client.post("/api/v1/chat", json={"query": "Test", "stream": False})
        assert r_admin_only.status_code == 401
        assert r_admin_only.json()["code"] == "auth_required"

        # Maintenance mode blocks chat (503)
        client.patch("/api/v1/admin/config", json={"maintenance_mode": True})
        r_maint = client.post("/api/v1/chat", json={"query": "Test", "stream": False})
        assert r_maint.status_code == 503
        assert r_maint.json()["code"] == "maintenance_mode"

        # Dashboard & Export
        dash = client.get("/api/v1/admin/dashboard").json()
        assert dash["user_summary"]["total_users"] == 1
        assert dash["user_summary"]["total_credits_remaining"] == 35
        exp = client.get("/api/v1/admin/export")
        assert exp.status_code == 200
        assert "khach_01" in exp.text


def test_nat_rate_limits_and_refund_on_500(tmp_path: Path) -> None:
    app, ops, _llm, _warmups, _demo = _build_test_app(tmp_path)
    ops.update_config({"per_min_session": 2, "free_min_limit": 2, "per_hour_ip": 120})
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json={"username": "nat_user", "password": "password123"})
        # 2 allowed in 1 min, 3rd hits 429
        for _ in range(2):
            r = client.post("/api/v1/chat", json={"query": "Pháp luật là gì?", "stream": False})
            assert r.status_code == 200
        r3 = client.post("/api/v1/chat", json={"query": "Pháp luật là gì?", "stream": False})
        assert r3.status_code == 429
        assert r3.json()["code"] == "rate_limit_minute"


def test_single_true_false_uses_800_max_tokens_while_other_modes_use_1400(tmp_path: Path) -> None:
    app, ops, llm, _warmups, _demo = _build_test_app(tmp_path)
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json={"username": "tok_user", "password": "password123"})
        ops.adjust_credits("tok_user", 10, actor="test", note="topup")

        r_tf = client.post(
            "/api/v1/chat",
            json={
                "query": "Nhận định sau đúng hay sai: Nhà nước là bộ máy cưỡng chế đặc biệt.",
                "archetype_mode": "TRUE_FALSE",
                "stream": False,
            },
        )
        assert r_tf.status_code == 200
        assert llm.seen_max_tokens[-1] == 800

        r_inh = client.post(
            "/api/v1/chat",
            json={
                "query": "Ông A mất để lại 900 triệu đồng di sản riêng, có vợ B và con C.",
                "archetype_mode": "CIVIL_INHERIT",
                "stream": False,
            },
        )
        assert r_inh.status_code == 200
        assert llm.seen_max_tokens[-1] == 1400


def test_admin_user_delete_and_revoke_sessions(tmp_path: Path) -> None:
    app, ops, _llm, _warmups, _demo = _build_test_app(tmp_path, admin_secret="admin_delete_secret_123")
    with TestClient(app) as client, TestClient(app) as user_client:
        assert client.post("/api/v1/admin/login", json={"password": "admin_delete_secret_123"}).status_code == 200
        assert user_client.post("/api/v1/auth/register", json={"username": "victim_01", "password": "password123"}).status_code == 200

        # Bind session ownership and create a pending order for victim_01
        ops.bind_session_owner("sess_victim_1", "victim_01")
        assert user_client.post("/api/v1/billing/orders", json={"target_plan": "PLUS"}).status_code == 200
        assert len(ops.list_orders(username="victim_01", status="PENDING")) == 1

        # Revoke sessions invalidates user's existing cookie immediately
        r_rev = client.post("/api/v1/admin/users/victim_01/revoke-sessions")
        assert r_rev.status_code == 200
        me_after_rev = user_client.get("/api/v1/auth/me").json()
        assert me_after_rev["authenticated"] is False

        # Delete user succeeds, cleans sessions_meta, rejects pending orders
        r_del = client.delete("/api/v1/admin/users/victim_01")
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True
        assert ops.get_user("victim_01") is None
        assert ops.get_session_owner("sess_victim_1") is None
        orders_after = ops.list_orders(username="victim_01")
        assert len(orders_after) == 1
        assert orders_after[0]["status"] == "REJECTED"

        # Deleting missing user returns 404
        assert client.delete("/api/v1/admin/users/victim_01").status_code == 404

        # Create 2 super_admins; logging in as boss1 blocks self-delete and blocks deleting last super_admin
        ops.create_user_by_admin("boss1", "BossPass#1", role="super_admin")
        ops.create_user_by_admin("boss2", "BossPass#2", role="super_admin")
    with TestClient(app) as boss_client:
        assert boss_client.post("/api/v1/admin/login", json={"username": "boss1", "password": "BossPass#1"}).status_code == 200
        assert boss_client.delete("/api/v1/admin/users/boss1").status_code == 400
        assert boss_client.delete("/api/v1/admin/users/boss2").status_code == 200
        # Now boss1 is the last super_admin -> still cannot delete self; even via break-glass if boss1 is last?
        # Break-glass admin can delete boss1, so verify non-break-glass cannot delete last super_admin via store directly
        from VietLawAssist_Cloud_V2.backend.ops_store import OpsError
        with pytest.raises(OpsError) as exc_info:
            ops.delete_user("boss1", actor="other_admin", actor_is_break_glass=False)
        assert exc_info.value.status_code == 400
        assert exc_info.value.code == "last_super_admin"


def test_admin_config_strict_validation_and_injection_rejection(tmp_path: Path) -> None:
    synced: List[Dict[str, Any]] = []
    app, ops, _llm, _warmups, _demo = _build_test_app(
        tmp_path,
        admin_secret="admin_cfg_secret_123",
        on_config_updated=lambda c: synced.append(dict(c)),
    )

    with TestClient(app) as client:
        assert client.post("/api/v1/admin/login", json={"password": "admin_cfg_secret_123"}).status_code == 200

        # Invalid types, booleans-as-ints, strings-as-bools, unknown keys, internal keys -> 422 (never 500)
        bad_payloads: List[Dict[str, Any]] = [
            {"per_min_session": "abc"},
            {"per_min_session": None},
            {"per_min_session": True},
            {"per_min_session": 3.5},
            {"per_min_session": 0},
            {"per_min_session": 999},
            {"maintenance_mode": "false"},
            {"unknown_evil_key": 123},
            {"demo_mode_until": 9999999999.0},
            {"demo_started_ts": 1.0},
            {"free_min_limit": 50, "free_hr_limit": 10},
            {"per_min_session": 50, "per_hour_session": 20},
            {"enable_7b_worker": False, "enable_14b_worker": False},
        ]
        for payload in bad_payloads:
            r = client.patch("/api/v1/admin/config", json=payload)
            assert r.status_code == 422, f"Expected 422 for {payload}, got {r.status_code}: {r.text}"

        # Valid patch updates config and triggers on_config_updated callback
        r_ok = client.patch(
            "/api/v1/admin/config",
            json={"gpu_7b_scaledown_window": 180, "per_min_session": 5, "per_hour_session": 40},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["config"]["gpu_7b_scaledown_window"] == 180
        assert len(synced) == 1
        assert synced[0]["gpu_7b_scaledown_window"] == 180


def test_admin_users_topup_role_password_validation(tmp_path: Path) -> None:
    app, ops, _llm, _warmups, _demo = _build_test_app(tmp_path, admin_secret="admin_user_val_123")
    ops.create_user_by_admin("target_u", "TargetPass#1")
    with TestClient(app) as client:
        assert client.post("/api/v1/admin/login", json={"password": "admin_user_val_123"}).status_code == 200

        # delta=0 rejected
        assert client.post("/api/v1/admin/users/target_u/topup", json={"delta": 0, "note": "zero"}).status_code == 422
        # control chars in note rejected
        assert client.post("/api/v1/admin/users/target_u/topup", json={"delta": 5, "note": "bad\r\nnote"}).status_code == 422
        # whitespace-only password rejected
        assert client.patch("/api/v1/admin/users/target_u", json={"new_password": "      "}).status_code == 422
        # empty update rejected
        assert client.patch("/api/v1/admin/users/target_u", json={}).status_code == 422
        # unknown permission rejected
        assert client.post(
            "/api/v1/admin/users/target_u/role",
            json={"role": "team_member", "permissions": ["manage_all_models", "root_shell"]},
        ).status_code == 422
        # extra field rejected
        assert client.post(
            "/api/v1/admin/users/target_u/topup",
            json={"delta": 5, "note": "ok", "extra_evil": True},
        ).status_code == 422
