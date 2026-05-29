"""
VietLawAssist Unified — Search API Endpoint (/api/v1/search)
=============================================================
Hybrid Retrieval kết hợp BM25Okapi và Dense Cosine qua RRF (k=60).
"""

import asyncio
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from engine.app.services.hybrid_retrieval import hybrid_retriever, SearchResponse
from engine.app.core.query_preprocessor import query_preprocessor
from engine.app.core.quota_manager import enforce_student_quota

router = APIRouter()


class SearchQueryRequest(BaseModel):
    query: str = Field(..., description="Từ khóa hoặc điều luật cần tra cứu")
    top_k: int = Field(5, ge=1, le=50, description="Số lượng điều luật trả về tối đa (1-50)")
    dense_mode: str = Field("auto", description="Chế độ biểu diễn vector ('auto' với BKAI Bi-Encoder hoặc 'feature_hashing')")


@router.post("/search", response_model=SearchResponse)
async def search_endpoint(request: SearchQueryRequest, raw_request: Request, response: Response):
    """
    Tìm kiếm văn bản pháp luật Hybrid (SQLite FTS5 Sparse + Feature Hashing Dense + RRF k=60).
    - Tiền xử lý truy vấn: Sửa lỗi OCR dính chữ 'đ', chuẩn hóa viết tắt.
    - Điều tiết hạn mức truy vấn của sinh viên (Student Usage Quota).
    - Chạy trong threadpool tránh block async event loop (Khắc phục A2).
    """
    quota_info = enforce_student_quota(raw_request)
    response.headers["X-RateLimit-Limit"] = str(quota_info.get("limit_minute", 30))
    response.headers["X-RateLimit-Remaining"] = str(quota_info.get("remaining_minute", 30))
    response.headers["X-RateLimit-Reset"] = str(quota_info.get("reset_minute", 0))

    clean_q = query_preprocessor.rewrite_legal_query(request.query)
    return await asyncio.to_thread(
        hybrid_retriever.search,
        query=clean_q,
        top_k=request.top_k,
        dense_mode=request.dense_mode
    )


@router.get("/search", response_model=SearchResponse)
async def search_get_endpoint(
    q: str,
    raw_request: Request,
    response: Response,
    top_k: int = Query(5, ge=1, le=50),
    dense_mode: str = Query("auto")
):
    """
    GET request hỗ trợ tra cứu nhanh điều luật qua URL parameter.
    Chạy trong threadpool tránh block async event loop (Khắc phục A2).
    """
    quota_info = enforce_student_quota(raw_request)
    response.headers["X-RateLimit-Limit"] = str(quota_info.get("limit_minute", 30))
    response.headers["X-RateLimit-Remaining"] = str(quota_info.get("remaining_minute", 30))
    response.headers["X-RateLimit-Reset"] = str(quota_info.get("reset_minute", 0))

    clean_q = query_preprocessor.rewrite_legal_query(q)
    return await asyncio.to_thread(
        hybrid_retriever.search,
        query=clean_q,
        top_k=top_k,
        dense_mode=dense_mode
    )
