"""5-Stage RAG V2 Pipeline: Exact + Escaped FTS5 + Exact NumPy BGE-M3 + bge-reranker-v2-m3 + Abstain Gate."""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainGate
from VietLawAssist_Cloud_V2.rag.dense_index import DenseEncoder, DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query
from VietLawAssist_Cloud_V2.rag.reranker import CrossEncoderReranker

# Mode-aware minimum source balance in top-k final context when available
_TEXTBOOK_HEAVY_MODES = frozenset(
    {
        ArchetypeMode.QPPL_STRUCTURE,
        ArchetypeMode.QHPL_STRUCTURE,
        ArchetypeMode.VPPL_ELEMENTS,
        ArchetypeMode.GENERAL_THEORY,
    }
)
_STATUTE_HEAVY_MODES = frozenset(
    {
        ArchetypeMode.CIVIL_INHERIT,
        ArchetypeMode.CRIMINAL_AGE,
    }
)


class EvidenceBundle(BaseModel):
    """Complete auditable output of RAGPipelineV2.retrieve()."""

    model_config = ConfigDict(extra="forbid")

    query: str
    mode: ArchetypeMode
    corpus_sha256: str
    evidence: List[RetrievedDoc] = Field(default_factory=list)
    abstain: AbstainDecision
    missing_citations: List[str] = Field(default_factory=list)
    formatted_context: str = ""
    telemetry: Dict[str, object] = Field(default_factory=dict)


class RAGPipelineV2:
    """Deterministic, fail-safe 5-stage Legal RAG V2 orchestrator."""

    def __init__(
        self,
        store: CorpusStore,
        *,
        dense_index: Optional[DenseIndex] = None,
        encoder: Optional[DenseEncoder] = None,
        reranker: Optional[CrossEncoderReranker] = None,
        abstain_gate: Optional[AbstainGate] = None,
        rrf_k: int = 60,
        rerank_pool_size: int = 16,
        top_k: int = 5,
        max_context_chars: int = 6500,
    ) -> None:
        self.store = store
        self.dense_index = dense_index
        self.encoder = encoder
        self.reranker = reranker
        self.abstain_gate = abstain_gate or AbstainGate()
        self.rrf_k = rrf_k
        self.rerank_pool_size = rerank_pool_size
        self.top_k = top_k
        self.max_context_chars = max_context_chars

    @staticmethod
    def _format_context(evidence: List[RetrievedDoc]) -> str:
        blocks: List[str] = []
        for idx, doc in enumerate(evidence, start=1):
            if doc.doc_type == "article":
                header = f"[{idx}] [{doc.law_code} | Điều {doc.article_number} | Hiệu lực: {doc.effective_date or 'N/A'}]"
                if doc.deprecation_warning:
                    header += f" [CẢNH BÁO HIỆU LỰC: {doc.deprecation_warning}]"
                blocks.append(f"{header}\n{doc.title}\n{doc.content}")
            else:
                header = f"[{idx}] [GIÁO TRÌNH | Chương {doc.chapter_number} | {doc.chapter}]"
                blocks.append(f"{header}\n{doc.title}\n{doc.content}")
        return "\n\n---\n\n".join(blocks)

    def _reserve_rerank_pool(
        self,
        candidates: List[RetrievedDoc],
        mode: ArchetypeMode,
    ) -> List[RetrievedDoc]:
        """Select up to rerank_pool_size docs while pinning exact hits and balancing sources."""
        pinned = [d for d in candidates if d.exact_match]
        pinned_ids = {d.doc_id for d in pinned}
        rest = [d for d in candidates if d.doc_id not in pinned_ids]
        rest.sort(key=lambda d: d.rrf_score, reverse=True)

        remaining_slots = max(0, self.rerank_pool_size - len(pinned))
        if remaining_slots == 0:
            return pinned

        articles = [d for d in rest if d.doc_type == "article"]
        textbooks = [d for d in rest if d.doc_type == "textbook"]

        selected: List[RetrievedDoc] = []
        selected_ids: set[str] = set()

        def _take(pool: List[RetrievedDoc], count: int) -> None:
            for item in pool:
                if len(selected) >= remaining_slots or count <= 0:
                    break
                if item.doc_id not in selected_ids:
                    selected.append(item)
                    selected_ids.add(item.doc_id)
                    count -= 1

        if mode in _TEXTBOOK_HEAVY_MODES:
            _take(textbooks, min(6, remaining_slots // 2 + 1))
            _take(articles, min(6, remaining_slots - len(selected)))
        elif mode in _STATUTE_HEAVY_MODES:
            _take(articles, min(8, remaining_slots // 2 + 2))
            _take(textbooks, min(4, remaining_slots - len(selected)))
        else:
            _take(articles, min(5, remaining_slots // 2))
            _take(textbooks, min(5, remaining_slots - len(selected)))

        _take(rest, remaining_slots - len(selected))
        return pinned + selected

    def _select_final_evidence(
        self,
        pool: List[RetrievedDoc],
        mode: ArchetypeMode,
        *,
        top_k: int,
    ) -> List[RetrievedDoc]:
        """Select final top_k documents respecting exact pinning, mode balance, and char budget."""
        pinned = [d for d in pool if d.exact_match]
        others = [d for d in pool if not d.exact_match]
        others.sort(key=lambda d: (d.rerank_score, d.rrf_score, d.dense_score), reverse=True)

        chosen: List[RetrievedDoc] = []
        chosen_ids: set[str] = set()

        for d in pinned:
            if len(chosen) >= top_k:
                break
            if d.doc_id not in chosen_ids:
                chosen.append(d)
                chosen_ids.add(d.doc_id)

        # Mode-aware balance guarantee when quality is reasonable
        if len(chosen) < top_k and mode in _TEXTBOOK_HEAVY_MODES:
            tb_in_chosen = sum(1 for d in chosen if d.doc_type == "textbook")
            if tb_in_chosen == 0:
                best_tb = next((d for d in others if d.doc_type == "textbook" and d.doc_id not in chosen_ids), None)
                if best_tb is not None and (best_tb.rerank_score >= 0.20 or self.reranker is None):
                    chosen.append(best_tb)
                    chosen_ids.add(best_tb.doc_id)

        for d in others:
            if len(chosen) >= top_k:
                break
            if d.doc_id not in chosen_ids:
                chosen.append(d)
                chosen_ids.add(d.doc_id)

        # Enforce max_context_chars budget (always keep at least 1 doc if available)
        final: List[RetrievedDoc] = []
        used_chars = 0
        for d in chosen:
            block_len = len(d.title) + len(d.content) + 80
            if final and used_chars + block_len > self.max_context_chars:
                continue
            final.append(d)
            used_chars += block_len
        return final

    def retrieve(
        self,
        query: str,
        *,
        mode: ArchetypeMode = ArchetypeMode.AUTO,
        top_k: Optional[int] = None,
    ) -> EvidenceBundle:
        k = top_k if top_k is not None else self.top_k
        t0 = time.perf_counter()

        # Stage 1: Parse + Exact Article Lookup
        t_stage1 = time.perf_counter()
        parsed: ParsedQuery = parse_legal_query(query, mode=mode)
        exact_docs: Dict[str, RetrievedDoc] = {}
        missing_citations: List[str] = []

        for cit in parsed.citations:
            if cit.law_code is None and parsed.out_of_corpus_law_mentioned is not None:
                missing_citations.append(f"{parsed.out_of_corpus_law_mentioned} Điều {cit.article_number}")
                continue
            hits = self.store.exact_article_lookup(
                cit.law_code,
                cit.article_number,
                include_inactive=parsed.include_inactive_laws,
            )
            if not hits:
                label = f"{cit.law_code} Điều {cit.article_number}" if cit.law_code else f"Điều {cit.article_number}"
                missing_citations.append(label)
            else:
                for h in hits:
                    exact_docs[h.doc_id] = h
        exact_ms = (time.perf_counter() - t_stage1) * 1000.0

        # Stage 2: Escaped FTS5 Search (articles + textbook)
        t_stage2 = time.perf_counter()
        law_filter = parsed.mentioned_laws[0] if len(parsed.mentioned_laws) == 1 else None
        fts_articles = self.store.search_fts_articles(
            parsed.normalized_nfc,
            top_k=20,
            law_filter=law_filter,
            include_inactive=parsed.include_inactive_laws,
        )
        # If law-filtered FTS returned too few, also fetch unfiltered active articles for recall
        if law_filter and len(fts_articles) < 5:
            extra = self.store.search_fts_articles(
                parsed.normalized_nfc,
                top_k=15,
                law_filter=None,
                include_inactive=parsed.include_inactive_laws,
            )
            seen_a = {d.doc_id for d in fts_articles}
            fts_articles.extend(d for d in extra if d.doc_id not in seen_a)

        fts_textbook = self.store.search_fts_textbook(parsed.normalized_nfc, top_k=20)
        fts_combined = sorted(fts_articles + fts_textbook, key=lambda d: d.fts_score, reverse=True)

        # Boost BLHS2015 D123 (Homicide) & D10 into FTS candidate pool when VPPL_ELEMENTS describes violent death
        if mode == ArchetypeMode.VPPL_ELEMENTS:
            norm_ascii = parsed.normalized_ascii
            has_death = any(kw in norm_ascii for kw in ("qua doi", "tu vong", "chet", "thiet mang"))
            has_violence = any(kw in norm_ascii for kw in ("dam", "chem", "danh", "giet", "bop co"))
            if has_death and has_violence:
                max_fts = max((d.fts_score for d in fts_combined), default=1.0)
                seen_fts_ids = {d.doc_id for d in fts_combined}
                boosted: List[RetrievedDoc] = []
                for art_num, offset in ((123, 0.5), (10, 0.25)):
                    for h in self.store.exact_article_lookup("BLHS2015", art_num):
                        if h.doc_id not in seen_fts_ids:
                            h.exact_match = False
                            h.fts_score = max_fts + offset
                            boosted.append(h)
                            seen_fts_ids.add(h.doc_id)
                if boosted:
                    fts_combined = sorted(boosted + fts_combined, key=lambda d: d.fts_score, reverse=True)

        # Ensure QPPL_STRUCTURE with verbatim quoted provision always has the Chapter 3 QPPL textbook chunk in pool
        # and does not pull modern-successor articles (e.g., BLDS2015_D132) when an explicit historical law is cited.
        if mode == ArchetypeMode.QPPL_STRUCTURE and parsed.has_quoted_provision:
            if parsed.historical_laws and not parsed.mentioned_laws:
                fts_combined = [d for d in fts_combined if d.doc_type == "textbook"]
            qppl_tb = self.store.get_doc_by_id("TB_CH03_3.1.1_3.1.2", doc_type="textbook")
            if qppl_tb is not None and all(d.doc_id != qppl_tb.doc_id for d in fts_combined):
                max_fts = max((d.fts_score for d in fts_combined), default=1.0)
                qppl_tb.exact_match = False
                qppl_tb.fts_score = max_fts + 0.5
                fts_combined = [qppl_tb, *fts_combined]

        fts_ms = (time.perf_counter() - t_stage2) * 1000.0

        # Stage 3: Exact NumPy BGE-M3 Dense Search
        t_stage3 = time.perf_counter()
        dense_results: List[Tuple[str, str, float]] = []
        dense_degraded = self.dense_index is None or self.encoder is None
        if not dense_degraded:
            q_vec = self.encoder.encode_query(parsed.normalized_nfc)
            dense_results = self.dense_index.search(
                q_vec,
                top_k=25,
                include_inactive=parsed.include_inactive_laws,
            )
        dense_ms = (time.perf_counter() - t_stage3) * 1000.0

        # Stage 4: Mode-Aware RRF Fusion (k=60) + Reranking (bge-reranker-v2-m3)
        t_stage4 = time.perf_counter()
        candidates: Dict[str, RetrievedDoc] = dict(exact_docs)

        for rank, doc in enumerate(fts_combined, start=1):
            if doc.doc_id not in candidates:
                candidates[doc.doc_id] = doc
            else:
                candidates[doc.doc_id].fts_score = max(candidates[doc.doc_id].fts_score, doc.fts_score)
            candidates[doc.doc_id].rrf_score += 1.0 / (self.rrf_k + rank)

        for rank, (doc_id, doc_type, dense_score) in enumerate(dense_results, start=1):
            if (
                mode == ArchetypeMode.QPPL_STRUCTURE
                and parsed.has_quoted_provision
                and parsed.historical_laws
                and not parsed.mentioned_laws
                and doc_type == "article"
            ):
                continue
            if doc_id not in candidates:
                fetched = self.store.get_doc_by_id(doc_id, doc_type=doc_type)
                if fetched is None:
                    continue
                candidates[doc_id] = fetched
            candidates[doc_id].dense_score = dense_score
            candidates[doc_id].rrf_score += 1.0 / (self.rrf_k + rank)

        pool = self._reserve_rerank_pool(list(candidates.values()), mode)
        reranker_available = self.reranker is not None and len(pool) > 0
        if reranker_available:
            passages = [d.passage_text() for d in pool]
            scores = self.reranker.score_pairs(parsed.normalized_nfc, passages)
            for doc, sc in zip(pool, scores):
                doc.rerank_score = float(sc)

        final_evidence = self._select_final_evidence(pool, mode, top_k=k)
        rerank_ms = (time.perf_counter() - t_stage4) * 1000.0

        # Stage 5: Abstain Gate & Context Formatting
        abstain = self.abstain_gate.evaluate(
            parsed,
            final_evidence,
            missing_citations,
            reranker_available=(self.reranker is not None),
        )
        formatted_context = "" if abstain.should_abstain else self._format_context(final_evidence)
        total_ms = (time.perf_counter() - t0) * 1000.0

        telemetry: Dict[str, object] = {
            "exact_hits": len(exact_docs),
            "fts_candidates": len(fts_combined),
            "dense_candidates": len(dense_results),
            "rerank_pool": len(pool),
            "final_count": len(final_evidence),
            "dense_degraded": dense_degraded,
            "reranker_degraded": self.reranker is None,
            "latency_ms": {
                "exact": round(exact_ms, 2),
                "fts": round(fts_ms, 2),
                "dense": round(dense_ms, 2),
                "rerank": round(rerank_ms, 2),
                "total": round(total_ms, 2),
            },
        }

        return EvidenceBundle(
            query=query,
            mode=mode,
            corpus_sha256=self.store.corpus_sha256,
            evidence=final_evidence,
            abstain=abstain,
            missing_citations=missing_citations,
            formatted_context=formatted_context,
            telemetry=telemetry,
        )
