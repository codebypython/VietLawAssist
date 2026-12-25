"""FastAPI routers package for VietLawAssist Cloud V2."""
from __future__ import annotations

from .chat import build_chat_router
from .corpus import build_corpus_router
from .curriculum import build_curriculum_router
from .health import build_health_router
from .model import build_model_router
from .verifiers import build_verifiers_router

__all__ = [
    "build_chat_router",
    "build_corpus_router",
    "build_curriculum_router",
    "build_health_router",
    "build_model_router",
    "build_verifiers_router",
]
