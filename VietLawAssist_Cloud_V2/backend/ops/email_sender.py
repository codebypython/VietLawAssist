"""Email delivery helpers (Gmail SMTP / Resend HTTP API) for OTP verification."""
from __future__ import annotations

import asyncio
import html
import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Dict, Optional

import httpx


class EmailDeliveryError(Exception):
    """Raised when sending an email fails."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _clean_env_value(raw: Optional[str]) -> str:
    val = (raw or "").strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        val = val[1:-1].strip()
    return val


@dataclass(frozen=True)
class EmailSenderConfig:
    resend_api_key: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    email_from: str
    use_ssl: bool

    @classmethod
    def from_env(cls) -> "EmailSenderConfig":
        resend_key = _clean_env_value(os.environ.get("RESEND_API_KEY"))
        smtp_user = _clean_env_value(os.environ.get("SMTP_USERNAME"))
        smtp_pass = _clean_env_value(os.environ.get("SMTP_PASSWORD"))
        smtp_host = _clean_env_value(os.environ.get("SMTP_HOST"))
        if not smtp_host and smtp_user and smtp_pass:
            smtp_host = "smtp.gmail.com"
        use_ssl = _clean_env_value(os.environ.get("SMTP_USE_SSL")).lower() in ("1", "true", "yes")
        raw_port = _clean_env_value(os.environ.get("SMTP_PORT"))
        try:
            smtp_port = int(raw_port) if raw_port else (465 if use_ssl else 587)
        except ValueError:
            smtp_port = 465 if use_ssl else 587
        email_from = _clean_env_value(os.environ.get("EMAIL_FROM")) or smtp_user
        return cls(
            resend_api_key=resend_key,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_username=smtp_user,
            smtp_password=smtp_pass,
            email_from=email_from,
            use_ssl=use_ssl,
        )

    @property
    def provider(self) -> str:
        if self.resend_api_key and self.email_from:
            return "resend"
        if self.smtp_host and self.smtp_username and self.smtp_password and self.email_from:
            return "smtp"
        return "none"

    @property
    def is_configured(self) -> bool:
        return self.provider != "none"

    def public_diagnostics(self) -> Dict[str, Any]:
        sender = self.email_from
        preview = ""
        if sender and "@" in sender:
            local, dom = sender.split("@", 1)
            prefix = f"{local[:2]}***" if len(local) > 2 else "***"
            preview = f"{prefix}@{dom}"
        elif sender:
            preview = f"{sender[:3]}***"
        issue_vi: Optional[str] = None
        if not self.is_configured:
            issue_vi = "Chưa gắn Modal Secret vietlaw-email-smtp (SMTP Gmail hoặc Resend API)."
        return {
            "configured": self.is_configured,
            "provider": self.provider,
            "sender_preview": preview,
            "smtp_host": self.smtp_host if self.provider == "smtp" else "",
            "smtp_port": self.smtp_port if self.provider == "smtp" else None,
            "issue_vi": issue_vi,
        }


def _build_otp_email_content(*, to_email: str, username: str, otp: str, ttl_minutes: int) -> tuple[str, str, str]:
    subject = f"[VietLawAssist] Mã xác thực email của bạn: {otp}"
    plain = (
        f"Xin chào {username},\n\n"
        f"Mã xác thực email VietLawAssist của bạn là: {otp}\n"
        f"Mã có hiệu lực trong {ttl_minutes} phút.\n\n"
        "Nếu bạn không yêu cầu cập nhật email này, vui lòng bỏ qua thư và đổi mật khẩu tài khoản."
    )
    safe_user = html.escape(username)
    safe_otp = html.escape(otp)
    safe_email = html.escape(to_email)
    html_body = (
        '<div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;max-width:520px;margin:0 auto;'
        'padding:24px;background:#FAF9F6;color:#111111;border:1px solid #D8E2DD;border-radius:12px;">'
        '<div style="font-size:15px;font-weight:700;color:#1B2A4A;margin-bottom:12px;">VietLawAssist · Xác thực Email</div>'
        f'<p style="font-size:14px;line-height:1.6;margin:0 0 12px;">Xin chào <strong>{safe_user}</strong>,</p>'
        f'<p style="font-size:14px;line-height:1.6;margin:0 0 16px;">Bạn đã yêu cầu xác thực địa chỉ email <strong>{safe_email}</strong> cho tài khoản VietLawAssist. Mã OTP gồm 6 chữ số của bạn là:</p>'
        f'<div style="font-size:28px;font-weight:700;letter-spacing:6px;text-align:center;padding:14px 16px;'
        f'background:#1B2A4A;color:#FFFFFF;border-radius:10px;margin:0 0 16px;">{safe_otp}</div>'
        f'<p style="font-size:13px;line-height:1.5;color:#475569;margin:0;">Mã có hiệu lực trong <strong>{int(ttl_minutes)} phút</strong>. Không chia sẻ mã này với bất kỳ ai.</p>'
        "</div>"
    )
    return subject, plain, html_body


def send_email_verification_otp_sync(
    cfg: EmailSenderConfig,
    *,
    to_email: str,
    username: str,
    otp: str,
    ttl_minutes: int = 10,
) -> None:
    """Send 6-digit OTP email synchronously via SMTP (used directly or via asyncio.to_thread)."""
    if cfg.provider != "smtp":
        raise EmailDeliveryError("email_not_configured", "Cấu hình SMTP chưa sẵn sàng.")
    subject, plain, html_body = _build_otp_email_content(
        to_email=to_email, username=username, otp=otp, ttl_minutes=ttl_minutes
    )
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.email_from
    msg["To"] = to_email
    msg.set_content(plain)
    msg.add_alternative(html_body, subtype="html")

    ctx = ssl.create_default_context()
    try:
        if cfg.use_ssl:
            with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=15, context=ctx) as server:
                server.login(cfg.smtp_username, cfg.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=15) as server:
                server.ehlo()
                server.starttls(context=ctx)
                server.ehlo()
                server.login(cfg.smtp_username, cfg.smtp_password)
                server.send_message(msg)
    except Exception as exc:
        raise EmailDeliveryError("email_send_failed", "Không thể gửi email qua SMTP lúc này.") from exc


async def send_email_verification_otp_async(
    cfg: EmailSenderConfig,
    *,
    to_email: str,
    username: str,
    otp: str,
    ttl_minutes: int = 10,
) -> None:
    """Send 6-digit OTP email via Resend HTTP API or SMTP."""
    if not cfg.is_configured:
        raise EmailDeliveryError("email_not_configured", "Hệ thống chưa cấu hình cổng gửi email xác thực.")
    if cfg.provider == "resend":
        subject, plain, html_body = _build_otp_email_content(
            to_email=to_email, username=username, otp=otp, ttl_minutes=ttl_minutes
        )
        try:
            async with httpx.AsyncClient(timeout=15.0, verify=True) as client:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {cfg.resend_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": cfg.email_from,
                        "to": [to_email],
                        "subject": subject,
                        "text": plain,
                        "html": html_body,
                    },
                )
        except httpx.HTTPError as exc:
            raise EmailDeliveryError("email_send_failed", "Không thể kết nối máy chủ gửi email Resend.") from exc
        if resp.status_code not in (200, 201, 202):
            raise EmailDeliveryError("email_send_failed", f"Cổng gửi email từ chối yêu cầu (HTTP {resp.status_code}).")
        return

    await asyncio.to_thread(
        send_email_verification_otp_sync,
        cfg,
        to_email=to_email,
        username=username,
        otp=otp,
        ttl_minutes=ttl_minutes,
    )
