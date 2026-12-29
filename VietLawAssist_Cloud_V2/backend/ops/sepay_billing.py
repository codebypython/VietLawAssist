"""SePay VietQR & Webhook verification helpers for VietLawAssist SaaS billing."""
from __future__ import annotations

import hmac
import os
import re
import secrets
from dataclasses import dataclass
from typing import Any, List, Optional
from urllib.parse import quote, urlencode

from pydantic import BaseModel, ConfigDict

# Unambiguous uppercase alphabet (excludes 0/O, 1/I) so bank memos never misread
_TRANSFER_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_TRANSFER_NOTE_RE = re.compile(r"(?<![A-Z0-9])(VL[A-Z0-9]{8})(?![A-Z0-9])", re.IGNORECASE)
_LEGACY_ORDER_ID_RE = re.compile(r"(?<![A-Z0-9])(VLA[- ]?\d{8}[- ]?[A-F0-9]{4})(?![A-Z0-9])", re.IGNORECASE)

SEPAY_QR_BASE_URL = "https://qr.sepay.vn/img"
VIETQR_FALLBACK_BASE_URL = "https://img.vietqr.io/image"


def generate_transfer_note() -> str:
    """Generate a bank-safe short transfer code: VL + 8 unambiguous uppercase chars."""
    suffix = "".join(secrets.choice(_TRANSFER_CODE_ALPHABET) for _ in range(8))
    return f"VL{suffix}"


def extract_transfer_notes(
    content: str = "",
    description: str = "",
    code: str = "",
) -> List[str]:
    """Extract normalized transfer codes from bank webhook memo fields."""
    seen: set[str] = set()
    found: List[str] = []
    combined = " ".join(part for part in (code, content, description) if part)
    for match in _TRANSFER_NOTE_RE.finditer(combined):
        token = match.group(1).upper()
        if token not in seen:
            seen.add(token)
            found.append(token)
    for match in _LEGACY_ORDER_ID_RE.finditer(combined):
        token = re.sub(r"[^A-Z0-9]", "", match.group(1).upper())
        if token not in seen:
            seen.add(token)
            found.append(token)
    return found


def normalize_digits(value: Optional[str]) -> str:
    return re.sub(r"\D+", "", value or "")


def verify_sepay_api_key(auth_header: Optional[str], expected_key: str) -> bool:
    """Verify SePay Authorization header ('Apikey <key>') using constant-time compare."""
    expected = (expected_key or "").strip()
    if not expected or not auth_header:
        return False
    parts = auth_header.strip().split(None, 1)
    if len(parts) != 2:
        return False
    scheme, token = parts[0].lower(), parts[1].strip()
    if scheme != "apikey" or not token:
        return False
    return hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


class SePayWebhookPayload(BaseModel):
    """Permissive schema for SePay incoming transaction webhooks."""

    model_config = ConfigDict(extra="ignore")

    id: Optional[int | str] = None
    gateway: Optional[str] = None
    transactionDate: Optional[str] = None
    accountNumber: Optional[str] = None
    subAccount: Optional[str] = None
    code: Optional[str] = None
    content: Optional[str] = None
    transferType: Optional[str] = None
    description: Optional[str] = None
    transferAmount: int | float = 0
    referenceCode: Optional[str] = None
    accumulated: Optional[int | float] = None


@dataclass(frozen=True)
class SePayConfig:
    bank_code: str
    account_number: str
    account_name: str
    webhook_api_key: str
    qr_template: str = "compact"

    @classmethod
    def from_env(cls) -> "SePayConfig":
        return cls(
            bank_code=(os.environ.get("SEPAY_BANK_CODE") or "").strip(),
            account_number=(os.environ.get("SEPAY_ACCOUNT_NUMBER") or "").strip(),
            account_name=(os.environ.get("SEPAY_ACCOUNT_NAME") or "").strip(),
            webhook_api_key=(os.environ.get("SEPAY_WEBHOOK_API_KEY") or "").strip(),
            qr_template=(os.environ.get("SEPAY_QR_TEMPLATE") or "compact").strip() or "compact",
        )

    @property
    def is_qr_configured(self) -> bool:
        return bool(self.bank_code and self.account_number)

    @property
    def is_webhook_configured(self) -> bool:
        return bool(self.webhook_api_key)

    @property
    def is_fully_configured(self) -> bool:
        return self.is_qr_configured and self.is_webhook_configured

    def build_qr_url(self, amount_vnd: int, transfer_note: str) -> Optional[str]:
        if not self.is_qr_configured:
            return None
        params: dict[str, Any] = {
            "acc": self.account_number,
            "bank": self.bank_code,
            "amount": max(0, int(amount_vnd)),
            "des": transfer_note,
            "template": self.qr_template,
        }
        return f"{SEPAY_QR_BASE_URL}?{urlencode(params)}"

    def build_vietqr_fallback_url(self, amount_vnd: int, transfer_note: str) -> Optional[str]:
        if not self.is_qr_configured:
            return None
        bank_seg = quote(self.bank_code, safe="")
        acc_seg = quote(self.account_number, safe="")
        params: dict[str, Any] = {
            "amount": max(0, int(amount_vnd)),
            "addInfo": transfer_note,
        }
        if self.account_name:
            params["accountName"] = self.account_name
        return f"{VIETQR_FALLBACK_BASE_URL}/{bank_seg}-{acc_seg}-compact2.png?{urlencode(params)}"

    def public_bank_info(self) -> dict[str, Any]:
        """Return safe, non-secret bank & provider status for frontend UI."""
        return {
            "provider": "sepay" if self.is_qr_configured else "vietqr_demo",
            "qr_configured": self.is_qr_configured,
            "auto_confirm_enabled": self.is_fully_configured,
            "bank_code": self.bank_code if self.is_qr_configured else None,
            "account_number": self.account_number if self.is_qr_configured else None,
            "account_name": self.account_name if self.is_qr_configured else None,
        }
