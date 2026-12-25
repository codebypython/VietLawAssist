"""Configuration for VietLawAssist Cloud V2 FastAPI Backend."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List

from pydantic import BaseModel, Field

_CLOUD_V2_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_RUNTIME_DIR = _CLOUD_V2_ROOT / "runtime_data"


class CloudV2Settings(BaseModel):
    """Runtime settings loaded from environment variables."""

    vllm_base_url: str = Field(
        default_factory=lambda: os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8000/v1").rstrip("/")
    )
    vllm_model: str = Field(
        default_factory=lambda: os.getenv("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct-AWQ")
    )
    vllm_api_key: str = Field(default_factory=lambda: os.getenv("VLLM_API_KEY", ""))
    corpus_db_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv("VIETLAW_V2_DB_PATH", str(_DEFAULT_RUNTIME_DIR / "vietlaw_v2.db"))
        )
    )
    sessions_db_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv("VIETLAW_SESSIONS_DB_PATH", str(_DEFAULT_RUNTIME_DIR / "sessions.db"))
        )
    )
    dense_index_dir: Path = Field(
        default_factory=lambda: Path(
            os.getenv("VIETLAW_DENSE_INDEX_DIR", str(_DEFAULT_RUNTIME_DIR / "indices"))
        )
    )
    frontend_dist_dir: Path = Field(
        default_factory=lambda: Path(
            os.getenv("VIETLAW_FRONTEND_DIST_DIR", str(_CLOUD_V2_ROOT / "frontend" / "dist"))
        )
    )
    load_neural_models: bool = Field(
        default_factory=lambda: os.getenv("VIETLAW_LOAD_NEURAL_MODELS", "0") == "1"
    )
    inheritance_follow_up: bool = Field(
        default_factory=lambda: os.getenv("VIETLAW_INHERITANCE_FOLLOW_UP", "0") == "1"
    )
    # Standalone solver and earlier clients keep their configured path. Campus opts in.
    model_first: bool = Field(
        default_factory=lambda: os.getenv("VIETLAW_MODEL_FIRST", "0") == "1"
    )
    legacy_evidence_rules: bool = Field(
        default_factory=lambda: os.getenv(
            "VIETLAW_LEGACY_EVIDENCE_RULES",
            "0" if os.getenv("VIETLAW_MODEL_FIRST", "0") == "1" else "1",
        ) == "1"
    )
    hybrid_symbolic_parser: bool = Field(
        default_factory=lambda: os.getenv(
            "VIETLAW_HYBRID_SYMBOLIC_PARSER",
            "1" if os.getenv("VIETLAW_MODEL_FIRST", "0") == "1" else "0",
        ) == "1"
    )
    v3_enabled: bool = Field(default_factory=lambda: os.getenv("VIETLAW_V3_ENABLED") == "1")
    v3_tokenizer_path: Path = Field(default_factory=lambda: Path(
        os.getenv("VIETLAW_V3_TOKENIZER_PATH", str(_DEFAULT_RUNTIME_DIR / "tokenizer"))))
    v3_academic_db: Path | None = Field(default_factory=lambda: os.getenv("VIETLAW_V3_ACADEMIC_DB") or None)
    v3_academic_sha256: str | None = Field(default_factory=lambda: os.getenv("VIETLAW_V3_ACADEMIC_SHA256") or None)
    v3_legal_db: Path | None = Field(default_factory=lambda: os.getenv("VIETLAW_V3_LEGAL_DB") or None)
    v3_legal_sha256: str | None = Field(default_factory=lambda: os.getenv("VIETLAW_V3_LEGAL_SHA256") or None)
    v3_model_revision: str | None = Field(default_factory=lambda: os.getenv("VIETLAW_V3_MODEL_REVISION") or None)
    v3_adapter_id: str | None = Field(default_factory=lambda: os.getenv("VIETLAW_V3_ADAPTER_ID") or None)
    prefer_verified_civil: bool = Field(
        default_factory=lambda: os.getenv("VIETLAW_PREFER_VERIFIED_CIVIL", "0") == "1"
    )
    strict_study_scope: bool = Field(
        default_factory=lambda: os.getenv("VIETLAW_STRICT_STUDY_SCOPE", "0") == "1"
    )
    thread_pool_workers: int = Field(
        default_factory=lambda: int(os.getenv("VIETLAW_THREAD_POOL_WORKERS", "12"))
    )
    compare_branch_timeout_sec: float = Field(
        default_factory=lambda: float(os.getenv("VIETLAW_COMPARE_BRANCH_TIMEOUT_SEC", "90.0"))
    )
    request_timeout_sec: float = Field(
        default_factory=lambda: float(os.getenv("VLLM_REQUEST_TIMEOUT_SEC", "120.0"))
    )
    ready_timeout_sec: float = Field(
        default_factory=lambda: float(os.getenv("VLLM_READY_TIMEOUT_SEC", "2.5"))
    )
    wake_timeout_sec: float = Field(
        default_factory=lambda: float(os.getenv("VLLM_WAKE_TIMEOUT_SEC", "120.0"))
    )
    allowed_origins: List[str] = Field(
        default_factory=lambda: _build_allowed_origins()
    )


def _build_allowed_origins() -> List[str]:
    origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:8012",
        "http://127.0.0.1:8012",
        "http://localhost:8088",
        "http://127.0.0.1:8088",
    ]
    extra = os.getenv("VIETLAW_ALLOWED_ORIGINS", "")
    if extra:
        origins.extend(o.strip() for o in extra.split(",") if o.strip())
    return list(dict.fromkeys(origins))
