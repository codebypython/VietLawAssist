"""Source provenance for the delivered answer, including bounded citation links."""
from datetime import date
import re

from VietLawAssist_Cloud_V2.backend.citation_points import cited_points
from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_MARKER, ClauseNumber, parse_clause_number
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.effective_text import VBQPPL_END


CAUTION = "Câu trả lời có thể chưa chính xác"
_OFFICIAL = "verified_official"
_POINT = re.compile(r"(?m)^[ \t]*([a-zđ])\)[ \t]+")
_SENTENCE = re.compile(r"(?<=[.!?。])(?<!\d\.)\s+")
_DOC_NUMBER = re.compile(r"\b\d{1,5}/\d{4}/[\wĐđ-]+\b")


def applicability(doc: RetrievedDoc, as_of: date) -> str:
    try:
        effective = date.fromisoformat(doc.effective_date or "")
    except ValueError:
        return "applicability_unverified"
    if effective > as_of:
        return "not_yet_effective"
    if (not doc.is_active or (
            doc.law_code == "VBQPPL2025" and (
                as_of >= VBQPPL_END or (doc.article_number in {54, 55, 57}
                    and effective == date(2025, 4, 1) and as_of >= date(2025, 7, 1))
            )
    )):
        return "historical_or_inactive"
    if doc.verification_status != _OFFICIAL or not doc.verification_source:
        return "applicability_unverified"
    return "active_in_snapshot"


def legal_fields(doc: RetrievedDoc, as_of: date) -> dict:
    number = _DOC_NUMBER.search(doc.source_doc or doc.law_name or "")
    return {
        "effective_date": doc.effective_date,
        "source_doc": doc.source_doc,
        "document_number": number[0] if number else None,
        "verification_source": doc.verification_source,
        "verification_status": doc.verification_status,
        "as_of_status": applicability(doc, as_of),
        **({"applicability_note": doc.applicability_note} if doc.applicability_note else {}),
        "is_active": doc.is_active,
    }


def _verbatim_excerpt(text: str, clause: ClauseNumber | None, point: str | None) -> str:
    if clause is None:
        return text.strip()
    markers = list(CLAUSE_LINE_MARKER.finditer(text))
    matches = [i for i, marker in enumerate(markers) if parse_clause_number(marker[1]) == clause]
    if len(matches) != 1:
        return ""
    index = matches[0]
    start = markers[index].start()
    end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
    passage = text[start:end].strip()
    if point is None:
        return passage
    points = list(_POINT.finditer(passage))
    matches = [i for i, marker in enumerate(points) if marker[1] == point]
    if len(matches) != 1:
        return ""
    index = matches[0]
    end = points[index + 1].start() if index + 1 < len(points) else len(passage)
    return passage[points[index].start():end].strip()


def claim_links(answer: str, citations: list[dict], docs: list[RetrievedDoc]) -> list[dict]:
    """Link text only when an audited reference matches the claim's own scope."""
    known = {doc.doc_id: doc for doc in docs if doc.doc_type == "article"}
    observed = {
        (c["article_id"], c.get("clause_number"))
        for c in citations if c.get("verified") and c.get("article_id") in known
    }
    if not observed:
        return []
    links = []
    seen = set()
    for line in answer.splitlines():
        for block in _SENTENCE.split(line):
            claim = re.sub(r"^\\s*(?:#{1,6}|[-*+|>])\\s+", "", block).strip()
            if not claim:
                continue
            parsed = parse_legal_query(claim)
            points = cited_points(parsed)
            for reference in parsed.citations:
                clause = reference.clause_number
                targets = [
                    known[doc_id] for doc_id, number in sorted(observed, key=lambda pair: (pair[0], str(pair[1] or "")))
                    if number == clause and known[doc_id].article_number == reference.article_number
                    and (reference.law_code is None or known[doc_id].law_code == reference.law_code)
                ]
                if len(targets) != 1:
                    continue
                doc = targets[0]
                key = (reference.law_code, reference.article_number, clause)
                for point in points.get(key, ()) or (None,):
                    quote = _verbatim_excerpt(doc.content, clause, point)
                    if not quote or (doc.doc_id, claim, clause, point) in seen:
                        continue
                    seen.add((doc.doc_id, claim, clause, point))
                    links.append({
                        "source_id": doc.doc_id,
                        "claim": claim,
                        "quote": quote,
                        **({"applicability_note": doc.applicability_note} if doc.applicability_note else {}),
                        "clause_number": clause,
                        "point": point,
                    })
                    if len(links) == 32:
                        return links
    return links


def review_warnings(
    *, outcome: str, source: str, source_ids: list[str], docs: list[RetrievedDoc], as_of: date,
    scope: str, guardrail: dict | None, missing_fields: list[str],
    calculation: str, verified_textbook: bool,
) -> list[str]:
    warnings = []
    if scope == "mixed":
        warnings.append("Chỉ xử lý phần thuộc phạm vi Pháp luật Đại cương. Phần còn lại nằm ngoài phạm vi.")
    if scope == "missing_context" or outcome == "clarification" or missing_fields:
        warnings.append("Cần làm rõ dữ kiện còn thiếu. Mỗi kết quả có điều kiện chỉ áp dụng khi giả định tương ứng đúng.")
    if calculation == "partial":
        warnings.append("Phép tính đã kiểm chứng chỉ bao gồm phần dữ kiện hoặc kịch bản đã nêu.")
    if outcome in {"fallback", "truncated", "empty", "error"}:
        reason = {
            "fallback": "Không xác minh được đầy đủ bản nháp hoặc căn cứ cho kết luận.",
            "truncated": "Mô hình chưa hoàn tất lời giải.",
            "empty": "Mô hình chưa trả lời được.",
            "error": "Lượt giải bài bị gián đoạn.",
        }[outcome]
        warnings.append(f"{CAUTION}. {reason} Hãy đối chiếu văn bản gốc trước khi sử dụng.")
    elif outcome == "answer" and (guardrail or {}).get("claim_entailment") == "CONTRADICTED":
        warnings.append(f"{CAUTION}. Kiểm chứng phát hiện mâu thuẫn. Hãy xem văn bản gốc và kiểm tra lại dữ kiện.")
    if source == "retrieval_abstain":
        warnings.append("Kho dữ liệu chưa đủ căn cứ để xác nhận kết luận của bài này.")
    if outcome == "answer" and source not in {"scope_greeting", "model_identity"}:
        selected = [doc for doc in docs if doc.doc_id in source_ids]
        if not selected and not verified_textbook:
            warnings.append(f"{CAUTION}. Chưa xác nhận được nguồn trực tiếp cho kết luận.")
        elif any(applicability(doc, as_of) != "active_in_snapshot" for doc in selected):
            warnings.append(f"{CAUTION}. Cần kiểm tra thời điểm áp dụng hoặc đối chiếu bản chính thức của nguồn được dẫn.")
        if source in {"llm", "llm_repaired"} and selected:
            warnings.append("Đã đối chiếu tham chiếu trong kho. Cần xem xét riêng cách áp dụng quy định vào tình huống.")
    return warnings
