from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops.email_sender import EmailSenderConfig
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore


def _build_app(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[2]
    corpus_db = repo_root / "runtime_data" / "vietlaw_v2.db"
    if not corpus_db.exists():
        pytest.skip("vietlaw_v2.db not present")
    settings = CloudV2Settings(
        vllm_model="fake-awq",
        model_first=True,
        legacy_evidence_rules=False,
        hybrid_symbolic_parser=True,
        inheritance_follow_up=True,
        v3_enabled=False,
        load_neural_models=False,
        corpus_db_path=corpus_db,
        sessions_db_path=tmp_path / "sessions.db",
        dense_index_dir=repo_root / "runtime_data" / "indices",
        frontend_dist_dir=tmp_path / "no_dist",
    )
    app = create_app(settings=settings)
    app.state.allowed_origins = ("http://testserver",)
    ops = OpsStore({}, {}, {}, admin_secret="super_secret_admin_123")
    register_ops_routes(app, ops)
    return app, ops


def test_email_sender_config_and_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_USERNAME", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("EMAIL_FROM", raising=False)

    empty_cfg = EmailSenderConfig.from_env()
    assert empty_cfg.is_configured is False
    assert empty_cfg.provider == "none"
    assert empty_cfg.public_diagnostics()["issue_vi"] is not None

    monkeypatch.setenv("SMTP_USERNAME", ' "vietlaw.bot@gmail.com" ')
    monkeypatch.setenv("SMTP_PASSWORD", " 'app-pass-secret-123' ")
    smtp_cfg = EmailSenderConfig.from_env()
    assert smtp_cfg.is_configured is True
    assert smtp_cfg.provider == "smtp"
    assert smtp_cfg.smtp_host == "smtp.gmail.com"
    assert smtp_cfg.smtp_port == 587
    assert smtp_cfg.email_from == "vietlaw.bot@gmail.com"
    diag = smtp_cfg.public_diagnostics()
    assert diag["configured"] is True
    assert diag["sender_preview"] == "vi***@gmail.com"
    assert "app-pass-secret-123" not in json.dumps(diag)


def test_first_time_email_attach_and_change_requires_password_and_uniqueness(tmp_path: Path) -> None:
    app, ops = _build_app(tmp_path)
    sent: List[Dict[str, str]] = []

    def _fake_sender(*, to_email: str, username: str, otp: str) -> None:
        sent.append({"to_email": to_email, "username": username, "otp": otp})

    app.state.email_otp_sender = _fake_sender
    hdr = {"Origin": "http://testserver"}

    with TestClient(app, base_url="http://testserver") as client:
        assert client.get("/api/v1/auth/me").json()["email_verification_enabled"] is True

        # Register user A & verify first-time email (no current_password required)
        assert client.post("/api/v1/auth/register", json={"username": "alice_law", "password": "Password1!"}, headers=hdr).status_code == 200
        r_req = client.post("/api/v1/auth/email/request-code", json={"email": "Alice@DUT.udn.vn"}, headers=hdr)
        assert r_req.status_code == 200
        assert r_req.json()["pending_email"] == "alice@dut.udn.vn"
        assert len(sent) == 1
        otp1 = sent[-1]["otp"]
        assert len(otp1) == 6 and otp1.isdigit()

        # Verify no plaintext OTP stored in _stats
        raw_otp_rec = ops._stats["email_otp:alice_law"]
        assert otp1 not in json.dumps(raw_otp_rec)

        r_ver = client.post("/api/v1/auth/email/verify-code", json={"otp": otp1}, headers=hdr)
        assert r_ver.status_code == 200
        u_a = r_ver.json()["user"]
        assert u_a["email"] == "alice@dut.udn.vn"
        assert u_a["email_verified"] is True
        assert u_a["pending_email"] is None
        assert ops._stats["email_owner:alice@dut.udn.vn"] == "alice_law"

        # Cooldown blocks immediate re-request (force-bypass cooldown via direct store test later)
        # Register user B and try claiming Alice's verified email -> 409 Conflict
        client.cookies.clear()
        assert client.post("/api/v1/auth/register", json={"username": "bob_law", "password": "Password2!"}, headers=hdr).status_code == 200
        r_dup = client.post("/api/v1/auth/email/request-code", json={"email": "alice@dut.udn.vn"}, headers=hdr)
        assert r_dup.status_code == 409

        # Log back in as Alice & try changing verified email without password -> 401
        client.cookies.clear()
        assert client.post("/api/v1/auth/login", json={"username": "alice_law", "password": "Password1!"}, headers=hdr).status_code == 200
        ops.clear_pending_email_otp("alice_law")
        r_no_pw = client.post("/api/v1/auth/email/request-code", json={"email": "alice.new@gmail.com"}, headers=hdr)
        assert r_no_pw.status_code == 401

        # With valid password -> 200 and releases old email_owner on verify
        r_chg = client.post(
            "/api/v1/auth/email/request-code",
            json={"email": "alice.new@gmail.com", "current_password": "Password1!"},
            headers=hdr,
        )
        assert r_chg.status_code == 200
        otp2 = sent[-1]["otp"]
        r_ver2 = client.post("/api/v1/auth/email/verify-code", json={"otp": otp2}, headers=hdr)
        assert r_ver2.status_code == 200
        assert r_ver2.json()["user"]["email"] == "alice.new@gmail.com"
        assert "email_owner:alice@dut.udn.vn" not in ops._stats
        assert ops._stats["email_owner:alice.new@gmail.com"] == "alice_law"

        # delete_user cleans up email_owner:*
        ops.delete_user("alice_law", actor="admin", actor_is_break_glass=True)
        assert "email_owner:alice.new@gmail.com" not in ops._stats


def test_email_otp_cooldown_attempts_expiry_google_block_and_unconfigured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_USERNAME", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)

    app, ops = _build_app(tmp_path)
    hdr = {"Origin": "http://testserver"}
    with TestClient(app, base_url="http://testserver") as client:
        assert client.get("/api/v1/auth/me").json()["email_verification_enabled"] is False
        assert client.post("/api/v1/auth/register", json={"username": "charlie_law", "password": "Password3!"}, headers=hdr).status_code == 200
        # 503 when not configured
        r_503 = client.post("/api/v1/auth/email/request-code", json={"email": "charlie@gmail.com"}, headers=hdr)
        assert r_503.status_code == 503

        # Admin dashboard includes safe email_smtp_status
        assert client.post("/api/v1/admin/login", json={"password": "super_secret_admin_123"}, headers=hdr).status_code == 200
        dash = client.get("/api/v1/admin/dashboard").json()
        assert dash["email_smtp_status"]["configured"] is False

    # Direct store checks for cooldown, 5 wrong tries, expiry, and Google block
    otp, _ = ops.request_email_verification("charlie_law", "charlie@gmail.com", now_ts=1_000_000.0)
    with pytest.raises(Exception) as exc_cd:
        ops.request_email_verification("charlie_law", "charlie@gmail.com", now_ts=1_000_030.0)
    assert getattr(exc_cd.value, "code", "") == "otp_cooldown"

    for i in range(4):
        with pytest.raises(Exception) as exc_bad:
            ops.confirm_email_verification("charlie_law", "000000" if otp != "000000" else "999999", now_ts=1_000_040.0)
        assert getattr(exc_bad.value, "code", "") == "invalid_otp"
    # 5th wrong try invalidates OTP
    with pytest.raises(Exception) as exc_max:
        ops.confirm_email_verification("charlie_law", "000000" if otp != "000000" else "999999", now_ts=1_000_041.0)
    assert getattr(exc_max.value, "code", "") == "otp_too_many_attempts"
    assert "email_otp:charlie_law" not in ops._stats

    # Expiry check
    otp_exp, _ = ops.request_email_verification("charlie_law", "charlie@gmail.com", now_ts=1_000_100.0)
    with pytest.raises(Exception) as exc_exp:
        ops.confirm_email_verification("charlie_law", otp_exp, now_ts=1_000_800.0)
    assert getattr(exc_exp.value, "code", "") == "otp_expired"

    # Google account cannot change email via local OTP
    g_user, _ = ops.authenticate_or_register_google_user(google_sub="g_sub_mail", email="g@gmail.com")
    assert g_user["email_verified"] is True
    with pytest.raises(Exception) as exc_g:
        ops.request_email_verification(g_user["username"], "other@gmail.com")
    assert getattr(exc_g.value, "code", "") == "google_email_managed"
