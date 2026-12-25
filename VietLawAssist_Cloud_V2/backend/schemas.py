"""Pydantic request schemas for VietLawAssist Cloud V2 FastAPI endpoints."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from VietLawAssist_Cloud_V2.contracts.solver_models import (
    CriminalAgeInput,
    InheritanceCaseState,
    PatchOperation,
)


class ChatMessageItem(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    query: str
    session_id: Optional[str] = None
    request_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    )
    as_of: date | None = None
    inheritance_case_action: Literal["auto", "continue", "new"] = "auto"
    messages: List[ChatMessageItem] = Field(default_factory=list)
    model_type: Optional[str] = "cloud-v2"
    archetype_mode: Optional[str] = "AUTO"
    stream: bool = True
    follow_up_mode: Literal["none", "why_true_false", "what_if"] = "none"


class CompareRequest(BaseModel):
    query: str = Field(..., min_length=1)
    archetype_mode: Optional[str] = "AUTO"
    session_id: Optional[str] = None
    model_keys: Optional[List[str]] = Field(default=None, min_length=2, max_length=4)
    stream: bool = False


class WhatIfRequest(BaseModel):
    session_id: Optional[str] = None
    base_query: str
    modified_query: str
    mode: Optional[str] = "AUTO"
    as_of: Optional[date] = None
    base_summary: Optional[Dict[str, Any]] = None
    patches: List[PatchOperation] = Field(default_factory=list)


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=5, ge=1, le=50)
    dense_mode: Optional[str] = "auto"
    as_of: Optional[date] = None


class SwitchModelRequest(BaseModel):
    model_type: str


class WakeModelRequest(BaseModel):
    model_type: Optional[str] = "cloud-v2"


class QueryInspectRequest(BaseModel):
    query: str


class InheritanceVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    query: Optional[str] = ""
    slots_override: Optional[Dict[str, Any]] = None
    case_state: Optional[InheritanceCaseState] = None
    patches: Optional[List[PatchOperation]] = None


class CriminalAgeVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    query: Optional[str] = ""
    structured_input: Optional[CriminalAgeInput] = None


class GuardrailAuditRequest(BaseModel):
    text: str
    query: Optional[str] = ""
    archetype: Optional[str] = ""


class FeedbackRequest(BaseModel):
    session_id: Optional[str] = None
    turn_id: Optional[int] = None
    query: str = Field(..., min_length=1)
    mode: str = Field(default="AUTO")
    rating: int = Field(..., ge=-1, le=1)
    error_category: Optional[str] = None
    correction_note: Optional[str] = None
