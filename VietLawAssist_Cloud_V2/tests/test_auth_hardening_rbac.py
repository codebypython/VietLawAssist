"""Comprehensive security tests for AuthN/AuthZ hardening, RBAC, CSRF, CSP, and durable session IDOR."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops.security import hash_password
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

_RUNTIME_CORPUS_DB = Path(__file__).resolve().parent.parent / "runtime_data" / "vietlaw_v2.db"


class _FakeStreamLLM:
    async def check_ready(self) -> Dict[str, Any]:
        return {"ready": True, "model": "fake-7b", "served_models": ["fake-7b"], "detail": "ok"}

    def chat_sync(self, messages: List[Dict[str, str]], **kwargs: Any) -> str:
        return "**Kết luận:** Đúng theo Điều 21 Bộ luật Dân sự 2015."

    async def stream_chat(
        self, *, messages: List[Dict[str, str]], temperature: float = 0.05, max_tokens: int = 1400
    ) -> AsyncIterator[Dict[str, Any]]:
        yield {"type": "delta", "content": "Đúng theo Điều 21 Bộ luật Dân sự 2015."}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


def _make_app(
    tmp_path: Path,
    *,
    admin_secret: str = "admin-pass-123",
    signing_secret: str = "signing-secret-xyz",
    admin_password_hash: str = "",
    sessions_meta_store: Optional[Dict[str, Any]] = None,
):
    if not _RUNTIME_CORPUS_DB.exists():
        pytest.skip("vietlaw_v2.db not found in runtime_data")
    corpus = CorpusStore(_RUNTIME_CORPUS_DB)
    sessions = SessionStore(tmp_path / "sessions_sec.db")
    llm = _FakeStreamLLM()
    rag = RAGPipelineV2(corpus)
    settings = CloudV2Settings(
        corpus_db_path=_RUNTIME_CORPUS_DB,
        sessions_db_path=tmp_path / "sessions_sec.db",
        load_neural_models=False,
    )
    app = create_app(
        settings=settings,
        corpus_store=corpus,
        session_store=sessions,
        rag_pipeline=rag,
        llm_client=llm,
        model_backends={
            "vietlaw-7b": {"rag_pipeline": rag, "llm_client": llm, "model_name": "vietlaw-7b", "label": "7B"},
            "vietlaw-14b": {"rag_pipeline": rag, "llm_client": llm, "model_name": "vietlaw-14b", "label": "14B"},
        },
    )
    ops = OpsStore(
        {},
        {},
        {},
        admin_secret=admin_secret,
        signing_secret=signing_secret,
        admin_password_hash=admin_password_hash,
        sessions_meta_store=sessions_meta_store if sessions_meta_store is not None else {},
    )
    register_ops_routes(app, ops)
    return app, ops, sessions


def test_secret_separation_and_admin_password_hash(tmp_path: Path) -> None:
    cfg_store: Dict[str, Any] = {}
    users_store: Dict[str, Any] = {}
    stats_store: Dict[str, Any] = {}
    pw_hash = hash_password("BreakGlass#2026")

    ops1 = OpsStore(
        cfg_store,
        users_store,
        stats_store,
        admin_secret="unused",
        signing_secret="shared-hmac-key-32bytes",
        admin_password_hash=pw_hash,
    )
    ops1.register_user("alice", "AlicePass#1")
    user_tok = ops1.sign_user_token("alice")

    # Rotate admin password hash -> user token signed with SESSION_SIGNING_SECRET remains valid!
    ops2 = OpsStore(
        cfg_store,
        users_store,
        stats_store,
        admin_secret="unused",
        signing_secret="shared-hmac-key-32bytes",
        admin_password_hash=hash_password("NewBreakGlass#2026"),
    )
    assert ops2.verify_user_token(user_tok) is not None
    with pytest.raises(Exception):
        ops2.verify_admin_password("BreakGlass#2026", ip="1.2.3.4")
    ops2.verify_admin_password("NewBreakGlass#2026", ip="1.2.3.4")


def test_token_v2_instant_revocation_flows(tmp_path: Path) -> None:
    app, ops, _ = _make_app(tmp_path)
    with TestClient(app) as client_dev1, TestClient(app) as client_dev2, TestClient(app) as admin_client:
        assert admin_client.post("/api/v1/admin/login", json={"password": "admin-pass-123"}).status_code == 200
        assert client_dev1.post("/api/v1/auth/register", json={"username": "bob", "password": "BobPass#1"}).status_code == 200
        assert client_dev2.post("/api/v1/auth/login", json={"username": "bob", "password": "BobPass#1"}).status_code == 200

        # Legacy v1 token format must be rejected
        assert ops.verify_user_token("user|bob|9999999999|deadbeef") is None

        # Change password on dev1 -> dev1 stays valid, dev2 is immediately revoked!
        r_cp = client_dev1.post(
            "/api/v1/auth/change-password",
            json={"current_password": "BobPass#1", "new_password": "BobPass#2"},
        )
        assert r_cp.status_code == 200
        assert client_dev1.get("/api/v1/auth/me").json()["authenticated"] is True
        assert client_dev2.get("/api/v1/auth/me").json()["authenticated"] is False

        # Logout on dev1 revokes dev1's token server-side immediately
        old_cookie = client_dev1.cookies.get("vietlaw_user_session")
        assert client_dev1.post("/api/v1/auth/logout").status_code == 200
        assert ops.verify_user_token(old_cookie) is None

        # Re-login, then admin locks account -> token immediately revoked
        assert client_dev1.post("/api/v1/auth/login", json={"username": "bob", "password": "BobPass#2"}).status_code == 200
        assert admin_client.patch("/api/v1/admin/users/bob", json={"locked": True}).status_code == 200
        assert client_dev1.get("/api/v1/auth/me").json()["authenticated"] is False


def test_user_bruteforce_lockout_and_register_rate_limit(tmp_path: Path) -> None:
    app, ops, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.post(
            "/api/v1/auth/register",
            json={"username": "victim1", "password": "Correct#1"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        ).status_code == 200
        assert client.post(
            "/api/v1/auth/register",
            json={"username": "victim2", "password": "Correct#2"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        ).status_code == 200

        # 5 bad attempts on victim1 -> locks victim1 on that IP (429), victim2 still allowed!
        for _ in range(5):
            r = client.post(
                "/api/v1/auth/login",
                json={"username": "victim1", "password": "wrong_pw"},
                headers={"X-Forwarded-For": "203.0.113.10"},
            )
            assert r.status_code == 401
        r_lock = client.post(
            "/api/v1/auth/login",
            json={"username": "victim1", "password": "Correct#1"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert r_lock.status_code == 429
        assert r_lock.json()["detail"]["code"] == "user_login_locked"

        r_other = client.post(
            "/api/v1/auth/login",
            json={"username": "victim2", "password": "Correct#2"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert r_other.status_code == 200

        # Register IP limit (default 5/hr; 2 already created on 203.0.113.10 -> 3 more allowed, 6th blocked)
        for idx in range(3):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"username": f"spammer_{idx}", "password": "Password#1"},
                    headers={"X-Forwarded-For": "203.0.113.10"},
                ).status_code
                == 200
            )
        r_reg_cap = client.post(
            "/api/v1/auth/register",
            json={"username": "spammer_over", "password": "Password#1"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert r_reg_cap.status_code == 429


def test_csrf_and_csp_headers_on_user_and_admin_routes(tmp_path: Path) -> None:
    app, _ops, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        r_me = client.get("/api/v1/auth/me")
        assert r_me.status_code == 200
        assert "content-security-policy" in r_me.headers
        assert r_me.headers.get("x-frame-options") == "DENY"

        assert client.post("/api/v1/auth/register", json={"username": "csrf_u", "password": "Password#1"}).status_code == 200

        # Cross-site Sec-Fetch-Site rejected on both user & chat routes
        r_cross = client.post(
            "/api/v1/billing/orders",
            json={"target_plan": "PLUS"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert r_cross.status_code == 403

        r_chat_cross = client.post(
            "/api/v1/chat",
            json={"query": "Test?", "stream": False},
            headers={"Origin": "https://evil.example"},
        )
        assert r_chat_cross.status_code == 403

        # Missing Origin/Referer AND missing X-Requested-With on real Host rejected
        r_missing = client.post(
            "/api/v1/billing/orders",
            json={"target_plan": "PLUS"},
            headers={"Host": "kien1152005--vietlaw.modal.run"},
        )
        assert r_missing.status_code == 403

        # Valid X-Requested-With succeeds
        r_ok = client.post(
            "/api/v1/billing/orders",
            json={"target_plan": "PLUS"},
            headers={"Host": "kien1152005--vietlaw.modal.run", "X-Requested-With": "VietLawWeb"},
        )
        assert r_ok.status_code == 200


def test_rbac_roles_seed_guard_and_durable_session_idor(tmp_path: Path) -> None:
    shared_sessions_meta: Dict[str, Any] = {}
    app1, ops1, _ = _make_app(tmp_path, sessions_meta_store=shared_sessions_meta)

    with TestClient(app1) as adm, TestClient(app1) as rev, TestClient(app1) as tm1, TestClient(app1) as tm2:
        assert adm.post("/api/v1/admin/login", json={"password": "admin-pass-123"}).status_code == 200

        # seed_demo_accounts blocked by default (403)
        assert adm.post("/api/v1/admin/seed-demo-accounts").status_code == 403

        # Create reviewer + 2 team_members
        assert adm.post("/api/v1/admin/users", json={"username": "rev_prof", "password": "Password#1", "initial_credits": 20}).status_code == 200
        assert adm.post("/api/v1/admin/users", json={"username": "member_a", "password": "Password#1", "initial_credits": 20}).status_code == 200
        assert adm.post("/api/v1/admin/users", json={"username": "member_b", "password": "Password#1", "initial_credits": 20}).status_code == 200

        assert adm.post("/api/v1/admin/users/rev_prof/role", json={"role": "reviewer"}).status_code == 200
        assert adm.post("/api/v1/admin/users/member_a/role", json={"role": "team_member"}).status_code == 200
        assert adm.post("/api/v1/admin/users/member_b/role", json={"role": "team_member"}).status_code == 200

        # Reviewer logs into portal with username+password -> read-only dashboard works, mutations blocked 403
        assert rev.post("/api/v1/admin/login", json={"username": "rev_prof", "password": "Password#1"}).status_code == 200
        assert rev.get("/api/v1/admin/dashboard").status_code == 200
        assert rev.patch("/api/v1/admin/config", json={"allow_demo_seed": True}).status_code == 403

        # Team member A registers their own model; Team member B cannot edit/delete it (403)
        assert tm1.post("/api/v1/admin/login", json={"username": "member_a", "password": "Password#1"}).status_code == 200
        assert tm2.post("/api/v1/admin/login", json={"username": "member_b", "password": "Password#1"}).status_code == 200
        r_m = tm1.post(
            "/api/v1/admin/models",
            json={
                "id": "member-a-3b",
                "label": "Model A",
                "base_url": "https://example.com/v1",
                "served_model_name": "m-a",
            },
        )
        assert r_m.status_code == 200
        assert r_m.json()["model"]["owner_username"] == "member_a"
        assert tm2.delete("/api/v1/admin/models/member-a-3b").status_code == 403

        # Durable session ownership & SSE streaming: member_a binds session_id
        assert tm1.post("/api/v1/auth/login", json={"username": "member_a", "password": "Password#1"}).status_code == 200
        assert tm2.post("/api/v1/auth/login", json={"username": "member_b", "password": "Password#1"}).status_code == 200
        with tm1.stream(
            "POST",
            "/api/v1/chat",
            json={"query": "Điều 21 BLDS là gì?", "session_id": "sess_owned_by_a", "stream": True},
        ) as resp:
            assert resp.status_code == 200
            lines = [ln for ln in resp.iter_lines() if ln.startswith("data: ")]
            assert any('"type": "delta"' in ln for ln in lines)

        # Even if SQLite SessionStore is wiped (simulating /tmp restart), shared_sessions_meta blocks member_b!
        app2 = create_app(
            settings=CloudV2Settings(
                corpus_db_path=_RUNTIME_CORPUS_DB,
                sessions_db_path=tmp_path / "fresh_tmp_sessions.db",
                load_neural_models=False,
            ),
            corpus_store=CorpusStore(_RUNTIME_CORPUS_DB),
            session_store=SessionStore(tmp_path / "fresh_tmp_sessions.db"),
            rag_pipeline=RAGPipelineV2(CorpusStore(_RUNTIME_CORPUS_DB)),
            llm_client=_FakeStreamLLM(),
        )
        ops2 = OpsStore(
            ops1._config,
            ops1._users,
            ops1._stats,
            admin_secret="admin-pass-123",
            signing_secret="signing-secret-xyz",
            sessions_meta_store=shared_sessions_meta,
        )
        register_ops_routes(app2, ops2)
        with TestClient(app2) as tm2_restarted:
            assert tm2_restarted.post("/api/v1/auth/login", json={"username": "member_b", "password": "Password#1"}).status_code == 200
            assert tm2_restarted.post(
                "/api/v1/chat",
                json={"query": "Hijack?", "session_id": "sess_owned_by_a", "stream": False},
            ).status_code == 403
            assert tm2_restarted.delete("/api/v1/chat/session/sess_owned_by_a").status_code == 403
