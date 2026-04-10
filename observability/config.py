"""
Configuration, path resolution, and strict secret redaction for the System Observability Console.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")
_PROVIDER_TOK_RE = re.compile(
    r"\b(?:ghp_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|AIza[A-Za-z0-9_-]{20,}|hf_[A-Za-z0-9]{12,})\b"
)
_KV_SECRET_RE = re.compile(
    r"([\"']?(?:api_key|OPENAI_API_KEY|ROUTER_MASTER_KEY|KAGGLE_KEY|KAGGLE_API_TOKEN|token|secret|password|authorization)[\"']?\s*[:=]\s*[\"']?)([^\"'\s,\r\n}]+)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"(Bearer\s+)([A-Za-z0-9._-]{8,})", re.IGNORECASE)


def mask_secret_value(val: str) -> str:
    """Return prefix/suffix masked representation of a secret string."""
    s = (val or "").strip()
    if s == "[REDACTED]":
        return s
    if len(s) <= 10:
        return "[REDACTED]"
    return f"{s[:7]}...{s[-4:]}"


def redact_secrets(text: str) -> str:
    """Redact API keys, bearer tokens, and secret key-value pairs in logs/configs."""
    if not text:
        return ""
    out = _SK_RE.sub(lambda m: mask_secret_value(m.group(0)), text)
    out = _PROVIDER_TOK_RE.sub(lambda m: mask_secret_value(m.group(0)), out)
    out = _BEARER_RE.sub(lambda m: f"{m.group(1)}{mask_secret_value(m.group(2))}", out)
    out = _KV_SECRET_RE.sub(lambda m: f"{m.group(1)}{mask_secret_value(m.group(2))}", out)
    return out


@dataclass
class ObserverPaths:
    project_root: Path
    working_kit_dir: Path
    hermes_home: Path
    hermes_local_home: Path
    nine_router_dir: Path
    headroom_dir: Path
    pm2_home: Path
    telemetry_log_path: Path

    @classmethod
    def discover(
        cls,
        project_root: Optional[Path] = None,
        working_kit_dir: Optional[Path] = None,
        hermes_home: Optional[Path] = None,
        hermes_local_home: Optional[Path] = None,
        nine_router_dir: Optional[Path] = None,
        headroom_dir: Optional[Path] = None,
        pm2_home: Optional[Path] = None,
        telemetry_log_path: Optional[Path] = None,
    ) -> "ObserverPaths":
        proj = project_root or Path(__file__).resolve().parent.parent
        wk = working_kit_dir or Path(os.environ.get("WORKING_KIT_DIR", r"D:\Working-kit"))
        home = Path.home()
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        localappdata = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))

        h_home = hermes_home or Path(os.environ.get("HERMES_HOME", home / ".hermes"))
        h_local = hermes_local_home or (localappdata / "hermes")
        nr_dir = nine_router_dir or (appdata / "9router")
        hr_dir = headroom_dir or (home / ".headroom")
        p_home = pm2_home or Path(os.environ.get("PM2_HOME", home / ".pm2"))
        t_log = telemetry_log_path or Path(
            os.environ.get(
                "VIETLAW_TELEMETRY_LOG",
                str(proj / "academic_governance" / "loop_runs" / "telemetry_events.jsonl"),
            )
        )

        return cls(
            project_root=proj,
            working_kit_dir=wk,
            hermes_home=h_home,
            hermes_local_home=h_local,
            nine_router_dir=nr_dir,
            headroom_dir=hr_dir,
            pm2_home=p_home,
            telemetry_log_path=t_log,
        )
