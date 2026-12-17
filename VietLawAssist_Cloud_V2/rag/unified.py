"""Dated statutory retrieval with supplementary academic evidence for V3."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import copy
from datetime import date
import re
from time import perf_counter
from typing import Protocol

from VietLawAssist_Cloud_V2.backend.citation_points import cited_points
from VietLawAssist_Cloud_V2.backend.qhpl_gift import completed_gift
from VietLawAssist_Cloud_V2.backend.traffic_signals import signal_references
from VietLawAssist_Cloud_V2.backend.source_provenance import _verbatim_excerpt
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import (
    extract_word_tokens, normalize_for_search, strip_vietnamese_diacritics,
)
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.effective_text import UnclearEventDate, bind_edition, edition, vietnam_today
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.qppl_comparison import reward_contrast
from VietLawAssist_Cloud_V2.rag.query_parser import CitationRef, ParsedQuery, parse_legal_query
from VietLawAssist_Cloud_V2.rag.unified_topics import (
    authored_study_topics, course_topics, exam_combined_civil_articles, exam_internal_duty,
    exam_part_articles, exam_temporal_scope, governing_articles, guarantee_articles, primary_study_topics,
)


_THEORY = {
    ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT, ArchetypeMode.TRUE_FALSE,
}
_COURSE_BALANCE = _THEORY | {
    ArchetypeMode.QPPL_STRUCTURE, ArchetypeMode.QHPL_STRUCTURE, ArchetypeMode.VPPL_ELEMENTS,
}
_CALCULATION = {ArchetypeMode.CRIMINAL_AGE, ArchetypeMode.CIVIL_INHERIT}
_HARD_ABSTAIN = {
    AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW, AbstainReason.ABSTAIN_OFF_TOPIC,
}
_EDITORIAL_WORDS = frozenset(
    "luat phap quy pham trong cua tra loi giai thich cho the nao nghia la dieu khoan".split()
)
_INHERITANCE_COMPUTE = re.compile(r"\b(?:chia|tinh|phan chia|xac dinh|huong)\b")
_LEGAL_EVENT_DEFINITION = re.compile(
    r"\b(?:giai thich (?:khai niem )?su (?:kien|bien) phap ly"
    r"|su (?:kien|bien) phap ly (?:la gi|nghia la gi|duoc hieu the nao))"
    r"(?: (?:va )?(?:cho|neu|lay) (?:mot )?vi du)?$"
)
_ACT_GLOSSARY = re.compile(
    r"^trong (?:bo )?luat nay (?:cac )?tu ngu (?:duoi day|sau day) duoc hieu nhu sau\b"
)


_EVENT = (
    r"(?:xay ra|pham toi|thuc hien(?: hanh vi(?: pham toi)?)?|hanh vi|hieu luc|ky ket|"
    r"lap di chuc|mo thua ke|chet|qua doi|tu vong)"
)
_CALENDAR_DATE = (
    r"(?P<when>(?P<d>\d{1,2})(?: thang)? (?P<m>\d{1,2})(?: nam)? (?P<y>\d{4})|"
    r"(?P<iso_y>\d{4}) (?P<iso_m>\d{1,2}) (?P<iso_d>\d{1,2}))"
)
# Keep date punctuation until abbreviated time expressions have been recognized.
# Requiring separators or month/year words avoids treating arbitrary numbers as dates.
_SHORT_DAY = re.compile(
    r"\b(?:vao(?: dung)?|dung|tai\s+thoi\s+diem)\s+(?:ngay\s+)?"
    r"(?=(?:\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*\d{4}|"
    r"\d{4}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*\d{1,2}|"
    r"\d{1,2}\s+thang\s+\d{1,2}\s+nam\s+\d{4})\b)"
)
_EVENT_DATE = re.compile(rf"\b(?P<event>{_EVENT})(?: (?:thuoc|theo) (?:khoan \d+ )?dieu \d+ (?:blhs|bo luat hinh su)(?: \d{{4}})?)?"
    rf"(?: vao| dung| tai thoi diem)? ngay {_CALENDAR_DATE}\b")
_DATE_FIRST = re.compile(
    rf"(?<!sinh )\bngay {_CALENDAR_DATE} (?:la ngay )?(?:(?:(?:ong|ba|anh|chi) )?[a-z] )?"
    rf"(?P<event>{_EVENT})\b"
)
_NEXT_DATE = re.compile(rf" (?:va|hoac|den) (?:ngay )?{_CALENDAR_DATE}\b")


def _event_text(query: str) -> str:
    """Normalize ‘vào 1/3/2027’ and ‘vào ngày …’ alike, retaining the event and birth guards."""
    folded = strip_vietnamese_diacritics(query).lower()
    return normalize_for_search(_SHORT_DAY.sub("ngay ", folded))


def _calendar_day(match: re.Match[str]) -> date:
    y, m, d = (int(match[key] or match["iso_" + key]) for key in ("y", "m", "d"))
    try:
        return date(y, m, d)
    except ValueError as exc:
        raise UnclearEventDate(
            f"Ngày {d:02d}/{m:02d}/{y:04d} không hợp lệ. Hãy kiểm tra lại ngày xảy ra sự kiện."
        ) from exc


def _event_day(text: str) -> date | None:
    """Use only dates linked to events, excluding birth dates and dates of unrelated facts."""
    events: dict[date, set[str]] = {}
    bound: set[int] = set()
    for pattern in (_EVENT_DATE, _DATE_FIRST):
        for match in pattern.finditer(text):
            # A date between two events belongs to the preceding event when
            # it is explicitly attached, e.g. 'lập di chúc ngày ... A chết ngày ...'.
            offset = match.start("when")
            if offset in bound:
                continue
            event = match["event"]
            events.setdefault(_calendar_day(match), set()).add(event)
            bound.add(offset)
            if pattern is _EVENT_DATE:
                more = _NEXT_DATE.match(text, match.end())
                while more is not None:
                    events.setdefault(_calendar_day(more), set()).add(event)
                    bound.add(more.start("when"))
                    more = _NEXT_DATE.match(text, more.end())
    if len(events) > 1 and re.search(r"\b(?:chia (?:di san|thua ke)|thoi diem mo thua ke)\b", text):
        # A will's execution date is distinct from the opening of the estate.
        openings = [day for day, types in events.items() if types & {"chet", "qua doi", "tu vong", "mo thua ke"}]
        if len(openings) == 1 and all(day == openings[0] or types == {"lap di chuc"}
                                     for day, types in events.items()):
            return openings[0]
    if len(events) > 1:
        days = ", ".join(f"{day:%d/%m/%Y}" for day in sorted(events)[:4])
        raise UnclearEventDate(
            f"Có nhiều ngày sự kiện ({days}). Hãy nêu một ngày cần áp dụng luật "
            "hoặc tách từng sự kiện thành câu hỏi riêng kèm ngày tương ứng."
        )
    return next(iter(events), None)


class AcademicSearch(Protocol):
    def search(self, query: str, *, limit: int) -> Sequence[Mapping[str, object]]: ...

    def get(self, doc_id: str, *, location_only: bool = False) -> Mapping[str, object] | None: ...


class LegalEditions(Protocol):
    def resolve(self, doc: RetrievedDoc, as_of: date) -> RetrievedDoc | None: ...


def _legacy_resolve(doc: RetrievedDoc, as_of: date) -> RetrievedDoc | None:
    try:
        effective_date = date.fromisoformat(doc.effective_date or "")
    except ValueError:
        return None
    return doc if doc.is_active and effective_date <= as_of else None


def _academic_doc(raw: Mapping[str, object]) -> RetrievedDoc:
    chapter = raw.get("chapter")
    return RetrievedDoc(
        doc_id=str(raw["doc_id"]),
        doc_type="textbook",
        title=str(raw["title"]),
        content=str(raw["content"]),
        chapter=str(raw.get("chapter_title") or ""),
        chapter_number=chapter if type(chapter) is int else None,
        source_doc=str(raw["source_id"]),
        verification_status=str(raw.get("review_status") or "curated_unverified"),
    )


def _matches_academic(query: str, doc: RetrievedDoc) -> bool:
    """Require topic overlap above generic classroom language before opening a theory route."""
    def topical(text: str) -> set[str]:
        tokens = extract_word_tokens(normalize_for_search(text), drop_stopwords=True)
        return set(tokens) - _EDITORIAL_WORDS

    subject = topical(query)
    return bool(subject and subject <= topical(doc.title)) or len(subject & topical(doc.content)) >= 3


def _academic_metadata(raw: Mapping[str, object]) -> dict[str, object]:
    retained = {
        key: raw[key]
        for key in (
            "source_id", "source_url", "edition", "section_id", "source_sha256",
            "content_sha256", "review_status", "flags", "spans", "page_verified", "text_image_checked",
        )
        if key in raw
    }
    return {**retained, "citation_role": "academic", "is_current_law": False}


def estate_reference_year(query: str) -> int | None:
    """Return a single opening year only when the estate question omits the exact date."""
    text = _event_text(query)
    if not re.search(r"\b(?:di san|thua ke|di chuc)\b", text):
        return None
    if _EVENT_DATE.search(text) or _DATE_FIRST.search(text):
        return None
    years = set(re.findall(
        r"\b(?:chet|qua doi|tu vong|mat|mo thua ke)(?: cung thoi diem)?(?: vao)? nam ((?:19|20)\d{2})\b",
        text,
    ))
    return int(years.pop()) if len(years) == 1 else None


def format_unified_context(
    evidence: Sequence[RetrievedDoc],
    academic_citations: Mapping[str, Mapping[str, object]] | None = None,
) -> str:
    """Keep source identities and complete passages in the same immutable blocks."""
    academic_citations = academic_citations or {}
    blocks: list[str] = []
    for doc in evidence:
        text = RAGPipelineV2._format_context([doc])
        # The legacy formatter numbers a single document as [1]. Stable V3 IDs
        # identify edition/page-bound evidence throughout preparation and audit.
        text = text.removeprefix("[1] ")
        locator = f"Nguồn {doc.doc_id}"
        if doc.doc_type == "article" and doc.applicability_note:
            text += f"\n[Lưu ý về phạm vi áp dụng] {doc.applicability_note}"
        if doc.doc_type == "textbook":
            entry = academic_citations.get(doc.doc_id, {})
            spans = entry.get("spans")
            if isinstance(spans, list):
                pages = [
                    f"PDF {span.get('pdf')}"
                    + (f", trang in {span['printed']}" if span.get("printed") is not None else "")
                    for span in spans
                    if isinstance(span, dict) and span.get("pdf") is not None
                ]
                if pages:
                    locator += " | " + " / ".join(dict.fromkeys(pages))
            locator += " | Học liệu dùng để giải thích lý luận"
        blocks.append(f"[{locator}]\n{text}")
    return "\n\n---\n\n".join(blocks)


class _LegalAndCourseStore:
    """Use a pinned course catalog without importing any of its legal rows."""

    def __init__(self, legal: CorpusStore, course: CorpusStore) -> None:
        self.legal = legal
        self.course = course

    def __getattr__(self, attribute: str):
        return getattr(self.legal, attribute)

    def get_doc_by_id(self, doc_id: str, doc_type: str | None = None) -> RetrievedDoc | None:
        doc = self.legal.get_doc_by_id(doc_id, doc_type=doc_type)
        if doc is None and doc_type in (None, "textbook"):
            doc = self.course.get_doc_by_id(doc_id, doc_type="textbook")
        return doc

    def search_fts_textbook(self, query: str, *, top_k: int = 20) -> list[RetrievedDoc]:
        docs = self.legal.search_fts_textbook(query, top_k=top_k)
        supplemental = self.course.search_fts_textbook(query, top_k=top_k)
        by_id = {doc.doc_id: doc for doc in supplemental}
        by_id.update({doc.doc_id: doc for doc in docs})
        return sorted(by_id.values(), key=lambda doc: (-doc.fts_score, doc.doc_id))[:top_k]


class UnifiedRetriever:
    """Use the same ranker as V2 while binding dates and reserving complete source blocks.

    Top-k is a ranking target. Required documents beyond k remain after the top
    k in the bundle for the token packer to fit or reject as a unit.
    """

    def __init__(
        self,
        legacy: RAGPipelineV2,
        *,
        academic: AcademicSearch | None = None,
        legal: LegalEditions | None = None,
        course_store: CorpusStore | None = None,
        candidate_limit: int = 24,
    ) -> None:
        if candidate_limit < 5:
            raise ValueError("candidate_limit must be at least 5")
        self._candidate_pipeline = copy(legacy)
        if isinstance(legacy, RAGPipelineV2):
            # Compatibility paths and V18 remain on their original character
            # cap. V3's prompt packer applies the tokenizer budget downstream.
            self._candidate_pipeline.max_context_chars = 1_000_000
        self.store = legacy.store
        if course_store is not None:
            self._candidate_pipeline.store = _LegalAndCourseStore(self.store, course_store)
        self.max_context_chars = legacy.max_context_chars
        self.academic = academic
        self.legal = legal
        self.candidate_limit = candidate_limit

    def resolve_as_of(self, query: str, explicit: date | None = None, *,
                      inherited: date | None = None) -> date:
        """Resolve an applicant's date, one clearly stated event date, or today in Vietnam."""
        if explicit is not None:
            return explicit
        norm = _event_text(query)
        if (observed := _event_day(norm)) is not None:
            return observed
        if (
            re.search(r"\b(?:ban goc|ban ban dau|chua sua doi)\b", norm)
            and "VBQPPL2025" in parse_legal_query(query).mentioned_laws
        ):
            selected = edition(norm)
            if selected is not None:
                return selected
        today = vietnam_today()
        if year := estate_reference_year(query):
            return today if year == today.year else date(year, 12, 31)
        if inherited is not None:
            return inherited
        return today

    def _resolve(
        self, doc: RetrievedDoc, as_of: date, revision: date | None,
    ) -> RetrievedDoc | None:
        if doc.doc_type != "article":
            return doc
        if self.legal is not None:
            resolved = self.legal.resolve(doc, as_of)
            if resolved is None:
                return None
            return resolved.model_copy(update={
                "exact_match": doc.exact_match,
                "comparison_content": (
                    doc.comparison_content
                    if doc.comparison_content and doc.comparison_content in resolved.content else None
                ),
            })
        if doc.law_code == "VBQPPL2025":
            doc = bind_edition(doc, revision)
            if doc is None:
                return None
        return _legacy_resolve(doc, as_of)

    def _catalog_article(self, doc_id: str, as_of: date) -> RetrievedDoc | None:
        getter = getattr(self.legal, "get_article", None)
        return getter(doc_id, as_of) if getter is not None else None

    def _dated_phrase_candidates(self, query: str, as_of: date) -> dict[str, RetrievedDoc]:
        """Recover wording absent from the static index, including in earlier editions."""
        search = getattr(self.legal, "search", None)
        lookup = getattr(self.store, "get_doc_by_id", None)
        if search is None or lookup is None:
            return {}

        # SQLite FTS uses OR. A shared generic word is insufficient to outrank
        # the legacy ranking. Require a contiguous phrase specific to this edition.
        tokens = normalize_for_search(query).split()[:32]
        phrases = {
            " " + " ".join(group) + " "
            for group in zip(tokens, tokens[1:], tokens[2:])
            if len(set(group) - _EDITORIAL_WORDS) >= 2
        }
        if not phrases:
            return {}
        matches = {}
        for hit in search(query, as_of, limit=5):
            key = hit["master_id"]
            indexed = lookup(key, doc_type="article")
            if indexed is not None and indexed.is_active and indexed.content == hit["content"]:
                continue
            previous = f" {normalize_for_search(indexed.content)} " if indexed and indexed.is_active else ""
            current = f" {normalize_for_search(hit['content'])} "
            if not any(term in current and term not in previous for term in phrases):
                continue
            # Recheck the catalog to reject missing or ambiguous intervals.
            document = self._catalog_article(key, as_of)
            if document is not None and document.content == hit["content"]:
                matches[key] = document
        return matches

    def _exact(
        self, parsed: ParsedQuery, as_of: date, revision: date | None,
        ranked: Mapping[str, RetrievedDoc],
    ) -> tuple[list[RetrievedDoc], list[str], list[dict[str, object]]]:
        exact: dict[str, RetrievedDoc] = {}
        missing: list[str] = []
        resolved_refs: list[dict[str, object]] = []
        points = cited_points(parsed)
        for ref in parsed.citations:
            if ref.law_code is None and parsed.out_of_corpus_law_mentioned:
                missing.append(ref.label(parsed.out_of_corpus_law_mentioned))
                continue
            bound = []
            if ref.law_code:
                dated = self._catalog_article(f"{ref.law_code}_D{ref.article_number}", as_of)
                if dated is not None:
                    bound = [dated.model_copy(update={"exact_match": True})]
            if not bound:
                hits = self.store.exact_article_lookup(ref.law_code, ref.article_number, include_inactive=True)
                bound = [
                    selected for doc in hits
                    if (selected := self._resolve(doc, as_of, revision)) is not None
                ]
            if len(bound) != 1:
                note = "chưa xác định duy nhất văn bản" if bound else "chưa xác thực bản có hiệu lực"
                missing.append(f"{ref.label()} ({note})")
                continue

            selected = bound[0]
            desired_points = points.get((ref.law_code, ref.article_number, ref.clause_number), ()) or (None,)
            if absent := [p for p in desired_points if not _verbatim_excerpt(selected.content, ref.clause_number, p)]:
                missing.extend(self._scoped_label(ref, point) for point in absent)
                continue
            exact[selected.doc_id] = self._with_companion(selected, ranked.get(selected.doc_id))
            resolved_refs.extend({
                "doc_id": selected.doc_id, "law_code": selected.law_code,
                "article_number": selected.article_number, "clause_number": ref.clause_number,
                "point": point, "effective_date": selected.effective_date,
            } for point in desired_points)
        documents = list(exact.values())
        if parsed.mode == ArchetypeMode.QPPL_STRUCTURE:
            documents = [self._scope_qppl(doc, resolved_refs, parsed) for doc in documents]
        return documents, missing, resolved_refs

    @staticmethod
    def _scope_qppl(
        doc: RetrievedDoc, refs: list[dict[str, object]], parsed: ParsedQuery,
    ) -> RetrievedDoc:
        scopes = [ref["clause_number"] for ref in refs if ref["doc_id"] == doc.doc_id]
        if not scopes or None in scopes:
            return doc
        numbers = [number for number in dict.fromkeys(scopes) if isinstance(number, (int, str))]
        comparison = doc.comparison_content
        # The solver examines one primary clause and the tied-reward exception.
        # Keep every point and condition belonging to the primary clause.
        if doc.doc_id == "BLDS2015_D572" and reward_contrast(parsed) and {2, 3}.issubset(numbers):
            numbers = [2]
            companion = _verbatim_excerpt(doc.content, 3, None)
            comparison = f"Khoản {companion}" if companion else comparison
        excerpts = [_verbatim_excerpt(doc.content, number, None) for number in numbers]
        if excerpts and all(excerpts):
            return doc.model_copy(update={
                "content": "\n\n".join(f"Khoản {text}" for text in excerpts),
                "comparison_content": comparison,
            })
        return doc

    @staticmethod
    def _with_companion(doc: RetrievedDoc, ranked: RetrievedDoc | None) -> RetrievedDoc:
        if ranked is None or not ranked.comparison_content:
            return doc
        # The legacy scoped route labels the companion "Khoản N." while the
        # canonical article uses "N.". Verify against the dated text before reuse.
        companion = ranked.comparison_content
        marker = re.fullmatch(r"Khoản (\d+)\.\s+(.+)", companion, re.DOTALL)
        if marker:
            raw = _verbatim_excerpt(doc.content, int(marker[1]), None)
            if raw.partition(".")[2].strip() == marker[2].strip():
                return doc.model_copy(update={"comparison_content": companion})
        return doc

    @staticmethod
    def _scoped_label(ref: CitationRef, point: str | None) -> str:
        return f"Điểm {point} {ref.label()}" if point else ref.label()

    def retrieve(
        self, query: str, *, mode: ArchetypeMode = ArchetypeMode.AUTO,
        as_of: date | None = None, top_k: int = 5, focus: str | None = None,
    ) -> EvidenceBundle:
        if not 1 <= top_k <= self.candidate_limit:
            raise ValueError("top_k must be in the configured candidate range")
        start = perf_counter()
        parsed = parse_legal_query(query, mode=mode)
        as_of = self.resolve_as_of(query, as_of)
        revision = edition(f"{as_of.day:02d}/{as_of.month:02d}/{as_of.year}")

        from VietLawAssist_Cloud_V2.backend.question_understanding import is_mock_provision
        simulated = (
            mode == ArchetypeMode.QPPL_STRUCTURE and not parsed.mentioned_laws
            and not parsed.historical_laws and not parsed.out_of_corpus_law_mentioned
            and not any(ref.law_code for ref in parsed.citations) and is_mock_provision(query)
        )
        search_query = "Phân tích cấu trúc và cách thể hiện quy phạm pháp luật" if simulated else query
        if simulated:
            parsed = parse_legal_query(search_query, mode=mode)
        baseline = self._candidate_pipeline.retrieve(search_query, mode=mode, top_k=self.candidate_limit)
        baseline_by_id = {d.doc_id: d for d in baseline.evidence}
        required_rank = [
            str(doc_id) for doc_id in baseline.telemetry.get("rubric_context_ids", ())
        ]
        exact, missing, explicit_refs = self._exact(parsed, as_of, revision, baseline_by_id)
        selected = {d.doc_id: d for d in exact}
        candidates: dict[str, RetrievedDoc] = {}
        for doc in baseline.evidence:
            if simulated and doc.doc_type == "article":
                continue
            if doc.doc_id in selected or doc.exact_match:
                continue
            # A date-specific VBQPPL record must be rebound from full source
            # unless the candidate was already narrowed to an administrative excerpt.
            if doc.law_code == "VBQPPL2025" and self.legal is None:
                doc = self.store.get_doc_by_id(doc.doc_id, doc_type="article") or doc
            if resolved := self._resolve(doc, as_of, revision):
                candidates[resolved.doc_id] = resolved

        issue_articles: dict[str, RetrievedDoc] = {}
        supporting_articles: dict[str, RetrievedDoc] = {}
        course_candidates: dict[str, RetrievedDoc] = {}
        temporal_focus = bool(focus and not simulated and exam_temporal_scope(parsed, focus))
        scoped_issues = (
            exam_combined_civil_articles(parsed, focus)
            if focus and not simulated and as_of >= date(2017, 1, 1) else []
        )
        if temporal_focus:
            # The 2025 Act ends before any (different) successor text. Resolve
            # by the request's edition, then use academic sources when needed.
            scoped_issues = ["VBQPPL2025_D55", "VBQPPL2025_D58"]
        internal_duty = bool(focus and exam_internal_duty(parsed))
        if scoped_issues or internal_duty:
            # Keep exact references and rubric-required sources. Shared facts
            # alone should not rank fuzzy statutory matches for these parts.
            candidates = {key: doc for key, doc in candidates.items()
                          if doc.doc_type != "article" or key in scoped_issues or key in required_rank}
        source_lookup = getattr(self._candidate_pipeline.store, "get_doc_by_id", None)
        if source_lookup is not None:
            issue_ids = [] if simulated else governing_articles(parsed)
            if scoped_issues:
                issue_ids = scoped_issues
            elif focus and not simulated:
                issue_ids = list(dict.fromkeys([*exam_part_articles(parsed, focus), *issue_ids]))
            # The transaction and the general conditions for validity must not depend
            # on a person's name getting a high full-text rank. The latter supports the
            # analysis after the specific rules and the course material have their slots.
            gift = (
                mode == ArchetypeMode.QHPL_STRUCTURE and not (focus or simulated or parsed.citations)
                and not parsed.historical_laws and not parsed.out_of_corpus_law_mentioned
                and set(parsed.mentioned_laws) <= {"BLDS2015"} and completed_gift(parsed.normalized_nfc)
            )
            if gift:
                issue_ids = ["BLDS2015_D457", "BLDS2015_D458", "BLDS2015_D117"]
            for doc_id in issue_ids:
                if doc_id in selected:
                    continue
                doc = candidates.pop(doc_id, None)
                if doc is None:
                    doc = self._catalog_article(doc_id, as_of)
                if doc is None and (raw := source_lookup(doc_id, doc_type="article")) is not None:
                    doc = self._resolve(raw, as_of, revision)
                if doc is not None:
                    if gift and doc_id == "BLDS2015_D117":
                        supporting_articles[doc_id] = doc
                    else:
                        issue_articles[doc_id] = doc
                elif mode == ArchetypeMode.CRIMINAL_AGE:
                    # The offense definition and age/severity rules are required
                    # when specified by the case. Do not substitute another law.
                    required_rank.append(doc_id)
            topic_ids = course_topics(parsed)
            if temporal_focus:
                topic_ids = list(dict.fromkeys(["TB_CH02_2.3.4_2.3.5", *topic_ids]))
            for doc_id in topic_ids:
                if doc_id in selected:
                    continue
                doc = candidates.pop(doc_id, None) or source_lookup(doc_id, doc_type="textbook")
                if doc is not None:
                    course_candidates[doc_id] = doc
        if mode == ArchetypeMode.CRIMINAL_AGE:
            required_rank.extend(issue_articles)
        if mode == ArchetypeMode.CIVIL_INHERIT and "BLDS2015_D644" in issue_articles:
            # The protected-share analysis also applies when it rules out a
            # claimant and the allocation itself has no deduction to cite.
            required_rank.append("BLDS2015_D644")
        if not parsed.citations and not parsed.mentioned_laws and not parsed.historical_laws:
            named_topics = [key for key in primary_study_topics(parsed) if key in course_candidates]
            if len(named_topics) > 1:
                required_rank.extend(named_topics)
            # A lesson's example is optional. Bind the illustration to a
            # verified edition without turning the question into an estate case.
            events = course_candidates.get("TH_CH04_SEC04_LEGAL_EVENTS")
            if (events and mode in _THEORY and not parsed.out_of_corpus_law_mentioned
                    and re.search(r"\bchet\b.{0,95}\bmo thua ke\b", normalize_for_search(events.content))):
                key = "BLDS2015_D611"
                example = candidates.get(key) or self._catalog_article(key, as_of)
                if example is not None:
                    issue_articles.setdefault(key, example)

        if mode == ArchetypeMode.QHPL_STRUCTURE and not scoped_issues and (guarantees := guarantee_articles(parsed)):
            # The loan and its guarantee may fill the whole retrieval budget.
            # The generic course outline then yields to the controlling laws.
            required_rank = list(dict.fromkeys([*guarantees, *required_rank]))
            guide = "TH_CH04_SEC03_QHPL_ELEMENTS"
            if len(required_rank) > top_k and guide in required_rank:
                required_rank.remove(guide)

        # The older element guide duplicates the newer course outline. Leave
        # room for the contract-specific duty when the facts concern liability.
        old_guide = "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS"
        new_guide = "PR_GT_PLDC_VPPL_ELEMENTS"
        if mode == ArchetypeMode.VPPL_ELEMENTS and new_guide in course_candidates and old_guide in required_rank:
            required_rank = [new_guide if key == old_guide else key for key in required_rank]
            candidates.pop(old_guide, None)
        if scoped_issues and not temporal_focus and all(key in issue_articles for key in scoped_issues):
            # Arts. 116 and 117 are generic classroom context. Keep them
            # available after the transaction-specific rules.
            generic = {"BLDS2015_D116", "BLDS2015_D117"}
            required_rank = [key for key in required_rank if key not in generic]
        dated_candidates: dict[str, RetrievedDoc] = {}
        if (not simulated and not scoped_issues and not internal_duty and not parsed.citations
                and not parsed.out_of_corpus_law_mentioned and not parsed.historical_laws
                and baseline.abstain.reason not in _HARD_ABSTAIN):
            # A dated phrase outranks other fuzzy matches, never an explicit
            # reference, a required source, or a rule-selected governing article.
            for key, doc in self._dated_phrase_candidates(focus or search_query, as_of).items():
                if key not in issue_articles and (not parsed.mentioned_laws or doc.law_code in parsed.mentioned_laws):
                    dated_candidates[key] = candidates.pop(key, doc)
        candidates = {**issue_articles, **course_candidates, **supporting_articles, **dated_candidates, **candidates}
        if (
            mode in {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT}
            and "TH_CH04_SEC04_LEGAL_EVENTS" in course_candidates and not focus
            and not (parsed.citations or parsed.mentioned_laws or parsed.historical_laws
                     or parsed.out_of_corpus_law_mentioned)
            and _LEGAL_EVENT_DEFINITION.search(parsed.normalized_ascii)
        ):
            # Keep the selected illustration, required sources and exact hits.
            # A fuzzy glossary hit limits its definitions to its own act.
            candidates = {
                key: doc for key, doc in candidates.items()
                if doc.doc_type != "article" or key in required_rank or key in issue_articles
                or not any(_ACT_GLOSSARY.match(normalize_for_search(line))
                           for line in doc.content.splitlines()[:4])
            }
        required = list(dict.fromkeys([*selected, *required_rank]))
        for doc_id in required_rank:
            if doc_id in candidates:
                selected[doc_id] = candidates.pop(doc_id)
        required_missing = [doc_id for doc_id in required if doc_id not in selected]
        missing.extend(f"{doc_id} (thiếu căn cứ đi kèm)" for doc_id in required_missing)

        academic_start = perf_counter()
        academic_citations: dict[str, dict[str, object]] = {}
        academic_candidates: dict[str, RetrievedDoc] = {}
        authored_candidates: dict[str, RetrievedDoc] = {}
        if (
            self.academic is not None
            and not missing
            and not parsed.out_of_corpus_law_mentioned
            and baseline.abstain.reason not in _HARD_ABSTAIN
            and mode in _COURSE_BALANCE
        ):
            # Explicit and rubric-required sources already have their slots.
            # In applied cases, reserve slots for the governing articles as well.
            open_slots = top_k - len(selected) - sum(key not in selected for key in issue_articles)
            if mode == ArchetypeMode.QHPL_STRUCTURE and "TH_CH04_SEC04_LEGAL_EVENTS" in course_candidates:
                open_slots -= int("TH_CH04_SEC04_LEGAL_EVENTS" not in selected)
            if sum(len(doc.content) for doc in course_candidates.values()) > self.max_context_chars:
                # Detailed lesson passages already occupy the conceptual context.
                # Another note on their topic could displace the full explanation.
                open_slots = 0
            lookup = getattr(self.academic, "get", None)
            reviewed_comparison = None
            if (
                lookup is not None and mode in _THEORY and open_slots > 0
                and not (parsed.citations or parsed.mentioned_laws or parsed.historical_laws or issue_articles)
            ):
                # Use the same verified passage as the reviewed course route,
                # while leaving the actual illustrative facts to the writer.
                from VietLawAssist_Cloud_V2.backend.academic_scope import applied_morals_excerpt

                reviewed_comparison = applied_morals_excerpt(
                    self.academic, focus or query, context=query if focus else "",
                )
            if reviewed_comparison is not None:
                doc = _academic_doc(reviewed_comparison)
                selected[doc.doc_id] = doc
                required.append(doc.doc_id)
                academic_citations[doc.doc_id] = {
                    **_academic_metadata(reviewed_comparison),
                    "reviewed_excerpt_page": reviewed_comparison["spans"][0]["printed"],
                }
                # Approximate matches to statutes and adjacent OCR add no
                # authority to this classroom comparison. Keep the course guide.
                candidates = dict(course_candidates)
                open_slots -= 1
            if lookup is not None and open_slots > 0:
                for key in authored_study_topics(parsed)[:open_slots]:
                    raw = lookup(key)
                    if (raw and raw.get("doc_id") == key and raw.get("source_id") == "F-LEARNING"
                            and raw.get("review_status") == "authored"
                            and raw.get("section_id") == key.rpartition(":")[2]
                            and raw.get("eligible") and raw.get("content")):
                        authored_candidates[key] = _academic_doc(raw)
                        academic_citations[key] = _academic_metadata(raw)
            if reviewed_comparison is None:
                for raw in self.academic.search(query, limit=5):
                    doc = _academic_doc(raw)
                    if _matches_academic(query, doc):
                        academic_candidates[doc.doc_id] = doc
                        academic_citations[doc.doc_id] = _academic_metadata(raw)
        academic_ms = (perf_counter() - academic_start) * 1000

        if authored_candidates:
            # Retain the issue-specific statutes and put them first so token
            # packing considers them before approximate statutory matches.
            for doc_id, doc in issue_articles.items():
                selected.setdefault(doc_id, doc)
        for doc_id, doc in authored_candidates.items():
            selected.setdefault(doc_id, doc)
            academic_candidates.pop(doc_id, None)

        # A request for the lookup method gives no basis for applying random
        # statutes which happen to mention a date. Preserve exact references,
        # governing rules, exam subparts and every rubric-required passage.
        if (mode in _THEORY and not focus and not issue_articles
                and not (parsed.citations or parsed.mentioned_laws or parsed.historical_laws
                         or parsed.out_of_corpus_law_mentioned)
                and ("F-LEARNING:section:2.2.2" in selected
                     or "TB_CH02_2.3.4_2.3.5" in selected)):
            from VietLawAssist_Cloud_V2.backend.academic_scope import lookup_method_only

            if lookup_method_only(query):
                candidates = {key: doc for key, doc in candidates.items() if doc.doc_type != "article"}

        # Leave a slot for a matching academic source without displacing laws
        # that the legal rules explicitly mark as required.
        if course_candidates and mode in _COURSE_BALANCE and len(selected) < top_k:
            # A named contract or safeguard should not be displaced by a
            # general guide that was already selected for another legal issue.
            if len(issue_articles) + len(selected) < top_k or not issue_articles:
                doc_id = next(iter(course_candidates))
                selected.setdefault(doc_id, course_candidates[doc_id])

        if academic_candidates and len(selected) < top_k and (
            (not course_candidates and not authored_candidates)
            or (mode in _THEORY and not parsed.citations and not parsed.mentioned_laws
                and len(selected) + len(issue_articles) < top_k)
        ):
            doc_id = next(iter(academic_candidates))
            selected[doc_id] = academic_candidates.pop(doc_id)
        if mode in {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT, ArchetypeMode.QPPL_STRUCTURE}:
            # Named classroom concepts outrank broad lexical statute matches.
            candidates = {**course_candidates, **candidates}
        for doc in (*candidates.values(), *academic_candidates.values()):
            if len(selected) >= top_k:
                break
            selected.setdefault(doc.doc_id, doc)

        # A complete authored lesson replaces the overlapping general outline.
        # Keep both governing laws intact, including the priority of other signals.
        if (mode == ArchetypeMode.VPPL_ELEMENTS and new_guide in required
                and new_guide in selected and not parsed.citations and not missing):
            signal_ids = signal_references(
                query, [*issue_articles.values(), *authored_candidates.values()], as_of,
            )
            if signal_ids and all(key in selected for key in signal_ids):
                selected.pop(new_guide)
                required.remove(new_guide)
                required.extend(key for key in signal_ids if key not in required)

        evidence = list(selected.values())
        if parsed.out_of_corpus_law_mentioned or baseline.abstain.reason in _HARD_ABSTAIN:
            reason = (
                AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW
                if parsed.out_of_corpus_law_mentioned else baseline.abstain.reason
            )
            decision = baseline.abstain.model_copy(update={
                "should_abstain": True,
                "reason": reason,
                "missing_citations": missing,
            })
        elif missing:
            decision = AbstainDecision(
                should_abstain=True, reason=AbstainReason.ABSTAIN_MISSING_ARTICLE,
                has_exact_hit=bool(exact), missing_citations=missing,
                message_vi="Chưa xác minh được đầy đủ điều, khoản, điểm hoặc căn cứ đi kèm.",
            )
        elif (mode in _CALCULATION and not any(doc.doc_type == "article" for doc in evidence)):
            decision = AbstainDecision(
                should_abstain=True, reason=AbstainReason.ABSTAIN_EMPTY_RESULTS,
                message_vi="Cần căn cứ pháp luật áp dụng để kiểm chứng phép tính hoặc điều kiện chịu trách nhiệm.",
            )
        else:
            decision = self._candidate_pipeline.abstain_gate.evaluate(
                parsed, evidence, missing,
                reranker_available=not baseline.telemetry.get("reranker_degraded", True),
            )
            academic_only_theory = (
                decision.should_abstain and mode in _THEORY and not parsed.citations
                and not parsed.mentioned_laws and not parsed.historical_laws and academic_citations
                and any(doc.doc_id in academic_citations for doc in evidence)
                and not _INHERITANCE_COMPUTE.search(parsed.normalized_ascii)
            )
            if academic_only_theory:
                decision = AbstainDecision(
                    should_abstain=False, reason=AbstainReason.PASS_EVIDENCE,
                    message_vi="Học liệu khớp chủ đề. Chỉ dùng để giải thích lý luận.",
                )

        academic_citations = {key: value for key, value in academic_citations.items() if key in selected}
        formatted = "" if decision.should_abstain else format_unified_context(evidence, academic_citations)
        telemetry = {
            **baseline.telemetry,
            "final_count": len(evidence),
            "required_evidence_ids": required,
            "missing_required_evidence_ids": required_missing,
            # Keep curated topic selection distinct from fuzzy search hits.
            # The writer intersects this list with the actual packed passages.
            "selected_study_topic_ids": [
                key for key in selected if key in authored_candidates or key in course_candidates
            ],
            "resolved_explicit_refs": explicit_refs,
            "dated_phrase_ids": [key for key in dated_candidates if key in selected],
            "mock_provision": simulated,
            "top_k_ids": list(selected)[:top_k],
            "academic_citations": academic_citations,
            "legal_edition_binding": "catalog" if self.legal is not None else "legacy_snapshot",
            "as_of": as_of.isoformat(),
            "latency_ms": {
                **baseline.telemetry.get("latency_ms", {}),
                "academic": round(academic_ms, 2),
                "total": round((perf_counter() - start) * 1000, 2),
            },
        }
        return baseline.model_copy(update={
            "evidence": evidence,
            "abstain": decision,
            "missing_citations": missing,
            "formatted_context": formatted,
            "telemetry": telemetry,
        })
