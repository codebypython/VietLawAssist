"""Tests for modular architecture Facades, security hardening, IDOR, CSRF, and concurrency."""
from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import ChatRequest, _can_read_status, create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsError, OpsStore
from VietLawAssist_Cloud_V2.backend.security import extract_client_ip
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    IncompleteLegalFacts,
    SymbolicReply,
    audit_citations_against_corpus,
    build_symbolic_anchor,
    preprocess_query_report,
    resolve_symbolic_reply,
    run_criminal_age_verification,
    run_hybrid_symbolic_analysis,
    run_inheritance_verification,
    solve_criminal_age,
    solve_inheritance,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc

_ADMIN_SECRET = "TestAdminSecret#2026!"
_CORPUS_DB = Path(__file__).resolve().parent.parent / "runtime_data" / "vietlaw_v2.db"


class _DummyLLM:
    def __init__(self, *, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.calls = 0

    async def check_ready(self):
        return {"ready": True, "served_models": ["vietlaw-14b"], "detail": "ok"}

    async def stream_chat(self, *, messages, temperature=0.05, max_tokens=1400):
        self.calls += 1
        if self.should_fail:
            raise RuntimeError("Simulated GPU error")
        yield {"type": "delta", "content": "Kết luận: Nhận định trên là Sai theo Điều 12 BLHS 2015."}


def _make_ops_app(tmp_path: Path, *, should_fail_llm: bool = False):
    cfg = CloudV2Settings(
        corpus_db_path=_CORPUS_DB,
        sessions_db_path=tmp_path / "sessions.db",
        load_neural_models=False,
    )
    llm = _DummyLLM(should_fail=should_fail_llm)
    app = create_app(settings=cfg, llm_client=llm)
    ops_store = OpsStore({}, {}, {}, admin_secret=_ADMIN_SECRET)
    register_ops_routes(app, ops_store)
    return app, ops_store, llm


def test_facade_imports_and_client_ip_spoof_resistance():
    assert callable(solve_inheritance)
    assert callable(solve_criminal_age)
    assert callable(run_hybrid_symbolic_analysis)
    assert callable(audit_citations_against_corpus)
    assert callable(preprocess_query_report)
    assert callable(build_symbolic_anchor)
    assert callable(resolve_symbolic_reply)
    assert issubclass(IncompleteLegalFacts, ValueError)
    assert SymbolicReply.__name__ == "SymbolicReply"
    assert ChatRequest.__name__ == "ChatRequest"
    assert callable(_can_read_status)

    # Spoofed leading X-Forwarded-For must not override rightmost untrusted proxy hop.
    fake_req = SimpleNamespace(
        headers={"x-forwarded-for": "1.2.3.4, 203.0.113.77"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert extract_client_ip(fake_req) == "203.0.113.77"
    assert extract_client_ip({"x-forwarded-for": "9.9.9.9, 198.51.100.5"}, trusted_hops=1) == "198.51.100.5"


def test_delete_session_idor_protection(tmp_path: Path):
    app, ops_store, _ = _make_ops_app(tmp_path)
    with TestClient(app) as client:
        s_store: SessionStore = app.state.session_store
        # 1. Proof-derived session without header -> 403
        raw_key = "a" * 64
        proof_sid = "sess_" + hashlib.sha256(raw_key.encode("ascii")).hexdigest()
        s_store.upsert_session(proof_sid)
        assert client.delete(f"/api/v1/chat/session/{proof_sid}").status_code == 403

        # 2. Proof-derived session WITH matching proof header -> 200
        resp_ok = client.delete(
            f"/api/v1/chat/session/{proof_sid}",
            headers={"X-VietLaw-Session-Key": raw_key},
        )
        assert resp_ok.status_code == 200
        assert resp_ok.json()["deleted"] is True

        # 3. User-owned session: another user gets 403, owner gets 200, admin gets 200
        ops_store.register_user("alice", "AlicePass#1")
        ops_store.register_user("bob", "BobPass#12")
        s_store.upsert_session("owned_sid_1")
        s_store.set_session_owner("owned_sid_1", "alice")

        bob_tok = ops_store.sign_token("user", "bob")
        alice_tok = ops_store.sign_token("user", "alice")
        assert client.delete("/api/v1/chat/session/owned_sid_1", cookies={"vietlaw_user_session": bob_tok}).status_code == 403
        del_alice = client.delete("/api/v1/chat/session/owned_sid_1", cookies={"vietlaw_user_session": alice_tok})
        assert del_alice.status_code == 200
        assert del_alice.json()["deleted"] is True

        s_store.upsert_session("owned_sid_2")
        s_store.set_session_owner("owned_sid_2", "alice")
        admin_tok = ops_store.sign_token("admin", "admin")
        del_admin = client.delete("/api/v1/chat/session/owned_sid_2", cookies={"vietlaw_admin_session": admin_tok})
        assert del_admin.status_code == 200
        assert del_admin.json()["deleted"] is True


def test_smart_what_if_and_model_and_verify_gates(tmp_path: Path):
    app, ops_store, _ = _make_ops_app(tmp_path)
    with TestClient(app) as client:
        # 1. Security headers present on responses
        h = client.get("/health/live")
        assert h.headers.get("x-content-type-options") == "nosniff"
        assert h.headers.get("x-frame-options") == "DENY"
        assert h.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

        # 2. /model/wake|switch|stop blocked for unauthenticated & regular users; allowed for Admin
        assert client.post("/api/v1/model/wake", json={"model_type": "7b"}).status_code == 401
        ops_store.register_user("student1", "StudentPass#1")
        u_tok = ops_store.sign_token("user", "student1")
        assert client.post(
            "/api/v1/model/switch",
            json={"model_type": "7b"},
            cookies={"vietlaw_user_session": u_tok},
        ).status_code == 401
        a_tok = ops_store.sign_token("admin", "admin")
        assert client.post(
            "/api/v1/model/stop",
            cookies={"vietlaw_admin_session": a_tok},
        ).status_code == 200

        # 3. /chat/what-if requires login (401), charges 0 credits on CPU Inheritance/CriminalAge
        unauth_whatif = client.post(
            "/api/v1/chat/what-if",
            json={
                "base_query": "A sinh ngày 01/01/2010 phạm tội giết người vào ngày 01/06/2025.",
                "modified_query": "A sinh ngày 01/01/2012 phạm tội giết người vào ngày 01/06/2025.",
            },
        )
        assert unauth_whatif.status_code == 401

        before_credits = ops_store.get_user("student1")["credits"]
        cpu_whatif = client.post(
            "/api/v1/chat/what-if",
            cookies={"vietlaw_user_session": u_tok},
            json={
                "mode": "CRIMINAL_AGE",
                "base_query": "A sinh ngày 01/01/2010 phạm tội giết người vào ngày 01/06/2025.",
                "modified_query": "A sinh ngày 01/01/2012 phạm tội giết người vào ngày 01/06/2025.",
            },
        )
        assert cpu_whatif.status_code == 200
        assert ops_store.get_user("student1")["credits"] == before_credits

        # 4. /verify/* allows guests up to 30/min, then returns 429
        for i in range(30):
            r = client.post("/api/v1/verify/preprocess", json={"query": f"Câu {i} về qhpl"})
            assert r.status_code == 200
        r31 = client.post("/api/v1/verify/preprocess", json={"query": "Câu 31 về qhpl"})
        assert r31.status_code == 429


def test_what_if_gpu_fallback_charges_and_refunds_on_error(tmp_path: Path):
    app, ops_store, _ = _make_ops_app(tmp_path, should_fail_llm=True)
    with TestClient(app) as client:
        ops_store.register_user("gpu_user", "GpuPass#123")
        tok = ops_store.sign_token("user", "gpu_user")
        start_bal = ops_store.get_user("gpu_user")["credits"]
        with pytest.raises(RuntimeError):
            client.post(
                "/api/v1/chat/what-if",
                cookies={"vietlaw_user_session": tok},
                json={
                    "base_query": "Mọi hành vi vi phạm pháp luật đều là tội phạm đúng hay sai?",
                    "modified_query": "Mọi hành vi vi phạm hành chính đều là tội phạm đúng hay sai?",
                    "mode": "TRUE_FALSE",
                },
            )
        # Credit must be auto-refunded when GPU fallback errors
        assert ops_store.get_user("gpu_user")["credits"] == start_bal


def test_admin_samesite_strict_csrf_and_persistent_brute_force(tmp_path: Path):
    stats_dict = {}
    app = create_app(
        settings=CloudV2Settings(corpus_db_path=_CORPUS_DB, sessions_db_path=tmp_path / "s.db", load_neural_models=False)
    )
    ops_store = OpsStore({}, {}, stats_dict, admin_secret=_ADMIN_SECRET)
    register_ops_routes(app, ops_store)

    with TestClient(app) as client:
        # 1. Cross-origin Origin rejected on admin login & config patch
        bad_login = client.post(
            "/api/v1/admin/login",
            json={"password": _ADMIN_SECRET},
            headers={"Origin": "https://evil.example"},
        )
        assert bad_login.status_code == 403

        # 2. Valid same-origin login sets SameSite=Strict cookie
        ok_login = client.post(
            "/api/v1/admin/login",
            json={"password": _ADMIN_SECRET},
            headers={"Origin": "http://testserver"},
        )
        assert ok_login.status_code == 200
        set_cookie_hdr = ok_login.headers.get("set-cookie", "").lower()
        assert "vietlaw_admin_session=" in set_cookie_hdr
        assert "samesite=strict" in set_cookie_hdr

        # 3. Cross-origin PATCH /api/v1/admin/config rejected even with valid admin cookie
        csrf_patch = client.patch(
            "/api/v1/admin/config",
            json={"maintenance_mode": True},
            headers={"Origin": "https://evil.example"},
        )
        assert csrf_patch.status_code == 403

    # 4. Persistent brute-force lockout across OpsStore restart sharing same stats_dict
    for _ in range(5):
        with pytest.raises(OpsError) as exc_info:
            ops_store.verify_admin_password("wrong", ip="198.51.100.99")
        assert exc_info.value.status_code == 401

    restarted_ops = OpsStore({}, {}, stats_dict, admin_secret=_ADMIN_SECRET)
    with pytest.raises(OpsError) as locked_exc:
        restarted_ops.verify_admin_password(_ADMIN_SECRET, ip="198.51.100.99")
    assert locked_exc.value.status_code == 429


def test_ops_store_concurrent_credit_mutations_no_lost_updates():
    users_dict = {}
    stats_dict = {}
    ops = OpsStore({}, users_dict, stats_dict, admin_secret=_ADMIN_SECRET)
    ops.register_user("concurrent_u", "StrongPass#1")
    ops.adjust_credits("concurrent_u", 100, actor="admin", note="Seed 100")
    assert ops.get_user("concurrent_u")["credits"] == 105

    def _consume_one(_idx: int) -> None:
        ops.consume_credit("concurrent_u", cost=1, note="Concurrent hit")

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(_consume_one, range(40)))

    u = ops.get_user("concurrent_u")
    assert u["credits"] == 65
    assert u["total_used"] == 40
    assert int(users_dict["concurrent_u"].get("_version", 0)) >= 41


def test_v3_enabled_missing_research_module_raises_clear_error(tmp_path: Path):
    cfg = CloudV2Settings(
        corpus_db_path=_CORPUS_DB,
        sessions_db_path=tmp_path / "s_v3.db",
        v3_enabled=True,
        v3_academic_db=tmp_path / "nonexistent_acad.db",
        load_neural_models=False,
    )
    app = create_app(settings=cfg)
    with pytest.raises(RuntimeError, match="research\\.v3"):
        with TestClient(app):
            pass
