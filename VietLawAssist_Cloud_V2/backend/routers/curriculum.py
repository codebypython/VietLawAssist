"""Curriculum & Textbook routes for VietLawAssist Cloud V2."""
from __future__ import annotations

from typing import Any, Callable, Dict, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from VietLawAssist_Cloud_V2.data.text_norm import escape_fts5_query
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


def build_curriculum_router(textbook298: Any, run_blocking: Callable[..., Any]) -> APIRouter:
    router = APIRouter()

    async def book_call(method: str, *args: Any) -> Any:
        if textbook298 is None:
            raise HTTPException(404, "Disabled")
        from ..textbook298 import Unavailable

        try:
            result = await run_blocking(getattr(textbook298, method), *args)
        except Unavailable:
            raise HTTPException(503, "Academic index unavailable") from None
        if result is None:
            raise HTTPException(404, "Reference not found")
        return result

    @router.get("/api/v1/curriculum/units/{doc_id}", tags=["Curriculum"])
    async def book_unit(doc_id: str) -> Any:
        return await book_call("unit", doc_id)

    @router.get("/api/v1/curriculum/chapters", tags=["Curriculum"])
    async def curriculum_chapters(
        request: Request,
        source: Optional[Literal["legacy", "textbook_2023"]] = None,
    ) -> Dict[str, Any]:
        if source == "textbook_2023" or (source is None and textbook298 is not None):
            return await book_call("chapters")
        store: CorpusStore = request.app.state.corpus_store
        rows = store._conn.execute(
            """
            SELECT chunk_id, chapter_number, chapter_title, section_title, content, keywords
            FROM textbook_chunks
            ORDER BY chapter_number ASC, chunk_id ASC
            """
        ).fetchall()
        chapters_map: Dict[int, Dict[str, Any]] = {}
        total_barem = 0
        for r in rows:
            ch_num = int(r["chapter_number"])
            if ch_num not in chapters_map:
                chapters_map[ch_num] = {
                    "chapter_number": ch_num,
                    "chapter_title": r["chapter_title"],
                    "barem_sections": [],
                    "theory_units": [],
                }
            unit = {
                "chunk_id": r["chunk_id"],
                "section_title": r["section_title"],
                "content": r["content"],
                "keywords": r["keywords"] or "",
            }
            if "barem" in str(r["chunk_id"]).lower() or "barem" in str(r["section_title"]).lower():
                chapters_map[ch_num]["barem_sections"].append(unit)
                total_barem += 1
            else:
                chapters_map[ch_num]["theory_units"].append(unit)

        return {
            "total_chapters": len(chapters_map),
            "total_barem_sections": total_barem,
            "chapters": list(chapters_map.values()),
        }

    @router.get("/api/v1/curriculum/search", tags=["Curriculum"])
    async def curriculum_search(
        request: Request,
        q: str = Query(..., min_length=1),
        top_k: int = Query(5, ge=1, le=30),
        source: Optional[Literal["legacy", "textbook_2023"]] = None,
    ) -> Dict[str, Any]:
        if source == "textbook_2023":
            results = await book_call("search", q, top_k)
            return dict(query=q, total=len(results), results=results, textbook298=textbook298.info)
        store: CorpusStore = request.app.state.corpus_store
        escaped = escape_fts5_query(q)
        docs = store.search_fts_textbook(q, top_k=top_k) if escaped else []
        return {
            "query": q,
            "total": len(docs),
            "results": [
                {
                    "chunk_id": d.doc_id,
                    "chapter_number": d.chapter_number,
                    "chapter_title": d.chapter,
                    "section_title": d.title,
                    "content": d.content,
                    "keywords": d.keywords,
                    "fts_score": round(d.fts_score, 4),
                }
                for d in docs
            ],
        }

    return router
