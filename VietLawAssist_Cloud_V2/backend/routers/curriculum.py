"""Curriculum & Textbook routes for VietLawAssist Cloud V2."""
from __future__ import annotations

import hashlib
from typing import Any, Callable, Dict, Literal, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query, Request, Response

from VietLawAssist_Cloud_V2.data.text_norm import escape_fts5_query
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

_DUT_CHAPTER_TITLES: Dict[int, str] = {
    0: "Chương 0: Khung lý luận & Phương pháp giải đề",
    1: "Chương 1: Lý luận chung về Nhà nước & Bộ máy Nhà nước CHXHCN Việt Nam",
    2: "Chương 2: Lý luận chung về Pháp luật & Hệ thống Văn bản QPPL",
    3: "Chương 3: Quy phạm pháp luật & Thực hiện pháp luật",
    4: "Chương 4: Quan hệ pháp luật & Sự kiện pháp lý",
    5: "Chương 5: Vi phạm pháp luật & Trách nhiệm pháp lý",
    6: "Chương 6: Pháp luật Dân sự, Thừa kế, Hôn nhân & Lao động",
    7: "Chương 7: Pháp luật Hình sự & Tố tụng hình sự",
    8: "Chương 8: Pháp luật Hành chính & Xử phạt VPHC",
    9: "Chương 9: Pháp luật về Phòng, chống tham nhũng",
}

_CHUNK_CHAPTER_OVERRIDES: Dict[str, int] = {
    "PR_GT_PLDC_CH0_GENERAL": 0,
    "PR_GT_PLDC_TRUE_FALSE_METHOD": 0,
    "PR_GT_PLDC_CH2_TRUE_FALSE": 0,
    "PR_TMU_PLDC_CH1_NHA_NUOC": 1,
    "PR_TMU_PLDC_CH2_PHAP_LUAT": 2,
    "PR_GT_PLDC_CH1_QPPL": 3,
    "PR_GT_PLDC_QPPL_STRUCTURE": 3,
    "PR_TMU_PLDC_CH3_QPPL": 3,
    "TH_CH04_SEC01_QPPL_STRUCTURE": 3,
    "TH_CH04_SEC02_QPPL_EXPRESSION": 3,
    "TH_CH05_SEC01_LAW_IMPLEMENTATION": 3,
    "PR_TMU_PLDC_CH4_QHPL": 4,
    "TH_CH04_SEC03_QHPL_ELEMENTS": 4,
    "TH_CH04_SEC04_LEGAL_EVENTS": 4,
    "PR_GT_PLDC_CH2_VPPL": 5,
    "PR_GT_PLDC_VPPL_ELEMENTS": 5,
    "PR_TMU_PLDC_CH5_VPPL_TNPL": 5,
    "PR_GT_PLDC_CH3_INHERIT": 6,
    "PR_GT_PLDC_CIVIL_INHERITANCE": 6,
    "PR_TMU_PLDC_CH6_DAN_SU": 6,
    "PR_GT_PLDC_CH4_CRIMINAL_AGE": 7,
    "PR_GT_PLDC_CRIMINAL_AGE_LIABILITY": 7,
    "PR_TMU_PLDC_CH7_HINH_SU": 7,
    "PR_TMU_PLDC_CH8_HANH_CHINH": 8,
    "PR_TMU_PLDC_CH9_THAM_NHUNG": 9,
}


def remap_dut_chapter(chunk_id: str, raw_chapter: int, raw_title: str = "") -> Tuple[int, str]:
    """Map all 77 textbook_chunks deterministically into the 10-chapter DUT syllabus."""
    cid = str(chunk_id or "").strip()
    if cid in _CHUNK_CHAPTER_OVERRIDES:
        ch = _CHUNK_CHAPTER_OVERRIDES[cid]
        return ch, _DUT_CHAPTER_TITLES[ch]
    if cid.startswith("TB_CH0"):
        try:
            ch = int(cid[6:7])
            if ch in _DUT_CHAPTER_TITLES:
                return ch, _DUT_CHAPTER_TITLES[ch]
        except ValueError:
            pass
    if cid.startswith("TH_CH01_") or cid.startswith("TH_CH02_"):
        return 1, _DUT_CHAPTER_TITLES[1]
    if cid.startswith("TH_CH03_"):
        return 2, _DUT_CHAPTER_TITLES[2]
    if cid.startswith("TH_CH05_") or cid.startswith("TH_CH06_"):
        return 5, _DUT_CHAPTER_TITLES[5]
    if raw_chapter in _DUT_CHAPTER_TITLES:
        return raw_chapter, _DUT_CHAPTER_TITLES[raw_chapter]
    return raw_chapter, raw_title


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
        response: Response,
        source: Optional[Literal["legacy", "textbook_2023"]] = None,
    ) -> Any:
        if source == "textbook_2023" or (source is None and textbook298 is not None):
            return await book_call("chapters")
        store: CorpusStore = request.app.state.corpus_store
        titles_sig = hashlib.sha256("|".join(f"{k}:{v}" for k, v in sorted(_DUT_CHAPTER_TITLES.items())).encode("utf-8")).hexdigest()[:8]
        etag = f'"{hashlib.sha256(f"curriculum:{store.corpus_sha256}:{titles_sig}".encode("utf-8")).hexdigest()[:24]}"'
        cache_val = "public, max-age=300, stale-while-revalidate=600"
        if (request.headers.get("if-none-match") or "").strip() in (etag, "*"):
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": cache_val})
        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = cache_val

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
            ch_num, ch_title = remap_dut_chapter(
                str(r["chunk_id"]),
                int(r["chapter_number"]),
                str(r["chapter_title"] or ""),
            )
            if ch_num not in chapters_map:
                chapters_map[ch_num] = {
                    "chapter_number": ch_num,
                    "chapter_title": ch_title,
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

        ordered_chapters = [chapters_map[k] for k in sorted(chapters_map.keys())]
        return {
            "total_chapters": len(ordered_chapters),
            "total_barem_sections": total_barem,
            "chapters": ordered_chapters,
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
        mapped_results = []
        for d in docs:
            ch_num, ch_title = remap_dut_chapter(d.doc_id, d.chapter_number, d.chapter)
            mapped_results.append(
                {
                    "chunk_id": d.doc_id,
                    "chapter_number": ch_num,
                    "chapter_title": ch_title,
                    "section_title": d.title,
                    "content": d.content,
                    "keywords": d.keywords,
                    "fts_score": round(d.fts_score, 4),
                }
            )
        return {
            "query": q,
            "total": len(mapped_results),
            "results": mapped_results,
        }

    return router
