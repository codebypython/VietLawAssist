"""V3 chat transport. Publish only the final, durably stored answer."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import date
from functools import lru_cache
import hashlib
import json
import re
import time
import uuid

from fastapi import HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from .academic_attribution import academic_attribution_issue
from .collateral import has_delivery_scenario
from .qppl_rules import qppl_barem_issue
from .edition_tutorial import edition_guidance, edition_issue, edition_tutorial
from .study_deposit import deposit_guidance, deposit_issue
from .study_fault import fault_guidance, fault_issue
from .study_norm import norm_guidance, norm_issue
from .theory_relations import relation_guidance, relation_issue
from .request_replay import ReplayError, ReplayResult, request_fingerprint
from .source_provenance import _verbatim_excerpt, applicability
from .citation_points import cited_points
from .tf_verifier import tf_verdict_issue
from ..rag.query_parser import LAW_ALIAS_MAP, parse_legal_query
from ..rag.unified import format_unified_context
from ..rag.unified_topics import authored_study_topics, course_topics, governing_articles
from ..data.text_norm import VIETNAMESE_LEGAL_STOPWORDS, normalize_for_search, normalize_nfc

_STAGES = {
    "interpretation": "Đang xác định yêu cầu và dữ kiện.",
    "retrieval": "Đang tra cứu văn bản và học liệu.",
    "solver": "Đang đối chiếu dữ kiện với quy định.",
    "packing": "Đang chọn căn cứ cho lời giải.",
    "generation": "Đang soạn lời giải.",
    "verification": "Đang kiểm tra lời giải.",
    "repair": "Đang sửa lời giải theo kết quả kiểm tra.",
    "saving": "Đang lưu lời giải đã kiểm tra.",
    "replay": "Đang khôi phục lượt đã gửi.",
}


@lru_cache(maxsize=1)
def shared_tokenizer(loader, directory, asset_times):
    # One immutable tokenizer for the ten account apps. A changed asset causes a fresh hash check.
    return loader(directory)


def linked_day(last_turn, expected_id):
    """Reuse only the date saved with the linked assistant response in this account."""
    if not last_turn or last_turn.get("role") != "assistant" or last_turn.get("id") != expected_id:
        return None
    try:
        metadata = json.loads(last_turn.get("provenance_json") or "{}")
        return date.fromisoformat(metadata["as_of"])
    except (ValueError, KeyError, TypeError):
        return None


def fallback_references(bundle, *, question, mode, as_of):
    """Keep the brief source list, expanding it when governing laws would be omitted."""
    available = [
        doc for doc in bundle.evidence
        if doc.doc_type != "article" or applicability(doc, as_of) == "active_in_snapshot"
    ]
    explicit_ids = {ref["doc_id"] for ref in bundle.telemetry.get("resolved_explicit_refs", ())}
    issue_ids = set(governing_articles(parse_legal_query(question, mode=mode)))
    primary = [doc for doc in available if doc.doc_id in explicit_ids | issue_ids]
    preview = available[:3]
    if all(doc in preview for doc in primary):
        return preview
    # The retriever already bounds the candidate list. Preserve the order within
    # each group and avoid dropping another controlling source at the preview cut.
    others = [doc for doc in available if doc not in primary]
    return (primary + others)[:max(3, len(primary))]


def legal_freshness(legal, day: date) -> dict[str, str]:
    """Report when the sources were checked, separately from the legal date."""
    checked = getattr(legal, "checked_through", None)
    if not isinstance(checked, date):
        return {}
    notice = f"Kho luật được cập nhật theo nguồn chính thức của Việt Nam đến ngày {checked:%d/%m/%Y}."
    if day > checked:
        notice += " Bài giải dùng các phiên bản đã lưu. Thay đổi sau mốc này có thể chưa được ghi nhận."
    return {"legal_checked_through": checked.isoformat(), "legal_update_notice": notice}


class DatedStore:
    """Run all legal lookups for a chat against the same checked edition as retrieval."""

    def __init__(self, store, legal, day):
        self.store, self.legal, self.day = store, legal, day

    def __getattr__(self, name):
        return getattr(self.store, name)

    def exact_article_lookup(self, law_code, article_number, clause_number=None, **kwargs):
        docs = self.store.exact_article_lookup(law_code, article_number, include_inactive=True)
        key = f"{law_code}_D{article_number}"
        if law_code and not any(doc.doc_id == key for doc in docs):
            dated = self.legal.get_article(key, self.day)
            if dated is not None:
                docs = [*docs, dated]
        matches = []
        for doc in docs:
            current = self.legal.resolve(doc, self.day)
            if current is None:
                continue
            if clause_number is not None and self.legal.lookup(
                doc.doc_id, self.day, clause=str(clause_number)
            ) is None:
                continue
            matches.append(current)
        return matches


class ChatTrace:
    def __init__(self, request_id: str, timeout: float):
        self.request_id = request_id
        self.started = self.last = time.perf_counter()
        self.deadline = self.started + timeout
        self.stage = None
        self.durations = defaultdict(float)
        self.queue = asyncio.Queue()
        self.interpretation = {}
        self.coverage = {}
        self.prompt_blocked = None
        self.exam = None
        self.part_label = None

    def advance(self, stage):
        now = time.perf_counter()
        if self.stage:
            self.durations[self.stage] += 1000 * (now - self.last)
        self.last = now
        self.stage = stage
        if stage:
            self.queue.put_nowait({"type": "progress", "data": {
                "request_id": self.request_id, "stage": stage,
                "message": (f"{self.part_label} · " if self.part_label else "") + _STAGES[stage],
                "elapsed_ms": round((now - self.started) * 1000),
            }})

    def metadata(self, settings, *, attempted, repaired, fallback, eligible, source):
        return {
            "request_id": self.request_id,
            "interpretation": self.interpretation,
            "evidence_coverage": self.coverage,
            "model_eligible": eligible,
            "packing_blocked": bool(self.prompt_blocked),
            "model_attempted": attempted,
            "model_authored": source in ("llm", "llm_repaired") and attempted and not fallback,
            "model_revision": settings.v3_model_revision if attempted else None,
            "adapter_id": settings.v3_adapter_id if attempted else None,
            "repaired": repaired,
            "fallback_reason": self.prompt_blocked or fallback,
            "stage_timings_ms": {key: round(ms, 2) for key, ms in self.durations.items()},
        }


def references_applicable(docs, required_ids, as_of: date):
    available = {d.doc_id for d in docs if d.doc_type == "article"
                 and applicability(d, as_of) == "active_in_snapshot"}
    return required_ids <= available


# Source labels written by format_unified_context. Recognize a malformed
# label too, so it cannot bypass the allow-list of complete packed passages.
_STUDY_REFERENCE = re.compile(
    r"(?<![\w:.-])(?:F-LEARNING:section:|textbook_2023:|(?:TH|TB)_CH|PR_)[\w:.-]*",
    re.IGNORECASE,
)
_AUTHORED_STUDY_ID = re.compile(r"F-LEARNING:section:[0-9]+(?:\.[0-9]+)*")
_STUDY_ID = re.compile(
    _AUTHORED_STUDY_ID.pattern +
    r"|textbook_2023:GT298_CH[0-9]{2}_P[0-9]{3}_L[0-9]{3}"
    r"|TH_CH[0-9]{2}_SEC[0-9]{2}_[A-Z0-9_]+"
    r"|TB_CH[0-9]{2}_[0-9]+(?:[._][0-9]+)+"
    r"|PR_[A-Z0-9]+(?:_[A-Z0-9]+)+",
    re.IGNORECASE,
)


def _review_study_ids(text, sources):
    """A recognized base label is a retry hint only. Never validate a fused ID."""
    supplied = {
        doc.doc_id.casefold(): doc.doc_id for doc in sources
        if doc.doc_type == "textbook" and doc.content.strip() and _STUDY_ID.fullmatch(doc.doc_id)
    }
    cited = {}
    hints = {}
    unverified = False
    for match in _STUDY_REFERENCE.finditer(text):
        reference = match[0].rstrip(".").casefold()
        if reference in supplied:
            cited[supplied[reference]] = None
            continue
        unverified = True
        # Only quote trusted complete IDs, never the generated suffix. A colon
        # after a document label differs from a longer genuine section number.
        for key, label in supplied.items():
            if (len(hints) < 3 and len(label) <= 96 and not _AUTHORED_STUDY_ID.fullmatch(label)
                    and reference.startswith(key + ":")):
                hints[label] = None
    return list(cited), unverified, list(hints)


def check_study_references(text, sources):
    """Match exact source IDs against nonempty study passages given to the model."""
    cited, unverified, _ = _review_study_ids(text, sources)
    return cited, unverified


def study_reference_issue(text, sources, required_ids):
    """Require authored citations marked upstream and validate all cited study IDs."""
    cited, unverified, hints = _review_study_ids(text, sources)
    if unverified:
        if hints:
            labels = ", ".join(f"[{label}]" for label in hints)
            return (
                f"Bản nháp đã nối thêm thông tin vào mã học liệu. Hãy đối chiếu đoạn có mã gốc {labels}. "
                "Chỉ chép nguyên mã nếu đoạn đó hỗ trợ nhận định. Bỏ nhận định thiếu căn cứ. "
                "Không nối số mục, tên chương hay số trang vào mã."
            )
        return "Chỉ ghi mã học liệu nguyên vẹn từ căn cứ đã cấp."
    required = {reference for reference in required_ids if _AUTHORED_STUDY_ID.fullmatch(reference)}
    if missing := required.difference(cited):
        return "Bổ sung các mã mục học liệu " + ", ".join(sorted(missing)) + " vào lập luận liên quan."
    return None


def required_citation_guidance(sources, required_laws, required_study):
    """Name the mandatory references backed by passages in this prompt."""
    targets = []
    for doc in sources:
        if doc.doc_type == "article" and doc.doc_id in required_laws:
            targets.append(f"Điều {doc.article_number} {doc.law_code}")
        elif doc.doc_type == "textbook" and doc.doc_id in required_study and _AUTHORED_STUDY_ID.fullmatch(doc.doc_id):
            targets.append(doc.doc_id)
    if not targets:
        return ""
    return "\nDẫn và áp dụng " + ", ".join(targets) + " trong phần giải thích."


def supporting_citation_guidance(sources, *, question, mode, as_of, required, topic_ids=None):
    """Suggest topic-specific citations only when their passages survived packing.

    A supporting source is not a mandatory citation. No retrieval hit on its own
    attests that the author relied on it or that a statement is supported.
    """
    if mode.value not in {"QHPL_STRUCTURE", "QPPL_STRUCTURE", "VPPL_ELEMENTS", "GENERAL_THEORY",
                          "TRUE_FALSE", "FREE_CHAT"}:
        return ""
    parsed = parse_legal_query(question, mode=mode)
    studies = {
        doc.doc_id for doc in sources
        if doc.doc_type == "textbook" and doc.content.strip() and _STUDY_ID.fullmatch(doc.doc_id)
        and (topic_ids is None or doc.doc_id in topic_ids)
    }
    preferred = [key for key in authored_study_topics(parsed) if key in studies]
    if not preferred:
        preferred = [key for key in course_topics(parsed) if key in studies][:1]
    # Only select legal identifiers derived from the routing rules. Never copy
    # a user-provided title or a retrieved snippet to the system message.
    applicable = set(governing_articles(parsed)) - required
    laws = [
        f"Điều {doc.article_number} {doc.law_code}" for doc in sources
        if doc.doc_type == "article" and doc.doc_id in applicable and doc.content.strip()
        and doc.doc_id == f"{doc.law_code}_D{doc.article_number}"
        and applicability(doc, as_of) == "active_in_snapshot"
    ]
    lines = []
    if keys := [f"[{key}]" for key in preferred[:3] if key not in required]:
        lines.append("Khi giải thích khái niệm, ghi mã học liệu ngay sau ý tương ứng " + ", ".join(keys) + ".")
    if laws:
        lines.append("Xem xét " + ", ".join(dict.fromkeys(laws)) + " và dẫn điều trực tiếp hỗ trợ từng kết luận.")
    if not lines:
        return ""
    return "\n" + " ".join(lines) + " Chỉ dẫn nguồn đã dùng, không gắn một điều luật cho ví dụ ngoài phạm vi của điều đó."


def study_repair_reminder(sources, required):
    """Keep the exact required study labels alongside the statutory whitelist."""
    labels = list(dict.fromkeys(
        f"[{doc.doc_id}]" for doc in sources
        if doc.doc_type == "textbook" and doc.doc_id in required and doc.content.strip()
        and _AUTHORED_STUDY_ID.fullmatch(doc.doc_id)
    ))
    if not labels:
        return ""
    return "\nDùng học liệu đã cấp. Đặt nguyên mã " + ", ".join(labels) + " ngay sau ý được học liệu đó giải thích."


_EXAM_REPAIR_FOCUS = {
    "QHPL_STRUCTURE": (
        "Rà theo từng bên. Đề chưa xác lập tuổi, tình trạng thành niên, năng lực hành vi hoặc tư cách pháp nhân "
        "thì nêu điều kiện tương ứng mà chưa gán thuộc tính đó cho bên nào. "
        "Giữ đúng vai trò, chiều giao dịch, khách thể, quyền và nghĩa vụ đã có căn cứ."
    ),
    "VPPL_ELEMENTS": (
        "Tách bốn mặt cấu thành. Trong mặt chủ quan, viết riêng lý trí (chủ thể biết gì) và "
        "ý chí (chủ thể chủ động làm gì). Phân biệt ý chí với hành vi và thái độ đối với hậu quả. "
        "Chỉ kết luận mong muốn hoặc chấp nhận hậu quả khi đề cho đủ dữ kiện."
    ),
}


def _exam_study_sources(sources, required):
    """Remind the model of required and available study IDs in the packed evidence."""
    strict = []
    available = []
    for doc in sources:
        if doc.doc_type != "textbook" or not doc.content.strip() or not _STUDY_ID.fullmatch(doc.doc_id):
            continue
        if doc.doc_id in required:
            strict.append(f"[{doc.doc_id}]")
        else:
            available.append(f"[{doc.doc_id}]")
    reminder = ""
    if strict:
        reminder += " Dùng đúng mã học liệu bắt buộc " + ", ".join(dict.fromkeys(strict)) + "."
    if available:
        reminder += " Khi dùng học liệu khác, dẫn mã trong " + ", ".join(dict.fromkeys(available)) + "."
    return reminder


# F-LEARNING puts authored explanatory prose and the activity prompt in
# separate fields. Its catalog join adds a standalone "Ví dụ" heading.
_EXERCISE_DIRECTIVE = re.compile(
    r"^(?:thử |trước khi .{1,90} )?(?:"
    r"phân tích|phân biệt|phân loại|giải thích|xác định|xác minh|đối chiếu|kiểm tra|"
    r"chỉ ra|nêu|tìm|đọc|ghi|lập|vẽ|nối|chọn|tách|xếp|gắn|xét|liên hệ|"
    r"đề xuất|điền|đánh dấu|dùng|xem|cộng số)\b"
)
_EXERCISE_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_PRACTICE_REQUEST = re.compile(
    r"\b(?:(?:tao|cho|soan|tao ra|ra) (?:\w+ ){0,4}(?:bai tap|bo cau hoi|de luyen|de on)"
    r"|tu (?:luyen|kiem tra) (?:bang|voi))\b"
)
_EXERCISE_REPAIR = (
    "Thay câu giao bài của học liệu bằng phân tích đã hoàn thành. "
    "Sau mỗi ví dụ, nêu chủ thể, việc làm và chi tiết cho thấy ví dụ minh họa đúng ý đang giải thích."
)


def study_examples_for_writer(mode, question, sources):
    """Project authored examples for a direct answer, preserving other retrieved text."""
    if mode not in {"GENERAL_THEORY", "FREE_CHAT"}:
        return sources, {}
    query = normalize_for_search(question)
    if _practice_key(query) or _PRACTICE_REQUEST.search(query):
        return sources, {}
    projected, removed = [], {}
    for doc in sources:
        projected_doc = doc
        if (doc.doc_type == "textbook" and doc.content and doc.source_doc == "F-LEARNING"
                and doc.verification_status == "authored" and _AUTHORED_STUDY_ID.fullmatch(doc.doc_id)):
            lesson, separator, example = doc.content.rpartition("\nVí dụ\n")
            if separator and lesson.strip():
                sentences = _EXERCISE_SENTENCE.split(example.strip())
                kept, directives = [], []
                for sentence in filter(None, sentences):
                    words = " ".join(normalize_nfc(sentence).casefold().split())
                    conditional = words.startswith(("nếu ", "khi ", "muốn ", "trước khi "))
                    if (_EXERCISE_DIRECTIVE.match(words) or words.startswith(("hãy ", "vui lòng "))
                            or (conditional and " hãy " in words)):
                        directives.append(sentence)
                    else:
                        kept.append(sentence)
                if directives:
                    content = lesson + (separator + " ".join(kept) if kept else "")
                    projected_doc = doc.model_copy(update={"content": content})
                    removed[doc.doc_id] = tuple(directives)
        projected.append(projected_doc)
    return projected, removed


def copied_study_exercise(text, question, packed_sources, removed):
    """Flag a copied activity prompt from the packed authored sources only."""
    answer = " " + normalize_for_search(text) + " "
    query = " " + normalize_for_search(question) + " "
    for doc in packed_sources:
        for directive in removed.get(doc.doc_id, ()):
            exact = " " + normalize_for_search(directive) + " "
            if len(exact.split()) >= 5 and exact in answer and exact not in query:
                return _EXERCISE_REPAIR
    return None


def study_exercise_guidance(packed_sources, removed):
    if any(doc.doc_id in removed for doc in packed_sources):
        return (
            "\nVí dụ trong học liệu chỉ là dữ kiện minh họa. Tự trình bày phần phân tích còn thiếu và "
            "nêu chi tiết của tình huống gắn với đúng khái niệm. Giữ nguyên tình huống người học đã cho. "
        )
    return ""


def study_only(mode, sources):
    """A cross-reference in a lesson is not a supplied statutory passage."""
    return (
        mode in {"GENERAL_THEORY", "FREE_CHAT"}
        and any(doc.doc_type == "textbook" and doc.content.strip() for doc in sources)
        and not any(doc.doc_type == "article" and doc.article_number and doc.content.strip() for doc in sources)
    )


# Cite the textbook as an academic source. Only hide simple references to
# a separate legal document, leaving any wording or quotation intact.
_STUDY_PROVISION = re.compile(
    r"\b(?:(?:điểm|diem)\s+[a-zđ]\s+)?(?:(?:khoản|khoan)\s+\d+[a-z]?\s+)?"
    r"(?:điều|dieu)\s+\d+[a-z]?\b",
    flags=re.IGNORECASE,
)
_STUDY_ANNOTATION = re.compile(r"\(([^()\n]+)\)")
_STUDY_SOURCE_LINE = re.compile(r"^\s*(?:căn cứ pháp lý|can cu phap ly)\s*:\s*", re.IGNORECASE)
_STUDY_READ_MORE = re.compile(r"^\s*(?:đọc thêm|xem thêm)\s+", re.IGNORECASE)
_STUDY_ARTICLES = re.compile(r"(?:(?:điều|dieu)\s+\d+[a-z]?\s*(?:[,;]\s*|$))+", re.IGNORECASE)
_STUDY_LAW_NAMES = "|".join(map(re.escape, sorted(
    {name for names in LAW_ALIAS_MAP.values() for name in names}, key=lambda name: (-len(name), name),
)))
_STUDY_LAW_TITLE = re.compile(rf"(?:(?:cua|theo) )?(?:{_STUDY_LAW_NAMES})(?: (?:nam )?\d{{4}})?")


def _study_text_for_model(content: str) -> str:
    def project_annotation(match):
        annotation = match[1]
        provision = _STUDY_PROVISION.search(annotation)
        if provision is None:
            return match[0]
        source = annotation[provision.end():]
        if any(char in source for char in ('"', '“', '”', ':')):
            return match[0]
        tail = normalize_for_search(source)
        if tail and _STUDY_LAW_TITLE.fullmatch(tail) is None:
            return match[0]
        return f"({annotation[:provision.start()]}quy định được học liệu dẫn chiếu)"

    projected_lines = []
    for line in content.split('\n'):
        label = _STUDY_SOURCE_LINE.match(line)
        if label is not None:
            # Bibliography lines may give a primary-law cross-reference
            # followed by the title and page range of the textbook itself.
            parts = re.split(r"[,;]\s*(?=giáo trình\b)", line[label.end():], maxsplit=1,
                             flags=re.IGNORECASE)
            title, _, provisions = parts[0].partition("(")
            if (_STUDY_LAW_TITLE.fullmatch(normalize_for_search(title))
                    and provisions.endswith(")")
                    and _STUDY_ARTICLES.fullmatch(provisions[:-1].strip())):
                projected_lines.append(f"Học liệu tham khảo: {parts[1]}" if len(parts) == 2 else
                                       "Học liệu có dẫn chiếu văn bản pháp luật.")
                continue
        read_more = _STUDY_READ_MORE.match(line)
        if read_more is not None:
            reference = line[read_more.end():]
            provision = _STUDY_PROVISION.match(reference)
            if provision and _STUDY_LAW_TITLE.fullmatch(normalize_for_search(reference[provision.end():])):
                projected_lines.append("Học liệu có mục đọc thêm về văn bản pháp luật.")
                continue
        projected_lines.append(_STUDY_ANNOTATION.sub(project_annotation, line))
    return "\n".join(projected_lines)


def study_context_for_model(mode, documents, academic_citations):
    """Hide incidental statutory pointers from study-only model prompts."""
    if study_only(mode, documents):
        documents = [
            doc.model_copy(update={"content": _study_text_for_model(doc.content)})
            if doc.doc_type == "textbook" else doc
            for doc in documents
        ]
    return format_unified_context(documents, academic_citations)


def _comparison_example_guidance(question: str, query: str) -> str:
    """Keep classroom illustrations distinct from findings of legal liability."""
    if not ("phap luat" in query and "dao duc" in query and _asks_for_example(query)):
        return ""
    parsed = parse_legal_query(question)
    if parsed.citations or parsed.mentioned_laws or parsed.out_of_corpus_law_mentioned:
        return ""
    return (
        "So sánh từng tiêu chí đề hỏi. Khi so sánh phạm vi, chỉ ra phần giao thoa và điểm khác nhau. "
        "Trong ví dụ, tách đánh giá đạo đức khỏi nghĩa vụ pháp lý. Nếu chưa đủ dữ kiện về nghĩa vụ "
        "và căn cứ áp dụng, nêu điều còn thiếu trước khi kết luận có hay không có vi phạm. "
        "Phân biệt quan điểm của từng học thuyết với kết luận chung."
    )


def study_repair_from_evidence(*, mode, question, draft, issue, allowed_titles, sources, required,
                               removed_exercises=None, invalid_reference=False):
    """Restart from the packed material when the draft misuses a study source."""
    if mode not in {"GENERAL_THEORY", "FREE_CHAT"}:
        return ""
    attribution = academic_attribution_issue(draft, sources)
    labels = study_reference_issue(draft, sources, required)
    copied = copied_study_exercise(draft, question, sources, removed_exercises) if removed_exercises else None
    unsupported_law = invalid_reference and study_only(mode, sources)
    query = _example_query(question)
    shared = _needs_shared_example(query)
    relation_hint = relation_guidance(question)
    example_issue = _study_example_issue(question, draft)
    rubric = rubric_issue(
        mode, draft, question=question,
        evidence_text="\n".join(doc.content or "" for doc in sources),
    )
    rebuild_example = bool(rubric and (
        _asks_for_example(query) or _needs_separate_examples(query) or relation_hint
    ))
    if not (attribution or labels or copied or unsupported_law or shared or example_issue or rebuild_example):
        return ""

    method_hint = (
        relation_hint or (edition_guidance(question) if unsupported_law else "")
    )
    feedback = " ".join(dict.fromkeys(filter(None, (
        issue, attribution, labels, rubric, example_issue, copied, method_hint, _SHARED_HINT if shared else None,
        _comparison_example_guidance(question, query),
    ))))
    if relation_hint and study_only(mode, sources):
        feedback += (
            " Không nêu tên văn bản hay viện dẫn số điều, dù số điều xuất hiện trong đoạn học liệu. "
            "Minh họa bằng cơ quan giả định, nêu việc được giao và giới hạn của thẩm quyền đó."
        )
    references = _exam_study_sources(sources, required)
    if references:
        references += (
            " Chép nguyên từng mã trong ngoặc vuông sau ý được hỗ trợ. "
            "Không ghép mã, thêm hậu tố hoặc tự đặt tên giáo trình."
        )
    else:
        references = " Không ghi tên hoặc mã học liệu khi chưa có mã hợp lệ."
    law_scope = (
        f" Chỉ xem xét các điều luật đã cấp và trực tiếp liên quan trong danh sách sau. {allowed_titles}."
        if any(doc.doc_type == "article" and doc.article_number and doc.content.strip() for doc in sources)
        else " Không dẫn điều luật khi chỉ có học liệu."
    )
    return (
        "Viết lại từ cau_hoi và các đoạn trích trong tin đầu. Giải thích từng ý theo đúng yêu cầu, "
        "ghi rõ giả định trong ví dụ. "
        + ("Giữ đúng người, hành vi và dữ kiện minh họa đã nêu trong đề. " if rebuild_example else "")
        + feedback + law_scope + references
        + " Chỉ trả lời bài giải."
    )


def partial_law_retry(mode, report, allowed_titles):
    """Rebuild a mixed statutory answer without copying unverified details."""
    if mode not in {"FREE_CHAT", "TRUE_FALSE"}:
        return ""
    citations = report.get("citations", ())
    if not any(ref.get("verified") for ref in citations):
        return ""
    reasons = {ref.get("reason") for ref in citations if not ref.get("verified")}
    hints = []
    if "OUTSIDE_CONTEXT" in reasons:
        hints.append("Có dẫn chiếu nằm ngoài đoạn nguồn đã cấp. Bỏ nhận định không được nguồn hỗ trợ.")
    if reasons & {"MISSING_IN_CORPUS", "MISSING_POINT_IN_CORPUS"}:
        hints.append("Có dẫn chiếu chưa xác minh được. Không tự đặt số khoản hoặc điểm cho đoạn không đánh số.")
    if not hints:
        return ""
    if mode == "TRUE_FALSE":
        hints.append("Ghi Đúng hoặc Sai ở dòng đầu, giải thích nhất quán với kết luận và nêu phản ví dụ khi phù hợp.")
    return (
        "Viết lại từ câu hỏi và căn cứ trong tin đầu. " + " ".join(hints)
        + " Giữ nguyên dữ kiện, trả lời từng ý và đưa ví dụ nếu đề yêu cầu. "
        "Chỉ dẫn điều, khoản, điểm trực tiếp hỗ trợ mỗi kết luận. Nếu thiếu căn cứ, nêu rõ giới hạn. "
        f"Các điều có trong ngữ cảnh gồm {allowed_titles}."
    )


def exam_repair_from_evidence(mode, *, issue, citation_issue, allowed_titles, sources=(), required=()):
    """Direct the single V3 retry from verified inputs, without a rejected draft."""
    focus = _EXAM_REPAIR_FOCUS[mode]
    feedback = f" Điểm cần sửa. {issue}" if issue else ""
    citations = " Rà lại các dẫn chiếu thiếu hoặc không được đoạn trích hỗ trợ." if citation_issue else ""
    return (
        "Soạn lại toàn bộ lời giải từ cau_hoi, du_kien_doi_chieu, ket_qua_bo_giai "
        "và các đoạn trích trong tin đầu. " + focus + feedback + citations
        + f" Không viện dẫn ngoài danh sách: {allowed_titles}. Nếu thiếu căn cứ, "
        "nêu rõ phần chưa thể khẳng định. Dẫn đúng khoản, điểm được trích "
        "sau mệnh đề mà đoạn nguồn hỗ trợ. Chỉ trả lời giải đã sửa."
        + _exam_study_sources(sources, required)
    )


def check_passages(text, citations, sources):
    """A verified article ID alone cannot establish that a cited point was supplied."""
    docs = {doc.doc_id: doc for doc in sources if doc.doc_type == "article"}
    points = cited_points(parse_legal_query(text))
    for ref in citations:
        if not ref.get("verified") or ref.get("clause_number") is None:
            continue
        doc = docs.get(ref["article_id"])
        if not doc:
            return "Chỉ dùng các điều luật đã cung cấp."
        clause = ref["clause_number"]
        markers = set()
        for law in (ref["law_code"], None):
            markers.update(points.get((law, ref["article_number"], clause), ()))
        passages = (doc.content, doc.comparison_content)
        for point in markers or (None,):
            if not any(_verbatim_excerpt(content, clause, point) for content in passages if content):
                return "Chỉ dẫn khoản, điểm xuất hiện trong đoạn trích đã cung cấp."
    return None


_RELEVANCE_STOPWORDS = frozenset(map(normalize_for_search, VIETNAMESE_LEGAL_STOPWORDS)) | {
    "day", "em", "lai", "minh", "them", "tiep", "toi", "vi", "xin",
}
_GENERAL_STUDY_PHRASES = re.compile(
    r"\b(?:cau hoi|loi giai|tra loi|giai bai|noi dung|thong tin|tai lieu|bai hoc|"
    r"vi du|minh hoa|chang han|don cu|khai niem|tham khao|huong dan|tim hieu|"
    r"xem lai|doc lai|tu doc|giai thich|phan tich|trinh bay|so sanh|phan biet|"
    r"phap luat|quy dinh)\b"
)


def _topic_phrases(text):
    """Find local pairs that can indicate a topic beyond the wording of the exercise."""
    pairs = set()
    for sentence in re.split(r"[.!?;:\n]+", text):
        for segment in _GENERAL_STUDY_PHRASES.split(normalize_for_search(sentence)):
            words = segment.split()
            pairs.update((a, b) for a, b in zip(words, words[1:])
                         if a not in _RELEVANCE_STOPWORDS and b not in _RELEVANCE_STOPWORDS)
    return pairs


_EXAMPLE = r"(?:vi du|minh hoa|chang han|don cu|vd)"
_REQUEST_EXAMPLE = re.compile(
    r"\b(?:(?:cho|lay|neu|kem|mot|hai|dua ra|bang|co|va) " + _EXAMPLE + r"|minh hoa bang)\b"
)
_OMIT_EXAMPLE = re.compile(
    r"\b(?:khong|dung|khoi) (?:can |phai )?(?:cho |lay |neu |co |dua ra |su dung |dung )?(?:cung )?(?:mot |hai |1 )?" + _EXAMPLE + r"\b"
)


_EXAMPLE_PER_SIDE = re.compile(
    r"\b(?:vi du cho (?:moi|tung) (?:mat|ben)|(?:moi|tung) (?:mat|ben) (?:mot |1 )?vi du)\b"
)
_SIDE_HINT = (
    "Nêu hai ví dụ riêng, mỗi mặt một tình huống cụ thể. "
    "Ghi Ví dụ 1 và Ví dụ 2, giải thích vì sao từng ví dụ minh họa mặt tương ứng."
)


_SHARED_EXAMPLE = re.compile(
    r"\b(?:(?:lay|dung|chon|cho|neu|bang|trong|qua) cung (?:mot|1) (?:vi du|tinh huong|truong hop)"
    r"|cung (?:mot|1) (?:vi du|tinh huong|truong hop|tinh tiet) .{0,90}\bvua\b.{1,100}\bvua\b"
    r"|(?:mot|1) vi du (?:chung|.{0,70}?(?:cung xuat hien|dong thoi|ca hai))"
    r"|(?:ca )?hai (?:dau hieu|mat|thuoc tinh|y) (?:trong|qua|bang) (?:mot|1) vi du)\b"
)
_SHARED_HINT = (
    "Dùng cùng một tình huống cho các ý. Giữ tình huống của đề, hoặc nêu rõ giả định nếu đề chưa cho. "
    "Kể ví dụ một lần. Với từng ý, chỉ ra chi tiết cụ thể trong ví dụ và giải thích vì sao chi tiết đó "
    "minh họa ý đang xét. Không lặp lại một cách giải thích cho hai ý khác nhau."
)


def _needs_shared_example(query):
    return (_SHARED_EXAMPLE.search(query) and not _OMIT_EXAMPLE.search(query)
            and not re.search(r"\b(?:khong|dung|khoi) (?:can )?(?:lay |su dung )?cung (?:mot|1)\b", query)
            and not _needs_separate_examples(query))


def _shared_example_issue(text, norm):
    # A generic label cannot establish correctness. Reject clear changes
    # of scene or repeated explanations, not the absence of a numbered list.
    if re.search(r"\b(?:vi du|tinh huong) (?:khac|thu hai)\b", norm):
        return _SHARED_HINT
    marker = re.search(r"\b(?:vi du|vd|chang han|don cu|gia su|gia dinh|hinh dung|minh hoa)\b", norm)
    if marker:
        if len(set(norm[marker.end():].split())) < 4:
            return _SHARED_HINT
        sentences = set()
        for sentence in re.split(r"[.!?\n]+", text):
            phrase = normalize_for_search(sentence)
            # Repeated fragments after an illustration label are also
            # duplicates when one copy lacks that label.
            forms = {phrase}
            if match := re.match(r"(?:vi du|chang han|don cu) (.+)", phrase):
                forms.add(match[1])
            for form in forms:
                if len(form.split()) >= 9 and form in sentences:
                    return _SHARED_HINT
            sentences.update(forms)
    elif not re.search(r"\b(?:neu tren|trong de|tren day|tinh huong|truong hop|du kien)\b", norm):
        return _SHARED_HINT
    return None


def _example_query(question):
    # Folding accents first makes "dùng" and "đừng" indistinguishable.
    words = normalize_nfc(question).casefold()
    words = re.sub(r"\bdùng\b", "lấy", words)
    return normalize_for_search(words)


def _needs_separate_examples(query):
    return _EXAMPLE_PER_SIDE.search(query) and not _OMIT_EXAMPLE.search(query)


def _has_two_examples(text):
    # Preserve list punctuation so an article or a quantity cannot start another example.
    labeled = re.sub(r"(?m)(?:^|(?<=:)|(?<=;))[ \t]*[-*]?[ \t]*\(?[12][.)]\s+", " ví dụ ", text)
    parts = re.split(
        r"\b(?:vi du|minh hoa|chang han|don cu|vd|gia su|tinh huong gia dinh)\b",
        normalize_for_search(labeled),
    )
    if not re.search(r"\b(?:vi du|minh hoa|chang han|don cu|vd|gia su|tinh huong gia dinh)\b",
                     normalize_for_search(text)):
        return False
    examples = {re.sub(r"^(?:1|2|thu nhat|thu hai) ", "", part.strip()) for part in parts[1:]}
    return sum(len(set(item.split())) >= 4 for item in examples) >= 2


def _asks_for_example(query):
    return _REQUEST_EXAMPLE.search(query) and not _OMIT_EXAMPLE.search(query)


def _practice_key(query):
    """A self-test with the key at the end, without a request for legal analysis."""
    return (
        re.search(r"\b(?:tu luyen|tu kiem|tu thu|bai tap|luyen tap)\b", query)
        and re.search(r"\b(?:dap an|loi giai) (?:o |de |dat )?(?:phan )?cuoi\b", query)
        and "thuc hien phap luat" in query
        and not re.search(r"\b(?:dieu \d+|can cu|vien dan|trich dan|theo luat)\b", query)
    )


def _practice_issue(norm):
    key = re.search(r"\b(?:dap an|loi giai|goi y tra loi)\b", norm)
    if not key or len(norm[:key.start()].split()) < 8 or len(norm[key.end():].split()) < 2:
        return "Trình bày các tình huống tự luyện trước rồi ghi đáp án riêng ở cuối."
    if re.search(r"\bdieu \d+\b", norm):
        return "Dùng học liệu về các hình thức thực hiện pháp luật và hành vi giả định, bỏ dẫn điều luật."
    return None


_STUDY_CHECKS = (
    (deposit_guidance, deposit_issue),
    (fault_guidance, fault_issue),
    (norm_guidance, norm_issue),
)


def _study_example_issue(question: str, text: str) -> str:
    return " ".join(problem for _, check in _STUDY_CHECKS if (problem := check(question, text)))


def study_guidance(mode, question, as_of):
    """The lookup snapshot is not an event supplied in a classroom exercise."""
    if mode in {"GENERAL_THEORY", "FREE_CHAT"}:
        lessons = [hint for guide, _ in _STUDY_CHECKS if (hint := guide(question))]
        query = _example_query(question)
        if comparison := _comparison_example_guidance(question, query):
            lessons.append(comparison)
            if _needs_separate_examples(query):
                lessons.append(_SIDE_HINT)
            elif _needs_shared_example(query):
                lessons.append(_SHARED_HINT)
            else:
                lessons.append("Dành đoạn Ví dụ cho đúng tình huống đề cho. Nếu tự đặt tình huống, ghi rõ giả định.")
        if hint := edition_guidance(question) or relation_guidance(question):
            lessons.append(hint)
        if lessons:
            hint = " ".join(lessons)
            return "\n" + hint + " "
        if _practice_key(normalize_for_search(question)):
            return (
                "\nDùng học liệu về các hình thức thực hiện pháp luật. Viết tình huống giả định "
                "đánh số trước, không tiết lộ tên hình thức. Ghi mục Đáp án riêng ở cuối theo "
                "cùng số thứ tự. Không viện điều luật cho tình huống giả định. "
            )
        if _needs_separate_examples(query):
            return "\n" + _SIDE_HINT + " "
        if _needs_shared_example(query):
            return "\n" + _SHARED_HINT + " "
        if _asks_for_example(query):
            return (
                f"\nĐối chiếu quy định áp dụng ngày {as_of.isoformat()}. "
                "Dành đoạn Ví dụ để minh họa cụ thể. Dùng đúng tình huống đề cho, "
                "nếu không có thì ghi rõ giả định. "
            )
    return f"\nĐối chiếu quy định áp dụng ngày {as_of.isoformat()}. "


def _open_answer_issue(mode, text, norm, question, evidence_text):
    """Minimum relevance and requested examples. Phrase overlap cannot verify a claim."""
    query = normalize_for_search(question)
    words = norm.split()
    length, distinct = (8, 6) if mode == "GENERAL_THEORY" else (4, 4)
    if len(words) < length or len(set(words)) < distinct or norm == query:
        return "Trả lời trực tiếp yêu cầu học tập bằng một diễn giải cụ thể."

    if edition_tutorial(question):
        # The actual checklist establishes relevance even if the student asked
        # about a circular and the explanation uses the general term văn bản.
        if issue := edition_issue(norm, text=text):
            return issue
    else:
        content = _topic_phrases(text)
        if not content.intersection(_topic_phrases(question)) and not content.intersection(
            _topic_phrases(evidence_text)
        ):
            return "Dùng thuật ngữ riêng của đề hoặc căn cứ đã cấp và giải thích ý nghĩa."

    if relation_guidance(question):
        return relation_issue(question, text) or None
    if _practice_key(query):
        return _practice_issue(norm)
    query = _example_query(question)
    if _needs_separate_examples(query):
        return None if _has_two_examples(text) else _SIDE_HINT
    if _needs_shared_example(query):
        return _shared_example_issue(text, norm)
    if _asks_for_example(query):
        marker = re.search(r"\b(?:" + _EXAMPLE + r"|gia su|gia dinh rang|tinh huong gia dinh)\b", norm)
        if not marker and has_delivery_scenario(question, text):
            return None
        if not marker or len(set(norm[marker.end():].split())) < 4:
            return "Bổ sung một ví dụ cụ thể minh họa đúng khái niệm."

    return None


class AnswerRepetition:
    """Detect consecutive copies of a long sentence across visible stream chunks."""

    def __init__(self):
        self._parts = []
        self._previous = ""
        self._count = 0

    def feed(self, text: str) -> bool:
        start = 0
        for boundary in re.finditer(r"[.!?\n]", text):
            self._parts.append(text[start:boundary.start()])
            start = boundary.end()
            sentence = " ".join("".join(self._parts).split())
            self._parts.clear()
            if not sentence:
                continue
            self._count = self._count + 1 if sentence == self._previous else 1
            self._previous = sentence
            if self._count >= 4 and len(sentence) >= 32 and len(sentence.split()) >= 6:
                return True
        if start < len(text):
            self._parts.append(text[start:])
        return False


def rubric_issue(mode, text, *, question="", evidence_text=""):
    """Minimum checks independent of whether a reference solver was available."""
    if mode == "QPPL_STRUCTURE":
        return qppl_barem_issue(text)
    norm = normalize_for_search(text)
    if mode in {"GENERAL_THEORY", "FREE_CHAT"}:
        return (_study_example_issue(question, text)
                or _open_answer_issue(mode, text, norm, question, evidence_text))
    terms = {
        "QHPL_STRUCTURE": ("chủ thể", "khách thể", "quyền", "nghĩa vụ"),
        "VPPL_ELEMENTS": ("khách quan", "chủ quan", "chủ thể", "khách thể"),
        "CRIMINAL_AGE": ("Điều 9", "Điều 12"),
    }
    missing = [term for term in terms.get(mode, ()) if normalize_for_search(term) not in norm]
    if mode == "VPPL_ELEMENTS":
        from VietLawAssist_Cloud_V2.backend.model_review import VPPL_FAULT_REPAIR_GUIDANCE, missing_vppl_fault_items
        if missing_fault := missing_vppl_fault_items(text):
            items = ", ".join([*missing, *missing_fault])
            return f"Cần phân tích rõ {items}. {VPPL_FAULT_REPAIR_GUIDANCE}"
    if missing:
        return "Cần phân tích rõ " + ", ".join(missing) + "."
    if mode == "TRUE_FALSE":
        if issue := tf_verdict_issue(text)[0]:
            return issue
        if "vi du" not in norm:
            return "Nêu Đúng hoặc Sai ngay dòng đầu và đưa ví dụ hoặc phản ví dụ."
    return None


def _public_error(exc):
    if isinstance(exc, ReplayError):
        return {"code": exc.code, "message": str(exc), "retryable": exc.status_code in (429, 503)}
    return {"code": "chat_interrupted", "message": "Không thể hoàn tất lượt này. Hãy kiểm tra lịch sử.", "retryable": False}


async def dispatch(app, req, request, run, sse, active, heartbeat):
    """One SQLite database per account. The gateway selects the app before dispatch."""
    request_id = req.request_id or str(uuid.uuid4())
    session = (req.session_id or "").strip() or "sess_" + hashlib.sha256(request_id.encode()).hexdigest()
    if not req.query.strip():
        raise HTTPException(422, "Vui lòng nhập câu hỏi.")
    req = req.model_copy(update={"session_id": session, "request_id": request_id})
    trace = ChatTrace(request_id, app.state.settings.request_timeout_sec)
    if req.inheritance_case_action != "continue":
        from .exam_plan import plan_exam
        trace.exam = plan_exam(req.query)
        if trace.exam and len(trace.exam.parts) > 32:
            raise HTTPException(422, "Hãy chia đề thành từng nhóm tối đa 32 ý để bảo đảm đủ chỗ cho lời giải.")
    stamp = req.model_dump(mode="json", exclude={"messages", "stream"})
    stamp["account"] = request.scope.get("vietlaw.account_namespace")

    async def produce():
        active[session] += 1
        try:
            trace.advance("interpretation")
            payload, error = await run(req, None, request, trace)
            payload["request_id"] = request_id
            return ReplayResult(payload, error)
        finally:
            trace.advance(None)
            active[session] -= 1
            if not active[session]:
                del active[session]

    try:
        ticket = await app.state.chat_replay.start(
            request_id, session, request_fingerprint(stamp), produce,
            persist_claim=request.scope.get("vietlaw.persist_replay_claim"),
            persist_result=request.scope.get("vietlaw.persist_replay_result"),
        )
        if not req.stream:
            result = await ticket.result()
            if result.error:
                return JSONResponse(status_code=503, content={
                    **result.payload, "error": result.error, "detail": result.error["message"],
                })
            return result.payload
    except ReplayError as exc:
        return JSONResponse(status_code=exc.status_code, content={**_public_error(exc), "detail": str(exc)})

    async def progress():
        if ticket.replayed:
            trace.advance("replay")
        subscriber = asyncio.create_task(ticket.result())
        event = None
        try:
            while not subscriber.done():
                event = asyncio.create_task(trace.queue.get())
                done, _ = await asyncio.wait({subscriber, event}, timeout=heartbeat,
                                             return_when=asyncio.FIRST_COMPLETED)
                if event in done:
                    yield sse(event.result())
                else:
                    event.cancel()
                    await asyncio.gather(event, return_exceptions=True)
                if not done:
                    yield ": pending\n\n"
            while not trace.queue.empty():
                yield sse(trace.queue.get_nowait())
            result = subscriber.result()
            payload = result.payload
            yield sse({"type": "provenance", "data": payload["provenance"]})
            if payload.get("symbolic_anchor"):
                yield sse({"type": "symbolic_anchor", **payload["symbolic_anchor"]})
            if result.error:
                yield sse(result.error)
            yield sse({"type": "answer", "content": payload["answer"]})
            yield sse({"type": "telemetry", "data": payload["telemetry"]})
        except (ReplayError, HTTPException) as exc:
            yield sse({"type": "error", **_public_error(exc)})
        finally:
            # Cancelling this subscriber never cancels the shielded producer.
            tasks = [t for t in (subscriber, event) if t is not None]
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        yield "data: [DONE]\n\n"

    return StreamingResponse(progress(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
