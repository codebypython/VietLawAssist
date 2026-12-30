"""Tests for Phase 12 automated SePay VietQR billing, webhook idempotency, and order expiry."""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from VietLawAssist_Cloud_V2.backend.ops.sepay_billing import (
    SePayConfig,
    extract_transfer_notes,
    generate_transfer_note,
    verify_sepay_api_key,
)
from VietLawAssist_Cloud_V2.backend.ops_routes import register_ops_routes
from VietLawAssist_Cloud_V2.backend.ops_store import OpsStore


def _build_test_app(monkeypatch, *, configure_sepay: bool = True):
    monkeypatch.setenv("VIETLAW_ADMIN_PASSWORD", "Adm1n#Pass99")
    monkeypatch.setenv("VIETLAW_SESSION_SECRET", "unit-test-session-secret-phase12")
    if configure_sepay:
        monkeypatch.setenv("SEPAY_BANK_CODE", "MBBank")
        monkeypatch.setenv("SEPAY_ACCOUNT_NUMBER", "0123456789")
        monkeypatch.setenv("SEPAY_ACCOUNT_NAME", "NGUYEN VAN A")
        monkeypatch.setenv("SEPAY_WEBHOOK_API_KEY", "sepay_secret_key_test_123")
    else:
        for k in ("SEPAY_BANK_CODE", "SEPAY_ACCOUNT_NUMBER", "SEPAY_ACCOUNT_NAME", "SEPAY_WEBHOOK_API_KEY"):
            monkeypatch.delenv(k, raising=False)

    app = FastAPI()
    app.state.allowed_origins = ("http://testserver",)
    store = OpsStore({}, {}, {}, "Adm1n#Pass99")
    register_ops_routes(app, store)
    return app, store, TestClient(app)


def test_sepay_helpers_transfer_note_regex_qr_and_apikey():
    note = generate_transfer_note()
    assert re.fullmatch(r"VL[2-9A-HJ-NP-Z]{8}", note)

    extracted = extract_transfer_notes(
        content=f"MBVCB.123456789.{note.lower()}.CT tu 0987654321",
        description="",
        code="",
    )
    assert extracted == [note]

    assert verify_sepay_api_key("Apikey sepay_secret_123", "sepay_secret_123") is True
    assert verify_sepay_api_key("apikey sepay_secret_123", "sepay_secret_123") is True
    assert verify_sepay_api_key("Bearer sepay_secret_123", "sepay_secret_123") is False
    assert verify_sepay_api_key("Apikey wrong", "sepay_secret_123") is False

    cfg = SePayConfig(
        bank_code="MBBank",
        account_number="0123456789",
        account_name="NGUYEN VAN A",
        webhook_api_key="secret",
    )
    qr = cfg.build_qr_url(60000, note)
    assert qr is not None
    assert "qr.sepay.vn/img" in qr
    assert "amount=60000" in qr
    assert f"des={note}" in qr
    pub = cfg.public_bank_info()
    assert pub["auto_confirm_enabled"] is True
    assert "webhook_api_key" not in pub


def test_sepay_webhook_unconfigured_and_unauthorized(monkeypatch):
    _, _, client_unconf = _build_test_app(monkeypatch, configure_sepay=False)
    r_503 = client_unconf.post(
        "/api/v1/billing/webhook/sepay",
        json={"id": 1, "transferType": "in", "transferAmount": 30000, "content": "VL23456789"},
    )
    assert r_503.status_code == 503

    _, _, client = _build_test_app(monkeypatch, configure_sepay=True)
    r_401 = client.post(
        "/api/v1/billing/webhook/sepay",
        headers={"Authorization": "Apikey wrong_key"},
        json={"id": 1, "transferType": "in", "transferAmount": 30000, "content": "VL23456789"},
    )
    assert r_401.status_code == 401


def test_sepay_webhook_auto_approve_idempotency_and_edge_cases(monkeypatch):
    _, store, client = _build_test_app(monkeypatch, configure_sepay=True)
    headers_origin = {"Origin": "http://testserver"}
    reg = client.post(
        "/api/v1/auth/register",
        headers=headers_origin,
        json={"username": "buyer01", "password": "Password123!"},
    )
    assert reg.status_code == 200
    assert reg.json()["user"]["credits"] == 5

    # Create PLUS order (30,000 VND, +60 credits)
    ord_res = client.post(
        "/api/v1/billing/orders",
        headers=headers_origin,
        json={"target_plan": "PLUS"},
    )
    assert ord_res.status_code == 200
    order = ord_res.json()["order"]
    assert order["status"] == "PENDING"
    assert order["auto_confirm_enabled"] is True
    assert "qr.sepay.vn/img" in order["qr_url"]
    note = order["transfer_note"]

    # Outgoing transfer is ignored
    r_out = client.post(
        "/api/v1/billing/webhook/sepay",
        headers={"Authorization": "Apikey sepay_secret_key_test_123"},
        json={"id": 100, "transferType": "out", "transferAmount": 30000, "content": note},
    )
    assert r_out.status_code == 200
    assert r_out.json()["outcome"] == "ignored_outgoing"

    # Underpayment keeps order PENDING and does not grant credits
    r_under = client.post(
        "/api/v1/billing/webhook/sepay",
        headers={"Authorization": "Apikey sepay_secret_key_test_123"},
        json={
            "id": 101,
            "gateway": "MBBank",
            "accountNumber": "0123456789",
            "transferType": "in",
            "transferAmount": 10000,
            "content": f"CHUYEN KHOAN {note}",
            "referenceCode": "FT101",
        },
    )
    assert r_under.status_code == 200
    assert r_under.json()["outcome"] == "underpaid"
    me_after_under = client.get("/api/v1/auth/me").json()
    assert me_after_under["user"]["plan"] == "FREE"
    assert me_after_under["user"]["credits"] == 5

    # Full payment auto-approves, upgrades to PLUS, and grants +60 credits
    r_ok = client.post(
        "/api/v1/billing/webhook/sepay",
        headers={"Authorization": "Apikey sepay_secret_key_test_123"},
        json={
            "id": 102,
            "gateway": "MBBank",
            "accountNumber": "0123456789",
            "transferType": "in",
            "transferAmount": 30000,
            "content": f"MBVCB.999.{note}.CT",
            "referenceCode": "FT102",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["outcome"] == "approved"
    assert r_ok.json()["order"]["status"] == "APPROVED"
    assert r_ok.json()["order"]["approval_source"] == "sepay_webhook"
    assert r_ok.json()["order"]["external_txn_id"] == "102"

    me_after_ok = client.get("/api/v1/auth/me").json()
    assert me_after_ok["user"]["plan"] == "PLUS"
    assert me_after_ok["user"]["credits"] == 65
    assert me_after_ok["user"]["invoices"][-1]["approval_source"] == "sepay_webhook"

    # Duplicate webhook with same transaction id is ignored (no double-credit)
    r_dup = client.post(
        "/api/v1/billing/webhook/sepay",
        headers={"Authorization": "Apikey sepay_secret_key_test_123"},
        json={
            "id": 102,
            "gateway": "MBBank",
            "accountNumber": "0123456789",
            "transferType": "in",
            "transferAmount": 30000,
            "content": f"MBVCB.999.{note}.CT",
            "referenceCode": "FT102",
        },
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["outcome"] == "duplicate_ignored"
    assert client.get("/api/v1/auth/me").json()["user"]["credits"] == 65

    # Expired order cannot be auto-activated by late webhook
    ord2 = client.post("/api/v1/billing/orders", headers=headers_origin, json={"target_plan": "PRO"}).json()["order"]
    orders_raw = list(store._get(store._stats, "upgrade_orders", []))
    for o in orders_raw:
        if o["order_id"] == ord2["order_id"]:
            o["expires_ts"] = time.time() - 60.0
    store._set(store._stats, "upgrade_orders", orders_raw)

    r_late = client.post(
        "/api/v1/billing/webhook/sepay",
        headers={"Authorization": "Apikey sepay_secret_key_test_123"},
        json={
            "id": 103,
            "gateway": "MBBank",
            "accountNumber": "0123456789",
            "transferType": "in",
            "transferAmount": 60000,
            "content": ord2["transfer_note"],
            "referenceCode": "FT103",
        },
    )
    assert r_late.status_code == 200
    assert r_late.json()["outcome"] == "order_not_pending"
    assert r_late.json()["order_status"] == "EXPIRED"
    assert client.get("/api/v1/auth/me").json()["user"]["plan"] == "PLUS"


def test_admin_test_sepay_webhook_requires_super_admin_and_toggle(monkeypatch):
    _, store, client = _build_test_app(monkeypatch, configure_sepay=False)
    headers_origin = {"Origin": "http://testserver"}
    client.post(
        "/api/v1/auth/register",
        headers=headers_origin,
        json={"username": "student01", "password": "Password123!"},
    )
    order = client.post("/api/v1/billing/orders", headers=headers_origin, json={"target_plan": "PRO"}).json()["order"]

    # Admin login
    adm = client.post("/api/v1/admin/login", headers=headers_origin, json={"password": "Adm1n#Pass99"})
    assert adm.status_code == 200

    # Disabled by default in config -> 403
    r_disabled = client.post(f"/api/v1/admin/orders/{order['order_id']}/test-sepay-webhook", headers=headers_origin, json={})
    assert r_disabled.status_code == 403

    # Enable toggle -> 200 and upgrades student01 to PRO
    cfg_res = client.patch(
        "/api/v1/admin/config",
        headers=headers_origin,
        json={"allow_sepay_test_webhook": True, "order_expiry_minutes": 20},
    )
    assert cfg_res.status_code == 200
    assert cfg_res.json()["config"]["allow_sepay_test_webhook"] is True
    assert cfg_res.json()["config"]["order_expiry_minutes"] == 20

    r_ok = client.post(f"/api/v1/admin/orders/{order['order_id']}/test-sepay-webhook", headers=headers_origin, json={})
    assert r_ok.status_code == 200
    assert r_ok.json()["outcome"] == "approved"
    assert r_ok.json()["order"]["approval_source"] == "sepay_test_webhook"
    assert r_ok.json()["user"]["plan"] == "PRO"
    assert r_ok.json()["user"]["credits"] == 205


def test_security_headers_csp_allows_sepay_and_vietqr_images():
    from VietLawAssist_Cloud_V2.backend.security import SecurityHeadersMiddleware

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/ping")
    def _ping():
        return {"ok": True}

    client = TestClient(app)
    res = client.get("/ping")
    assert res.status_code == 200
    csp = res.headers.get("content-security-policy", "")
    assert csp
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    img_src = next((part.strip() for part in csp.split(";") if part.strip().startswith("img-src ")), "")
    assert "'self'" in img_src
    assert "data:" in img_src
    assert "blob:" in img_src
    assert "https://qr.sepay.vn" in img_src
    assert "https://img.vietqr.io" in img_src
