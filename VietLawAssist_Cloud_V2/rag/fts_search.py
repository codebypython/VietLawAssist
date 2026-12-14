"""Read-only SQLite CorpusStore with Exact Article Lookup and Escaped FTS5 search."""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
import sqlite3
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict

from VietLawAssist_Cloud_V2.data.text_norm import escape_fts5_query, normalize_for_search


class RetrievedDoc(BaseModel):
    """Unified retrieved document (statutory article or textbook chunk)."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    doc_type: str  # "article" | "textbook"
    title: str
    content: str
    law_code: Optional[str] = None
    law_name: Optional[str] = None
    article_number: Optional[int] = None
    chapter: Optional[str] = None
    chapter_number: Optional[int] = None
    is_active: bool = True
    effective_date: Optional[str] = None
    source_doc: Optional[str] = None
    verification_status: str = "curated_unverified"
    verification_source: Optional[str] = None
    keywords: Optional[str] = None
    exact_match: bool = False
    comparison_content: Optional[str] = None
    fts_score: float = 0.0
    dense_score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    deprecation_warning: Optional[str] = None
    applicability_note: Optional[str] = None

    def passage_text(self) -> str:
        """Canonical passage text fed to BGE-M3 and bge-reranker-v2-m3."""
        if self.doc_type == "article":
            prefix = self.law_name or self.law_code or ""
            return f"{prefix} | {self.title}\n{self.content}".strip()
        parts = [f"{self.chapter or ''} | {self.title}".strip(" |"), self.content]
        if self.keywords:
            parts.append(f"Từ khóa: {self.keywords}")
        return "\n".join(p for p in parts if p)


class ArticleClause(BaseModel):
    """Canonical statutory clause or point unit stored in article_clauses."""

    model_config = ConfigDict(extra="forbid")

    clause_id: str
    article_id: str
    law_code: str
    article_number: int
    clause_number: int
    content: str
    content_norm: str


class CorpusStore:
    """Read-only (?mode=ro) wrapper around vietlaw_v2.db."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        if not self.db_path.exists():
            raise FileNotFoundError(f"Corpus database not found: {self.db_path}")
        self._conn = sqlite3.connect(
            f"file:{self.db_path.as_posix()}?mode=ro",
            uri=True,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row

    def __enter__(self) -> "CorpusStore":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def get_metadata(self) -> Dict[str, str]:
        rows = self._conn.execute("SELECT key, value FROM corpus_metadata").fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}

    @property
    def corpus_sha256(self) -> str:
        meta = self.get_metadata()
        if "corpus_sha256" not in meta:
            raise KeyError("corpus_metadata missing 'corpus_sha256'")
        return meta["corpus_sha256"]

    @staticmethod
    def _row_to_article(row: sqlite3.Row, *, exact_match: bool = False, fts_score: float = 0.0) -> RetrievedDoc:
        is_active = bool(int(row["is_active"]))
        warning = (
            f"Văn bản {row['law_code']} đã hết hiệu lực; chỉ tham khảo đối chiếu lịch sử."
            if not is_active
            else None
        )
        keys = set(row.keys())
        return RetrievedDoc(
            doc_id=str(row["id"]),
            doc_type="article",
            title=str(row["title"]),
            content=str(row["content"]),
            law_code=str(row["law_code"]),
            law_name=str(row["law_name"]),
            article_number=int(row["article_number"]),
            chapter=str(row["chapter"] or ""),
            is_active=is_active,
            effective_date=str(row["effective_date"] or ""),
            source_doc=str(row["source_doc"] or ""),
            verification_status=str(row["verification_status"] or "curated_unverified") if "verification_status" in keys else "curated_unverified",
            verification_source=str(row["verification_source"] or "") if "verification_source" in keys else "",
            exact_match=exact_match,
            fts_score=fts_score,
            deprecation_warning=warning,
            applicability_note=(row["applicability_note"] or None) if "applicability_note" in keys else None,
        )

    @staticmethod
    def _row_to_textbook(row: sqlite3.Row, *, fts_score: float = 0.0) -> RetrievedDoc:
        return RetrievedDoc(
            doc_id=str(row["chunk_id"]),
            doc_type="textbook",
            title=str(row["section_title"]),
            content=str(row["content"]),
            chapter=str(row["chapter_title"]),
            chapter_number=int(row["chapter_number"]),
            is_active=True,
            source_doc="Giáo trình Pháp luật Đại cương",
            keywords=str(row["keywords"] or ""),
            exact_match=False,
            fts_score=fts_score,
        )

    def get_doc_by_id(self, doc_id: str, doc_type: Optional[str] = None) -> Optional[RetrievedDoc]:
        if doc_type in (None, "article"):
            row = self._conn.execute("SELECT * FROM articles WHERE id = ?", (doc_id,)).fetchone()
            if row is not None:
                return self._row_to_article(row)
        if doc_type in (None, "textbook"):
            row = self._conn.execute("SELECT * FROM textbook_chunks WHERE chunk_id = ?", (doc_id,)).fetchone()
            if row is not None:
                return self._row_to_textbook(row)
        return None

    def get_all_corpus_docs_ordered(self) -> List[RetrievedDoc]:
        """Return all articles and textbook chunks in deterministic order for dense indexing."""
        art_rows = self._conn.execute("SELECT * FROM articles ORDER BY id").fetchall()
        tb_rows = self._conn.execute("SELECT * FROM textbook_chunks ORDER BY chunk_id").fetchall()
        docs = [self._row_to_article(r) for r in art_rows]
        docs.extend(self._row_to_textbook(r) for r in tb_rows)
        return docs

    @staticmethod
    def _row_to_clause(row: sqlite3.Row) -> ArticleClause:
        return ArticleClause(
            clause_id=str(row["clause_id"]),
            article_id=str(row["article_id"]),
            law_code=str(row["law_code"]),
            article_number=int(row["article_number"]),
            clause_number=int(row["clause_number"]),
            content=str(row["content"]),
            content_norm=str(row["content_norm"]),
        )

    def get_clauses_for_article(
        self,
        article_id: str,
        article_number: Optional[int] = None,
    ) -> List[ArticleClause]:
        """Return ordered clauses for an article_id (or (law_code, article_number))."""
        target_id = f"{article_id}_D{article_number}" if article_number is not None else article_id
        rows = self._conn.execute(
            """
            SELECT clause_id, article_id, law_code, article_number, clause_number, content, content_norm
            FROM article_clauses
            WHERE article_id = ?
            ORDER BY clause_number ASC, clause_id ASC
            """,
            (target_id,),
        ).fetchall()
        return [self._row_to_clause(r) for r in rows]

    def get_clause_by_id(self, clause_id: str) -> Optional[ArticleClause]:
        """Fetch a single clause/point unit by exact clause_id."""
        row = self._conn.execute(
            """
            SELECT clause_id, article_id, law_code, article_number, clause_number, content, content_norm
            FROM article_clauses
            WHERE clause_id = ?
            """,
            (clause_id,),
        ).fetchone()
        return self._row_to_clause(row) if row is not None else None

    def get_all_clauses(self) -> List[ArticleClause]:
        """Return all clauses in deterministic order."""
        rows = self._conn.execute(
            """
            SELECT clause_id, article_id, law_code, article_number, clause_number, content, content_norm
            FROM article_clauses
            ORDER BY law_code ASC, article_number ASC, clause_number ASC, clause_id ASC
            """
        ).fetchall()
        return [self._row_to_clause(r) for r in rows]

    @cached_property
    def _civil_titles(self) -> dict[str, int | None]:
        # Per-connection index for the read-only corpus. Ambiguous headings stay unresolved.
        titles: dict[str, int | None] = {}
        for number, title, opening in self._conn.execute(
            "SELECT article_number, title, substr(content, 1, 256) "
            "FROM articles WHERE law_code='BLDS2015' AND is_active=1"
        ):
            heading = f"Điều {number}. "
            if title.startswith(heading):
                term = normalize_for_search(title.removeprefix(heading).removeprefix("Khái niệm "))
                # Different chapters can have the same heading (e.g. 149 and 671).
                lead = normalize_for_search(opening.removeprefix("1. "))
                if lead.startswith((term + " la ", term + " bao gom ")):
                    titles[term] = None if term in titles else number
        return titles

    def civil_definition_number(self, normalized_term: str) -> int | None:
        return self._civil_titles.get(normalized_term)

    def exact_article_lookup(
        self,
        law_code: Optional[str],
        article_number: int,
        *,
        clause_number: int | str | None = None,
        include_inactive: bool = False,
    ) -> List[RetrievedDoc]:
        """Return articles matching the requested law, article and optional numbered clause."""
        active_clause = "" if include_inactive else " AND is_active = 1"
        law_clause = " AND law_code = ?" if law_code else ""
        params: List[object] = [article_number]
        if law_code:
            params.append(law_code)
        clause_filter = ""
        if clause_number is not None:
            # The legacy SQLite schema stores numbered clauses only.
            if not isinstance(clause_number, int) or clause_number < 1:
                return []
            clause_filter = """
                AND EXISTS (
                    SELECT 1 FROM article_clauses c
                    WHERE c.article_id = articles.id AND c.clause_number = ?
                )
            """
            params.append(clause_number)
        rows = self._conn.execute(
            f"SELECT * FROM articles WHERE article_number = ?{law_clause}{active_clause}{clause_filter} ORDER BY law_code",
            params,
        ).fetchall()
        return [self._row_to_article(r, exact_match=True) for r in rows]

    def search_fts_articles(
        self,
        query: str,
        *,
        top_k: int = 20,
        law_filter: Optional[str] = None,
        include_inactive: bool = False,
    ) -> List[RetrievedDoc]:
        """Tiered escaped FTS5 search on articles_fts (AND -> OR + unaccented)."""
        tiers: List[str] = []
        and_q = escape_fts5_query(query, mode="and")
        or_q = escape_fts5_query(query, mode="or")
        ascii_or_q = escape_fts5_query(normalize_for_search(query), mode="or")
        for cand in (and_q, or_q, ascii_or_q):
            if cand and cand not in tiers:
                tiers.append(cand)
        if not tiers:
            return []

        by_id: Dict[str, RetrievedDoc] = {}
        active_clause = "" if include_inactive else " AND a.is_active = 1"
        law_clause = " AND a.law_code = ?" if law_filter else ""

        for tier_idx, fts_expr in enumerate(tiers):
            tier_bonus = 2.0 if tier_idx == 0 else (0.5 if tier_idx == 1 else 0.0)
            params: List[object] = [fts_expr]
            if law_filter:
                params.append(law_filter)
            params.append(top_k)

            sql = f"""
                SELECT a.*, (-bm25(articles_fts, 4.0, 2.0, 0.8)) AS rel_score
                FROM articles_fts
                JOIN articles a ON a.rowid = articles_fts.rowid
                WHERE articles_fts MATCH ?{active_clause}{law_clause}
                ORDER BY rel_score DESC
                LIMIT ?
            """
            rows = self._conn.execute(sql, params).fetchall()
            for r in rows:
                doc_id = str(r["id"])
                score = max(0.0, float(r["rel_score"])) + tier_bonus
                if doc_id not in by_id or score > by_id[doc_id].fts_score:
                    by_id[doc_id] = self._row_to_article(r, fts_score=score)
            if len(by_id) >= top_k:
                break

        ranked = sorted(by_id.values(), key=lambda d: d.fts_score, reverse=True)
        return ranked[:top_k]

    def search_fts_textbook(self, query: str, *, top_k: int = 20) -> List[RetrievedDoc]:
        """Tiered escaped FTS5 search on textbook_fts (AND -> OR + unaccented)."""
        tiers: List[str] = []
        and_q = escape_fts5_query(query, mode="and")
        or_q = escape_fts5_query(query, mode="or")
        ascii_or_q = escape_fts5_query(normalize_for_search(query), mode="or")
        for cand in (and_q, or_q, ascii_or_q):
            if cand and cand not in tiers:
                tiers.append(cand)
        if not tiers:
            return []

        by_id: Dict[str, RetrievedDoc] = {}
        for tier_idx, fts_expr in enumerate(tiers):
            tier_bonus = 2.0 if tier_idx == 0 else (0.5 if tier_idx == 1 else 0.0)
            sql = """
                SELECT t.*, (-bm25(textbook_fts, 3.5, 4.0, 2.0, 0.8, 3.0)) AS rel_score
                FROM textbook_fts
                JOIN textbook_chunks t ON t.rowid = textbook_fts.rowid
                WHERE textbook_fts MATCH ?
                ORDER BY rel_score DESC
                LIMIT ?
            """
            rows = self._conn.execute(sql, (fts_expr, top_k)).fetchall()
            for r in rows:
                doc_id = str(r["chunk_id"])
                score = max(0.0, float(r["rel_score"])) + tier_bonus
                if doc_id not in by_id or score > by_id[doc_id].fts_score:
                    by_id[doc_id] = self._row_to_textbook(r, fts_score=score)
            if len(by_id) >= top_k:
                break

        ranked = sorted(by_id.values(), key=lambda d: d.fts_score, reverse=True)
        return ranked[:top_k]
