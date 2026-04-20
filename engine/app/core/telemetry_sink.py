"""
VietLawAssist Unified -- Durable JSONL Telemetry Event Sink
============================================================
Fail-open, thread-safe append-only JSONL trace writer capturing real-time
inference, retrieval, guardrail, and autonomous loop steps for the System
Observability Console without impacting runtime latency or test isolation.
"""

import contextlib
import contextvars
import datetime
import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Iterator, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_TELEMETRY_LOG = PROJECT_ROOT / "academic_governance" / "loop_runs" / "telemetry_events.jsonl"

_WRITE_LOCK = threading.Lock()
_SUPPRESS_MODEL_TRACE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "vietlaw_suppress_model_trace", default=False
)

_SECRET_PATTERNS = [
    re.compile(r"(sk-[A-Za-z0-9_-]{6})[A-Za-z0-9_-]{6,}"),
    re.compile(r"\b(ghp_[A-Za-z0-9]{6})[A-Za-z0-9]{10,}\b"),
    re.compile(r"\b(github_pat_[A-Za-z0-9_]{6})[A-Za-z0-9_]{10,}\b"),
    re.compile(r"\b(AIza[A-Za-z0-9_-]{4})[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\b(hf_[A-Za-z0-9]{4})[A-Za-z0-9]{8,}\b"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._-]{8,}", re.IGNORECASE),
    re.compile(
        r"([\"']?(?:api_key|OPENAI_API_KEY|ROUTER_MASTER_KEY|KAGGLE_KEY|KAGGLE_API_TOKEN|token|secret|password|authorization)[\"']?\s*[:=]\s*[\"']?)([^\"'\s,\r\n}]+)",
        re.IGNORECASE,
    ),
]


def redact_text(text: str) -> str:
    """Scrub secret tokens/API keys before persisting or displaying telemetry."""
    if not text:
        return ""
    out = str(text)
    out = _SECRET_PATTERNS[0].sub(r"\1...[REDACTED]", out)
    out = _SECRET_PATTERNS[1].sub(r"\1...[REDACTED]", out)
    out = _SECRET_PATTERNS[2].sub(r"\1...[REDACTED]", out)
    out = _SECRET_PATTERNS[3].sub(r"\1...[REDACTED]", out)
    out = _SECRET_PATTERNS[4].sub(r"\1...[REDACTED]", out)
    out = _SECRET_PATTERNS[5].sub(r"\1[REDACTED]", out)
    out = _SECRET_PATTERNS[6].sub(r"\1[REDACTED]", out)
    return out


@contextlib.contextmanager
def suppress_model_trace() -> Iterator[None]:
    """Suppress duplicate model_registry trace emission inside higher-level probe wrappers."""
    token = _SUPPRESS_MODEL_TRACE.set(True)
    try:
        yield
    finally:
        _SUPPRESS_MODEL_TRACE.reset(token)


def is_model_trace_suppressed() -> bool:
    return bool(_SUPPRESS_MODEL_TRACE.get())


def resolve_telemetry_log_path() -> Optional[Path]:
    """Resolve target JSONL path; skip writing to production log during pytest unless explicitly overridden."""
    override = os.getenv("VIETLAW_TELEMETRY_LOG", "").strip()
    if override:
        return Path(override)
    if os.getenv("VIETLAW_DISABLE_TELEMETRY_SINK") == "1":
        return None
    if os.getenv("PYTEST_CURRENT_TEST"):
        return None
    return DEFAULT_TELEMETRY_LOG


def emit_telemetry_event(
    source: str,
    event_type: str,
    payload: dict[str, Any],
    actor: str = "system",
    status: str = "OK",
    log_path: Optional[Path] = None,
) -> bool:
    """Append a single structured telemetry event cleanly and fail-open."""
    try:
        target = log_path or resolve_telemetry_log_path()
        if target is None:
            return False

        record = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "source": source,
            "actor": actor,
            "event_type": event_type,
            "status": status,
            "payload": payload,
        }
        line = redact_text(json.dumps(record, ensure_ascii=False))
        target.parent.mkdir(parents=True, exist_ok=True)
        with _WRITE_LOCK:
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return True
    except Exception:
        return False
