from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.ops.google_oauth import (
    OAUTH_STATE_COOKIE,
    GoogleOAuthConfig,
    GoogleOAuthError,
    decode_and_verify_id_token_claims,
    generate_pkce_pair,
    sign_oauth_state,
    verify_oauth_state,
)
from VietLawAssist_Cloud_V2.backend.ops_routes import ADMIN_COOKIE, USER_COOKIE, register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore


def _make_fake_jwt(claims: Dict[str, Any]) -> str:
    def _b64(obj: Dict[str, Any]) -> str:
        raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return f"{_b64({'alg': 'RS256', 'typ': 'JWT'})}.{_b64(claims)}.fakesig"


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


@pytest.fixture()
def google_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-id-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://testserver/api/v1/auth/google/callback")


def test_pkce_and_oauth_state_signing_and_rejection() -> None:
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    assert challenge == expected_challenge

    secret = b"signing-secret-key"
    cookie = sign_oauth_state(
        secret,
        state="st_abc",
        nonce="nc_123",
        code_verifier=verifier,
        ttl_sec=300,
        now_ts=1_700_000_000,
    )
    payload = verify_oauth_state(secret, cookie, expected_state="st_abc", now_ts=1_700_000_100)
    assert payload["nonce"] == "nc_123"
    assert payload["code_verifier"] == verifier

    # Expired
    with pytest.raises(GoogleOAuthError) as exc_exp:
        verify_oauth_state(secret, cookie, expected_state="st_abc", now_ts=1_700_000_500)
    assert exc_exp.value.code == "oauth_state_expired"

    # Tampered signature
    tampered = cookie[:-4] + "dead"
    with pytest.raises(GoogleOAuthError) as exc_tamp:
        verify_oauth_state(secret, tampered, expected_state="st_abc", now_ts=1_700_000_100)
    assert exc_tamp.value.code == "oauth_state_invalid"

    # State mismatch
    with pytest.raises(GoogleOAuthError) as exc_mis:
        verify_oauth_state(secret, cookie, expected_state="st_wrong", now_ts=1_700_000_100)
    assert exc_mis.value.code == "oauth_state_mismatch"


def test_id_token_claim_validation() -> None:
    now = int(time.time())
    base_claims = {
        "iss": "https://accounts.google.com",
        "aud": "cid-1",
        "azp": "cid-1",
        "exp": now + 300,
        "nonce": "nonce-ok",
        "email_verified": True,
        "sub": "sub-123",
        "email": "Student@Gmail.com",
        "name": "Nguyen Van A",
    }
    ok = decode_and_verify_id_token_claims(
        _make_fake_jwt(base_claims),
        expected_client_id="cid-1",
        expected_nonce="nonce-ok",
        now_ts=now,
    )
    assert ok["sub"] == "sub-123"
    assert ok["email"] == "student@gmail.com"

    # Bad issuer
    bad_iss = {**base_claims, "iss": "https://evil.example"}
    with pytest.raises(GoogleOAuthError) as e_iss:
        decode_and_verify_id_token_claims(_make_fake_jwt(bad_iss), expected_client_id="cid-1", expected_nonce="nonce-ok", now_ts=now)
    assert e_iss.value.code == "invalid_id_token"

    # Bad audience
    bad_aud = {**base_claims, "aud": "other-cid"}
    with pytest.raises(GoogleOAuthError) as e_aud:
        decode_and_verify_id_token_claims(_make_fake_jwt(bad_aud), expected_client_id="cid-1", expected_nonce="nonce-ok", now_ts=now)
    assert e_aud.value.code == "invalid_id_token"

    # Expired
    expired = {**base_claims, "exp": now - 1}
    with pytest.raises(GoogleOAuthError) as e_exp:
        decode_and_verify_id_token_claims(_make_fake_jwt(expired), expected_client_id="cid-1", expected_nonce="nonce-ok", now_ts=now)
    assert e_exp.value.code == "invalid_id_token"

    # Nonce mismatch
    with pytest.raises(GoogleOAuthError) as e_nonce:
        decode_and_verify_id_token_claims(_make_fake_jwt(base_claims), expected_client_id="cid-1", expected_nonce="wrong-nonce", now_ts=now)
    assert e_nonce.value.code == "invalid_nonce"

    # Unverified email
    unverified = {**base_claims, "email_verified": False}
    with pytest.raises(GoogleOAuthError) as e_unv:
        decode_and_verify_id_token_claims(_make_fake_jwt(unverified), expected_client_id="cid-1", expected_nonce="nonce-ok", now_ts=now)
    assert e_unv.value.code == "email_not_verified"


def _run_google_login_flow(
    client: TestClient,
    app: Any,
    *,
    sub: str,
    email: str,
    name: str = "User",
):
    async def _fake_exchanger(cfg: GoogleOAuthConfig, *, code: str, code_verifier: str, expected_nonce: str):
        assert cfg.is_configured
        assert code == "auth_code_123"
        assert len(code_verifier) >= 43
        assert expected_nonce
        return {"sub": sub, "email": email, "name": name}

    app.state.google_token_exchanger = _fake_exchanger
    r_login = client.get("/api/v1/auth/google/login", follow_redirects=False)
    assert r_login.status_code == 302
    loc = r_login.headers["location"]
    parsed = urlparse(loc)
    assert parsed.netloc == "accounts.google.com"
    qs = parse_qs(parsed.query)
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["scope"] == ["openid email profile"]
    state = qs["state"][0]
    assert client.cookies.get(OAUTH_STATE_COOKIE)

    r_cb = client.get(
        f"/api/v1/auth/google/callback?code=auth_code_123&state={state}",
        follow_redirects=False,
    )
    return r_cb


def test_google_new_registration_returning_login_and_isolation(tmp_path: Path, google_env: None) -> None:
    app, ops = _build_app(tmp_path)
    with TestClient(app, base_url="http://testserver") as client:
        # 3. New Google registration
        r_cb = _run_google_login_flow(client, app, sub="g_sub_1001", email="Alice.Law@gmail.com", name="Alice")
        assert r_cb.status_code == 302
        assert r_cb.headers["location"] == "/?auth_google=registered"
        assert USER_COOKIE in r_cb.cookies
        assert ADMIN_COOKIE not in r_cb.cookies
        set_cookie_hdr = "; ".join(r_cb.headers.get_list("set-cookie")).lower()
        assert "samesite=lax" in set_cookie_hdr
        # OAUTH_STATE_COOKIE cleared
        assert client.cookies.get(OAUTH_STATE_COOKIE) in (None, "")

        # Verify google_sub index ONLY in ops._stats and NEVER in ops._users
        assert "google_sub:g_sub_1001" in ops._stats
        assert all(not str(k).startswith("google_sub:") for k in ops._users.keys())

        me = client.get("/api/v1/auth/me").json()
        assert me["authenticated"] is True
        assert me["google_oauth_enabled"] is True
        assert me["user"]["username"] == "alice.law"
        assert me["user"]["auth_provider"] == "google"
        assert me["user"]["email"] == "alice.law@gmail.com"
        assert me["user"]["has_password"] is False
        assert me["user"]["credits"] == 5
        assert "google_sub" not in me["user"]
        assert "password_hash" not in me["user"]

        # 4. Returning Google login preserves credits (no duplicate bonus)
        ops.adjust_credits("alice.law", 10, actor="admin", note="test")
        client.cookies.clear()
        r_cb2 = _run_google_login_flow(client, app, sub="g_sub_1001", email="alice.law@gmail.com")
        assert r_cb2.status_code == 302
        assert r_cb2.headers["location"] == "/?auth_google=signed_in"
        me2 = client.get("/api/v1/auth/me").json()
        assert me2["user"]["credits"] == 15

        # 5. Local username collision: local "kien" + Google "kien@gmail.com" -> creates "kien_2", zero merge
        ops.register_user("kien", "LocalPass123!")
        ops.adjust_credits("kien", 40, actor="admin", note="local")
        client.cookies.clear()
        r_kien = _run_google_login_flow(client, app, sub="g_sub_kien", email="kien@gmail.com")
        assert r_kien.status_code == 302
        assert r_kien.headers["location"] == "/?auth_google=registered"
        me_kien_g = client.get("/api/v1/auth/me").json()
        assert me_kien_g["user"]["username"] == "kien_2"
        assert me_kien_g["user"]["auth_provider"] == "google"
        assert me_kien_g["user"]["credits"] == 5
        # Original local user untouched
        local_kien = ops.get_user("kien")
        assert local_kien is not None
        assert local_kien["auth_provider"] == "local"
        assert local_kien["credits"] == 45


def test_google_self_register_toggle_and_hot_disable_and_ip_limit(tmp_path: Path, google_env: None) -> None:
    app, ops = _build_app(tmp_path)
    with TestClient(app, base_url="http://testserver") as client:
        # Pre-create one Google user while allowed
        r_ok = _run_google_login_flow(client, app, sub="g_existing", email="exist@gmail.com")
        assert r_ok.headers["location"] == "/?auth_google=registered"

        # 6. Disable self register -> blocks new Google user, allows existing
        ops.update_config({"allow_self_register": False})
        client.cookies.clear()
        r_new_blocked = _run_google_login_flow(client, app, sub="g_new_blocked", email="newbie@gmail.com")
        assert r_new_blocked.status_code == 302
        assert r_new_blocked.headers["location"] == "/?auth_error=register_disabled"

        client.cookies.clear()
        r_exist_ok = _run_google_login_flow(client, app, sub="g_existing", email="exist@gmail.com")
        assert r_exist_ok.status_code == 302
        assert r_exist_ok.headers["location"] == "/?auth_google=signed_in"

        # 7. Hot toggle allow_google_login=False
        ops.update_config({"allow_google_login": False})
        assert client.get("/api/v1/auth/me").json()["google_oauth_enabled"] is False
        r_disabled = client.get("/api/v1/auth/google/login", follow_redirects=False)
        assert r_disabled.status_code == 302
        assert r_disabled.headers["location"] == "/?auth_error=google_login_disabled"

        # 8. register_ip_hr_limit blocks excessive Google registrations
        ops.update_config({"allow_google_login": True, "allow_self_register": True, "register_ip_hr_limit": 2})
        client.cookies.clear()
        r_1 = _run_google_login_flow(client, app, sub="g_ip_1", email="ip1@gmail.com")
        assert r_1.headers["location"] == "/?auth_google=registered"
        client.cookies.clear()
        r_2 = _run_google_login_flow(client, app, sub="g_ip_2", email="ip2@gmail.com")
        # Note: g_existing earlier used register_ip hit #1, so ip1 was #2 and ip2 hits limit (limit=2)
        assert r_2.headers["location"] == "/?auth_error=register_rate_limited"


def test_google_set_initial_password_delete_cleanup_and_access_denied(tmp_path: Path, google_env: None) -> None:
    app, ops = _build_app(tmp_path)
    with TestClient(app, base_url="http://testserver") as client:
        hdr = {"Origin": "http://testserver"}
        r_cb = _run_google_login_flow(client, app, sub="g_sub_pw", email="pwuser@gmail.com")
        assert r_cb.headers["location"] == "/?auth_google=registered"

        # 9. Set initial local password without current_password
        r_pw = client.post(
            "/api/v1/auth/change-password",
            json={"current_password": None, "new_password": "MyNewPassword1!"},
            headers=hdr,
        )
        assert r_pw.status_code == 200
        assert r_pw.json()["user"]["has_password"] is True

        # Log in with local credentials
        client.cookies.clear()
        r_local = client.post(
            "/api/v1/auth/login",
            json={"username": "pwuser", "password": "MyNewPassword1!"},
            headers=hdr,
        )
        assert r_local.status_code == 200
        assert r_local.json()["user"]["username"] == "pwuser"

        # 10a. delete_user removes google_sub:* index
        assert "google_sub:g_sub_pw" in ops._stats
        ops.delete_user("pwuser", actor="admin", actor_is_break_glass=True)
        assert "google_sub:g_sub_pw" not in ops._stats

        # 10b. access_denied callback redirects cleanly & clears state cookie
        r_login = client.get("/api/v1/auth/google/login", follow_redirects=False)
        assert r_login.status_code == 302
        r_denied = client.get("/api/v1/auth/google/callback?error=access_denied", follow_redirects=False)
        assert r_denied.status_code == 302
        assert r_denied.headers["location"] == "/?auth_error=access_denied"
        assert client.cookies.get(OAUTH_STATE_COOKIE) in (None, "")


def test_google_oauth_config_hardening_and_public_diagnostics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Quote stripping works cleanly
    monkeypatch.setenv("GOOGLE_CLIENT_ID", ' "12345-abc.apps.googleusercontent.com" ')
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", " 'secret-val-xyz' ")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://kien1152005--vietlaw.us-east.modal.run/api/v1/auth/google/callback")
    cfg = GoogleOAuthConfig.from_env()
    assert cfg.client_id == "12345-abc.apps.googleusercontent.com"
    assert cfg.client_secret == "secret-val-xyz"
    assert cfg.is_configured is True
    diag = cfg.public_diagnostics()
    assert diag["configured"] is True
    assert diag["has_client_secret"] is True
    assert "secret-val-xyz" not in json.dumps(diag)

    # Malformed client_id disables Google OAuth cleanly
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "your_placeholder_client_id")
    bad_cfg = GoogleOAuthConfig.from_env()
    assert bad_cfg.client_id_format_valid is False
    assert bad_cfg.is_configured is False
    assert bad_cfg.public_diagnostics()["issue_vi"] is not None

    app, ops = _build_app(tmp_path)
    with TestClient(app, base_url="http://testserver") as client:
        assert client.get("/api/v1/auth/me").json()["google_oauth_enabled"] is False
        # Admin dashboard exposes safe diagnostics without leaking secret
        r_adm = client.post(
            "/api/v1/admin/login",
            json={"password": "super_secret_admin_123"},
            headers={"Origin": "http://testserver"},
        )
        assert r_adm.status_code == 200
        dash = client.get("/api/v1/admin/dashboard").json()
        assert dash["google_oauth_status"]["configured"] is False
        assert "secret-val-xyz" not in json.dumps(dash["google_oauth_status"])
