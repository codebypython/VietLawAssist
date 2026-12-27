"""Search & Legal Corpus lookup routes for VietLawAssist Cloud V2."""
from __future__ import annotations

from datetime import date
import hashlib
import re
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response

from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.schemas import SearchRequest
from VietLawAssist_Cloud_V2.backend.source_provenance import legal_fields
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import parse_clause_number
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.effective_text import UnclearEventDate, vietnam_today
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2


def build_corpus_router(
    cfg: CloudV2Settings,
    run_blocking: Callable[..., Any],
    doc_to_provenance_hit: Callable[..., Dict[str, Any]],
) -> APIRouter:
    router = APIRouter()

    def _apply_corpus_cache(request: Request, response: Response, etag_seed: str) -> Optional[Response]:
        etag = f'"{hashlib.sha256(etag_seed.encode("utf-8")).hexdigest()[:24]}"'
        cache_val = "public, max-age=300, stale-while-revalidate=600"
        inm = (request.headers.get("if-none-match") or "").strip()
        if inm == etag or inm == "*":
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": cache_val})
        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = cache_val
        return None

    def _is_gpu_14b_ready(request: Request) -> bool:
        ops_store = getattr(request.app.state, "ops_store", None)
        if ops_store is None:
            return False
        try:
            gpu = ops_store.get_gpu_status() or {}
        except Exception:
            return False
        workers = gpu.get("workers") if isinstance(gpu, dict) else None
        if isinstance(workers, dict):
            w14 = workers.get("14b") or workers.get("vietlaw-14b") or {}
            if isinstance(w14, dict):
                return str(w14.get("state") or w14.get("status") or "").lower() == "ready"
        return False

    def _format_search_response(
        bundle: EvidenceBundle,
        *,
        day: Optional[date] = None,
        search_mode: str = "fts_fast",
    ) -> Dict[str, Any]:
        results = [doc_to_provenance_hit(d, i, day) for i, d in enumerate(bundle.evidence, start=1)]
        if day is not None:
            for row in results:
                if row["doc_type"] == "article":
                    row["as_of"] = day.isoformat()
        return {
            "query": bundle.query,
            "mode": bundle.mode.value,
            "search_mode": search_mode,
            "corpus_sha256": bundle.corpus_sha256,
            "abstain": bundle.abstain.model_dump(mode="json"),
            "missing_citations": bundle.missing_citations,
            "latency_ms": bundle.telemetry.get("latency_ms", {}).get("total", 0.0),
            "sparse_engine": "SQLite FTS5 (unicode61 remove_diacritics 0)",
            "dense_engine": "BAAI/bge-m3" if (search_mode == "neural_hybrid" and not bundle.telemetry.get("dense_degraded")) else "FTS5-Only (Neural Off)",
            "results": results,
        }

    def _dated_catalog(request: Request) -> Any:
        return getattr(getattr(request.app.state, "unified_rag", None), "legal", None)

    def _fill_dated_search(bundle: EvidenceBundle, dated: Any, query: str, day: date, top_k: int) -> EvidenceBundle:
        if len(bundle.evidence) >= top_k or bundle.missing_citations:
            return bundle
        if bundle.abstain.reason == AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW:
            return bundle
        documents = {doc.doc_id: doc for doc in bundle.evidence}
        for hit in dated.search(query, day, limit=top_k):
            key = hit["master_id"]
            if key not in documents and (doc := dated.get_article(key, day)) is not None:
                documents[key] = doc
            if len(documents) >= top_k:
                break
        return bundle.model_copy(update={"evidence": list(documents.values())})

    async def _search(
        request: Request,
        query: str,
        top_k: int,
        as_of: Optional[date],
        dense_mode: str = "auto",
    ) -> Dict[str, Any]:
        request.app.state.metrics.record_search()
        mode_norm = str(dense_mode or "auto").strip().lower()
        if mode_norm == "fast":
            use_neural = False
        elif mode_norm == "neural":
            use_neural = True
        else:
            use_neural = _is_gpu_14b_ready(request)
        search_mode = "neural_hybrid" if use_neural else "fts_fast"

        dated = _dated_catalog(request)
        if dated is not None:
            from .. import v3_chat

            unified = request.app.state.unified_rag
            try:
                day = unified.resolve_as_of(query, as_of)
            except UnclearEventDate as exc:
                return _format_search_response(
                    EvidenceBundle(
                        query=query,
                        mode=ArchetypeMode.AUTO,
                        corpus_sha256=unified.store.corpus_sha256,
                        abstain=AbstainDecision(
                            should_abstain=True,
                            reason=AbstainReason.ABSTAIN_EVENT_DATE,
                            message_vi=str(exc),
                        ),
                    ),
                    search_mode=search_mode,
                )
            bundle = await run_blocking(
                unified.retrieve,
                query,
                as_of=day,
                top_k=min(top_k, unified.candidate_limit),
            )
            bundle = await run_blocking(_fill_dated_search, bundle, dated, query, day, top_k)
            return {
                **_format_search_response(bundle, day=day, search_mode=search_mode),
                "as_of": day.isoformat(),
                **v3_chat.legal_freshness(dated, day),
            }
        rag_target = (
            request.app.state.rag_pipeline
            if use_neural
            else RAGPipelineV2(request.app.state.corpus_store)
        )
        bundle = await run_blocking(rag_target.retrieve, query, top_k=top_k)
        return _format_search_response(bundle, search_mode=search_mode)

    @router.post("/api/v1/search", tags=["Search"])
    async def search_post(req: SearchRequest, request: Request) -> Dict[str, Any]:
        return await _search(request, req.query, req.top_k, req.as_of, req.dense_mode or "auto")

    @router.get("/api/v1/search", tags=["Search"])
    async def search_get(
        request: Request,
        q: str = Query(..., min_length=1),
        top_k: int = Query(5, ge=1, le=50),
        dense_mode: str = Query("auto"),
        as_of: Optional[date] = Query(None),
    ) -> Dict[str, Any]:
        return await _search(request, q, top_k, as_of, dense_mode)

    @router.get("/api/v1/corpus/codes", tags=["Corpus"])
    async def corpus_codes(request: Request, response: Response) -> Any:
        store: CorpusStore = request.app.state.corpus_store
        not_modified = _apply_corpus_cache(request, response, f"codes:{store.corpus_sha256}")
        if not_modified is not None:
            return not_modified
        rows = store._conn.execute(
            """
            SELECT law_code,
                   MAX(law_name) AS law_name,
                   COUNT(*) AS article_count,
                   MIN(article_number) AS min_article,
                   MAX(article_number) AS max_article
            FROM articles
            GROUP BY law_code
            ORDER BY article_count DESC, law_code ASC
            """
        ).fetchall()
        codes = [dict(r) for r in rows]
        return {
            "total_codes": len(codes),
            "total_articles": sum(int(r["article_count"]) for r in codes),
            "corpus_sha256": store.corpus_sha256,
            "codes": codes,
        }

    @router.get("/api/v1/corpus/articles", tags=["Corpus"])
    async def corpus_articles(
        request: Request,
        law_code: Optional[str] = Query(None),
        q: Optional[str] = Query(None),
        limit: int = Query(40, ge=1, le=250),
        offset: int = Query(0, ge=0),
        as_of: Optional[date] = Query(None),
    ) -> Dict[str, Any]:
        dated = _dated_catalog(request)
        if dated is not None:
            from .. import v3_chat

            day = as_of or vietnam_today()
            total, rows = await run_blocking(
                dated.list_articles, day, law_code=law_code, q=q, limit=limit, offset=offset
            )
            items = [
                {
                    **row,
                    "article_id": row["id"],
                    "as_of": day.isoformat(),
                    **legal_fields(CorpusStore._row_to_article(row), day),
                }
                for row in rows
            ]
            return {
                "total": total,
                "limit": limit,
                "offset": offset,
                "as_of": day.isoformat(),
                "items": items,
                **v3_chat.legal_freshness(dated, day),
            }
        store: CorpusStore = request.app.state.corpus_store
        conditions: List[str] = []
        params: List[Any] = []
        if law_code and law_code.strip():
            conditions.append("law_code = ?")
            params.append(law_code.strip().upper())
        if q and q.strip():
            qc = q.strip()
            if qc.isdigit():
                conditions.append("(article_number = ? OR title LIKE ? OR content LIKE ?)")
                params.extend([int(qc), f"%{qc}%", f"%{qc}%"])
            else:
                pat = f"%{qc}%"
                conditions.append("(title LIKE ? OR content LIKE ? OR id LIKE ? OR law_name LIKE ?)")
                params.extend([pat, pat, pat, pat])
        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        total = int(store._conn.execute(f"SELECT COUNT(*) FROM articles {where_sql}", params).fetchone()[0])
        rows = store._conn.execute(
            f"""
            SELECT id, id AS article_id, law_code, law_name, article_number,
                   title, content, chapter, is_active, effective_date, source_doc,
                   verification_status, verification_source
            FROM articles
            {where_sql}
            ORDER BY law_code ASC, article_number ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [dict(r) for r in rows],
        }

    def _adjacent_articles(store: Optional[CorpusStore], law_code: str, article_number: int) -> Dict[str, Any]:
        if store is None:
            return {
                "prev_article_id": None,
                "prev_article_number": None,
                "next_article_id": None,
                "next_article_number": None,
            }
        prev_row = store._conn.execute(
            """
            SELECT id, article_number FROM articles
            WHERE law_code = ? AND article_number < ?
            ORDER BY article_number DESC, id DESC LIMIT 1
            """,
            (law_code, article_number),
        ).fetchone()
        next_row = store._conn.execute(
            """
            SELECT id, article_number FROM articles
            WHERE law_code = ? AND article_number > ?
            ORDER BY article_number ASC, id ASC LIMIT 1
            """,
            (law_code, article_number),
        ).fetchone()
        return {
            "prev_article_id": prev_row["id"] if prev_row is not None else None,
            "prev_article_number": int(prev_row["article_number"]) if prev_row is not None else None,
            "next_article_id": next_row["id"] if next_row is not None else None,
            "next_article_number": int(next_row["article_number"]) if next_row is not None else None,
        }

    @router.get("/api/v1/corpus/articles/{article_id}", tags=["Corpus"])
    async def corpus_article_by_id(
        article_id: str,
        request: Request,
        response: Response,
        as_of: Optional[date] = Query(None),
    ) -> Any:
        store: Optional[CorpusStore] = getattr(request.app.state, "corpus_store", None)
        dated = _dated_catalog(request)
        if dated is not None:
            from .. import v3_chat

            day = as_of or vietnam_today()
            doc = await run_blocking(dated.get_article, article_id, day)
            if doc is None:
                raise HTTPException(status_code=404, detail=f"Article not found: {article_id}")
            sha_seed = store.corpus_sha256 if store is not None else "dated"
            not_modified = _apply_corpus_cache(request, response, f"article:{sha_seed}:{article_id}:{day.isoformat()}")
            if not_modified is not None:
                return not_modified
            return {
                "id": doc.doc_id,
                "article_id": doc.doc_id,
                "law_code": doc.law_code,
                "law_name": doc.law_name,
                "article_number": doc.article_number,
                "title": doc.title,
                "chapter": doc.chapter,
                "content": doc.content,
                "as_of": day.isoformat(),
                **_adjacent_articles(store, doc.law_code, doc.article_number),
                **legal_fields(doc, day),
                **v3_chat.legal_freshness(dated, day),
            }
        assert store is not None
        row = store._conn.execute(
            """
            SELECT id, id AS article_id, law_code, law_name, article_number,
                   title, content, chapter, is_active, effective_date, source_doc,
                   verification_status, verification_source
            FROM articles WHERE id = ?
            """,
            (article_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Article not found: {article_id}")
        not_modified = _apply_corpus_cache(request, response, f"article:{store.corpus_sha256}:{article_id}")
        if not_modified is not None:
            return not_modified
        article = dict(row)
        article.update(_adjacent_articles(store, str(row["law_code"]), int(row["article_number"])))
        if cfg.strict_study_scope:
            day_now = vietnam_today()
            article.update(legal_fields(store._row_to_article(row), day_now), as_of=day_now.isoformat())
        return article

    @router.get("/api/v1/corpus/lookup", tags=["Corpus"])
    async def corpus_lookup(
        request: Request,
        article_number: int = Query(..., ge=1, le=2500),
        law_code: Optional[str] = Query(None),
        clause_number: Optional[str] = Query(None, pattern=r"^[0-9]{1,4}[A-Za-zĐđ]?$"),
        context: Optional[str] = Query(None),
        as_of: Optional[date] = Query(None),
        point: Optional[str] = Query(None, pattern=r"^[A-Za-zĐđ]$"),
    ) -> Dict[str, Any]:
        store: CorpusStore = request.app.state.corpus_store
        lc = law_code.strip().upper() if law_code and law_code.strip() else None
        clause = parse_clause_number(clause_number) if clause_number is not None else None
        if clause is not None and int(re.match(r"\d+", str(clause))[0]) < 1:
            raise HTTPException(status_code=422, detail="Số khoản phải lớn hơn 0.")
        if point is not None and clause is None:
            raise HTTPException(status_code=422, detail="Cần nêu khoản đi cùng điểm.")
        unified = getattr(request.app.state, "unified_rag", None)
        dated = getattr(unified, "legal", None)
        use_dated = dated is not None or as_of is not None or isinstance(clause, str) or point is not None
        day = as_of or vietnam_today()
        if use_dated:
            if dated is None or ((isinstance(clause, str) or point is not None) and lc is None):
                hits = []
            else:
                from .. import v3_chat

                hits = v3_chat.DatedStore(store, dated, day).exact_article_lookup(lc, article_number, clause)
                if clause is not None:
                    hits = [
                        doc.model_copy(update={"content": unit["unit_content"]})
                        for doc in hits
                        if (
                            unit := dated.lookup(
                                doc.doc_id,
                                day,
                                clause=str(clause),
                                point=point.casefold() if point else None,
                            )
                        )
                    ]
        else:
            hits = store.exact_article_lookup(
                lc, article_number, clause_number=clause, include_inactive=lc is not None
            )
        if not hits:
            label = f"Điều {article_number}" + (f" ({lc})" if lc else "")
            if clause_number is not None:
                label = f"Khoản {clause_number} {label}"
            raise HTTPException(status_code=404, detail=f"{label} không có trong kho dữ liệu.")

        def as_article(doc: RetrievedDoc) -> Dict[str, Any]:
            from .. import v3_chat

            return {
                "article_id": doc.doc_id,
                "law_code": doc.law_code,
                "law_name": doc.law_name,
                "article_number": doc.article_number,
                "title": doc.title,
                "content": doc.content,
                "chapter": doc.chapter,
                "effective_date": doc.effective_date,
                "source_doc": doc.source_doc,
                "verification_status": doc.verification_status,
                "verification_source": doc.verification_source,
                "is_active": doc.is_active,
                "deprecation_warning": doc.deprecation_warning,
                **(
                    legal_fields(doc, day)
                    | v3_chat.legal_freshness(dated, day)
                    | {
                        "as_of": day.isoformat(),
                        "clause_number": clause,
                        "edition_id": dated.lookup(doc.doc_id, day)["edition_id"],
                    }
                    if use_dated
                    else {}
                ),
                **({"point": point.casefold()} if point else {}),
            }

        if len(hits) > 1:
            return {"article": None, "alternatives": [as_article(doc) for doc in hits]}
        return as_article(hits[0])

    return router
