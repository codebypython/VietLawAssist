"""Deterministic Abstain Gate preventing hallucinated statutes and out-of-domain answers."""

from __future__ import annotations

from enum import Enum
from typing import List, Sequence

from pydantic import BaseModel, ConfigDict, Field

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import extract_word_tokens, normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery


class AbstainReason(str, Enum):
    PASS_EXACT = "PASS_EXACT"
    PASS_QUOTED_TEXT = "PASS_QUOTED_TEXT"
    PASS_USER_PROVIDED_DOCUMENT = "PASS_USER_PROVIDED_DOCUMENT"
    PASS_EVIDENCE = "PASS_EVIDENCE"
    PASS_LOCAL_SCOPE = "PASS_LOCAL_SCOPE"
    ABSTAIN_EVENT_DATE = "ABSTAIN_EVENT_DATE"
    ABSTAIN_OFF_TOPIC = "ABSTAIN_OFF_TOPIC"
    ABSTAIN_MISSING_ARTICLE = "ABSTAIN_MISSING_ARTICLE"
    ABSTAIN_OUT_OF_CORPUS_LAW = "ABSTAIN_OUT_OF_CORPUS_LAW"
    ABSTAIN_LOW_CONFIDENCE = "ABSTAIN_LOW_CONFIDENCE"
    ABSTAIN_EMPTY_RESULTS = "ABSTAIN_EMPTY_RESULTS"


_NARRATIVE_MODES = frozenset(
    {
        ArchetypeMode.VPPL_ELEMENTS,
        ArchetypeMode.QHPL_STRUCTURE,
        ArchetypeMode.CIVIL_INHERIT,
    }
)

# Instructional wording can occur in both a request and an unrelated statute.
_GENERIC_REQUEST_BIGRAMS = frozenset(
    {
        ("chi", "tiet"),
        ("giai", "thich"),
        ("huong", "dan"),
        ("phan", "biet"),
        ("phan", "tich"),
        ("so", "sanh"),
    }
)


def format_abstain_response(
    decision: "AbstainDecision",
    missing_citations: Sequence[str] = (),
) -> str:
    """Build deterministic, zero-hallucination refusal message for Abstain short-circuit."""
    missing = (
        f"\n- Căn cứ chưa xác thực được cho câu hỏi: {', '.join(missing_citations)}."
        if missing_citations
        else ""
    )
    return (
        "**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**\n\n"
        f"- **Lý do ({decision.reason.value}):** {decision.message_vi}{missing}\n"
        "- **Phạm vi căn cứ:** Hệ thống cần có đủ điều, khoản hoặc nội dung giáo trình liên quan trong kho dữ liệu."
    )


class AbstainDecision(BaseModel):
    """Auditable decision from the RAG V2 Abstain Gate."""

    model_config = ConfigDict(extra="forbid")

    should_abstain: bool
    reason: AbstainReason
    top_rerank_score: float = 0.0
    top_dense_score: float = 0.0
    has_exact_hit: bool = False
    missing_citations: List[str] = Field(default_factory=list)
    message_vi: str


class AbstainGate:
    """Calibrated Abstain Gate with strict citation and out-of-corpus guards."""

    def __init__(
        self,
        *,
        rerank_threshold: float = 0.30,
        narrative_rerank_threshold: float = 0.12,
        free_chat_rerank_threshold: float = 0.22,
        degraded_dense_threshold: float = 0.48,
        multi_signal_dense_threshold: float = 0.46,
    ) -> None:
        self.rerank_threshold = rerank_threshold
        self.narrative_rerank_threshold = narrative_rerank_threshold
        self.free_chat_rerank_threshold = free_chat_rerank_threshold
        self.degraded_dense_threshold = degraded_dense_threshold
        self.multi_signal_dense_threshold = multi_signal_dense_threshold

    @staticmethod
    def _lexical_overlap_count(query: str, doc: RetrievedDoc) -> int:
        q_tokens = set(extract_word_tokens(normalize_for_search(query), drop_stopwords=True))
        if not q_tokens:
            return 0
        doc_tokens = set(extract_word_tokens(normalize_for_search(doc.passage_text()), drop_stopwords=True))
        return len(q_tokens & doc_tokens)

    @staticmethod
    def _content_bigrams(text: str) -> set[tuple[str, str]]:
        normalized = normalize_for_search(text)
        tokens = extract_word_tokens(normalized)
        content_words = set(extract_word_tokens(normalized, drop_stopwords=True))
        return {
            (left, right)
            for left, right in zip(tokens, tokens[1:])
            if left in content_words and right in content_words
        }

    def evaluate(
        self,
        parsed: ParsedQuery,
        evidence: Sequence[RetrievedDoc],
        missing_citations: Sequence[str],
        *,
        reranker_available: bool = True,
    ) -> AbstainDecision:
        exact_hits = [d for d in evidence if d.exact_match]
        top_rerank = max((d.rerank_score for d in evidence), default=0.0)
        top_dense = max((d.dense_score for d in evidence), default=0.0)

        has_qppl_textbook = any(
            d.doc_type == "textbook"
            and (
                "qppl" in d.doc_id.lower()
                or d.chapter_number == 3
                or "quy pham phap luat" in normalize_for_search(f"{d.title} {d.content}")
            )
            for d in evidence
        )

        # 0. Controlled exception for QPPL_STRUCTURE with verbatim quoted provision + QPPL textbook evidence
        only_unspecified_law_citations = bool(parsed.citations) and all(
            c.law_code is None for c in parsed.citations
        )
        if (
            parsed.mode == ArchetypeMode.QPPL_STRUCTURE
            and parsed.has_quoted_provision
            and not exact_hits
            and has_qppl_textbook
            and not parsed.out_of_corpus_law_mentioned
            and (
                not parsed.citations
                or only_unspecified_law_citations
                or (bool(parsed.historical_laws) and not parsed.mentioned_laws)
            )
        ):
            return AbstainDecision(
                should_abstain=False,
                reason=AbstainReason.PASS_QUOTED_TEXT,
                top_rerank_score=top_rerank,
                top_dense_score=top_dense,
                has_exact_hit=False,
                missing_citations=list(missing_citations),
                message_vi=(
                    "Đề bài đã trích dẫn nguyên văn quy phạm pháp luật kèm tài liệu giáo trình QPPL "
                    "nên đủ căn cứ phân tích cơ cấu 3 bộ phận."
                ),
            )

        # 0b. Controlled exception for user-pasted full legal/administrative documents
        if parsed.has_pasted_legal_document:
            return AbstainDecision(
                should_abstain=False,
                reason=AbstainReason.PASS_USER_PROVIDED_DOCUMENT,
                top_rerank_score=top_rerank,
                top_dense_score=top_dense,
                has_exact_hit=bool(exact_hits),
                missing_citations=list(missing_citations),
                message_vi=(
                    "Phân tích trực tiếp trên toàn văn văn bản pháp lý do người dùng cung cấp trong câu hỏi."
                ),
            )

        # 1. One or more explicitly requested laws are outside the corpus.
        if parsed.out_of_corpus_law_mentioned:
            return AbstainDecision(
                should_abstain=True,
                reason=AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW,
                top_rerank_score=top_rerank,
                top_dense_score=top_dense,
                has_exact_hit=bool(exact_hits),
                missing_citations=list(missing_citations),
                message_vi=(
                    f"Cơ sở dữ liệu pháp luật hiện tại chưa bao gồm {parsed.out_of_corpus_law_mentioned}. "
                    "Hệ thống từ chối suy đoán để tránh sai lệch căn cứ pháp lý."
                ),
            )

        # 2. Every explicitly requested citation must be available in context.
        if parsed.citations and missing_citations:
            missing_str = ", ".join(missing_citations)
            return AbstainDecision(
                should_abstain=True,
                reason=AbstainReason.ABSTAIN_MISSING_ARTICLE,
                top_rerank_score=top_rerank,
                top_dense_score=top_dense,
                has_exact_hit=bool(exact_hits),
                missing_citations=list(missing_citations),
                message_vi=(
                    f"Chưa đủ căn cứ cho các trích dẫn được yêu cầu ({missing_str}). "
                    "Vui lòng kiểm tra lại văn bản, điều và khoản cần đối chiếu."
                ),
            )

        # 3. Exact evidence remains once every explicit citation has passed the checks above.
        if exact_hits:
            return AbstainDecision(
                should_abstain=False,
                reason=AbstainReason.PASS_EXACT,
                top_rerank_score=top_rerank,
                top_dense_score=top_dense,
                has_exact_hit=True,
                missing_citations=list(missing_citations),
                message_vi="Đã xác thực điều luật trích dẫn trực tiếp trong kho dữ liệu.",
            )

        # 4. Empty candidate list
        if not evidence:
            return AbstainDecision(
                should_abstain=True,
                reason=AbstainReason.ABSTAIN_EMPTY_RESULTS,
                top_rerank_score=0.0,
                top_dense_score=0.0,
                has_exact_hit=False,
                missing_citations=list(missing_citations),
                message_vi="Không tìm thấy căn cứ pháp lý hoặc nội dung giáo trình phù hợp với câu hỏi.",
            )

        # 5. Calibrated cross-encoder confidence check (mode-aware + multi-signal)
        if parsed.mode in _NARRATIVE_MODES:
            threshold = self.narrative_rerank_threshold
        elif parsed.mode == ArchetypeMode.FREE_CHAT:
            threshold = self.free_chat_rerank_threshold
        else:
            threshold = self.rerank_threshold

        max_overlap = max(
            (self._lexical_overlap_count(parsed.normalized_nfc, d) for d in evidence),
            default=0,
        )

        if reranker_available:
            if top_rerank < threshold and (
                top_dense < self.multi_signal_dense_threshold or max_overlap < 2
            ):
                return AbstainDecision(
                    should_abstain=True,
                    reason=AbstainReason.ABSTAIN_LOW_CONFIDENCE,
                    top_rerank_score=top_rerank,
                    top_dense_score=top_dense,
                    has_exact_hit=False,
                    missing_citations=list(missing_citations),
                    message_vi=(
                        f"Độ tin cậy truy xuất ({top_rerank:.3f}) thấp hơn ngưỡng an toàn ({threshold:.2f}). "
                        "Câu hỏi có thể nằm ngoài phạm vi môn Pháp luật Đại cương."
                    ),
                )
        else:
            lexical_match = max_overlap >= 2
            if lexical_match and parsed.mode in (ArchetypeMode.AUTO, ArchetypeMode.FREE_CHAT):
                query_phrases = (
                    self._content_bigrams(parsed.normalized_nfc) - _GENERIC_REQUEST_BIGRAMS
                )
                lexical_match = any(
                    query_phrases & self._content_bigrams(doc.passage_text()) for doc in evidence
                )
            if top_dense < self.degraded_dense_threshold and not lexical_match:
                return AbstainDecision(
                    should_abstain=True,
                    reason=AbstainReason.ABSTAIN_LOW_CONFIDENCE,
                    top_rerank_score=top_rerank,
                    top_dense_score=top_dense,
                    has_exact_hit=False,
                    missing_citations=list(missing_citations),
                    message_vi="Không đủ bằng chứng liên quan trực tiếp trong kho dữ liệu để trả lời an toàn.",
                )

        return AbstainDecision(
            should_abstain=False,
            reason=AbstainReason.PASS_EVIDENCE,
            top_rerank_score=top_rerank,
            top_dense_score=top_dense,
            has_exact_hit=False,
            missing_citations=list(missing_citations),
            message_vi="Đạt ngưỡng bằng chứng xác thực.",
        )
