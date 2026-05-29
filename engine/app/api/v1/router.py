"""
VietLawAssist Unified — API v1 Router Registration (router.py)
==============================================================
"""

from fastapi import APIRouter
from engine.app.api.v1.endpoints import chat, search, telemetry, model, knowledge, verifiers

api_router = APIRouter()

api_router.include_router(chat.router, tags=["Chat & Streaming"])
api_router.include_router(search.router, tags=["Hybrid Search"])
api_router.include_router(telemetry.router, tags=["System Telemetry"])
api_router.include_router(model.router, tags=["Model Management"])
api_router.include_router(knowledge.router, tags=["Legal Corpus & Curriculum Hub"])
api_router.include_router(verifiers.router, tags=["Symbolic Verifiers & Citation Audit"])
