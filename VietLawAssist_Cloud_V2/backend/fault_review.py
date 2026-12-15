"""Check explicit teaching claims about actual foresight in unintentional fault."""
from collections.abc import Sequence
from datetime import date
import re

from VietLawAssist_Cloud_V2.backend.source_provenance import applicability
from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_MARKER, normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_FAULT = re.compile(r"\bvo y (?:(?:do|vi|boi) )?(cau tha|qua tu tin)\b")
_ARTICLE = re.compile(r"\bdieu 11\b")
_CLAUSE = re.compile(r"\bkhoan ([12])\b")
_MARKUP = re.compile(r"^\s*(?:#{1,6}\s*|[-+*]\s+|\d+[.)]\s+)+")
_HEADING = re.compile(rf"^(?:loi )?(?:{_FAULT.pattern})$")
_BREAK = re.compile(r"(?<=[.!?])\s+|;")
_CONTRAST = re.compile(r",\s+(?:còn|con|trong khi|ngược lại|nguoc lai)\s+", re.IGNORECASE)
_DEFINITION = re.compile(rf"^(?:loi )?{_FAULT.pattern} (?:la|khi)\b")
_ATTRIBUTED_LABEL = re.compile(rf"\b(?:la|thuoc(?: loai)?|mang) (?:loi )?{_FAULT.pattern}")
_FOREIGN_CRIMINAL_CODE = re.compile(r"\b(?:blhs ?|bo luat hinh su (?:nam )?)(?:19\d{2}|20(?!15)\d{2})\b")
_FORESIGHT = re.compile(r"\b(?:nhan thay truoc|thay truoc|luong truoc|du lieu truoc|biet truoc)\b")
_CONSEQUENCE = re.compile(
    r"\b(?:hau qua|rui ro|nguy co|su co|nguy hai|gay (?:hai|thiet hai|thuong tich))\b"
)
_PARENTHETICAL = re.compile(r"\([^()\r\n]*\)")
_CAUSAL_COMPLEMENT = re.compile(
    r"^(?:duoc )?rang (?:viec|hanh vi)\b(?:(?!\b(?:con|nguoc lai|trong khi)\b) [a-z0-9]+){1,32}"
    r" (?:co the |se )?(?:gay|dan den|lam phat sinh) (?:ra )?(?:hau qua|rui ro|nguy co|su co|thiet hai)\b"
)
_RISK_PLUS_BELIEF = re.compile(r"\bbiet (?:ro )?(?:rui ro|nguy co)\b.*\bnhung (?:van )?(?:tin|cho rang)\b")
_HYPOTHETICAL = re.compile(r"\b(?:(?:thi (?:do |day )?|do |day )la|thi thuoc)\b")
_UNCERTAIN = re.compile(
    r"\b(?:khong ro|chua ro|khong chac|chua xac dinh|chua du (?:du kien|can cu)|"
    r"khong du (?:du kien|can cu)|can xac dinh|lieu|hay khong|phu thuoc vao)\b"
)
_DENIAL = re.compile(r"\b(?:khong phai|khong he la|khong thuoc|khong the goi|khong the coi|khong the xep|khong nen goi|khong dung|dau phai)\b")
_REBUTTAL = re.compile(
    r"^(?:(?:nhan dinh|khang dinh|cach (?:goi|phan loai)|menh de)(?: nay| do| tren)?|do|day)"
    r" (?:la )?(?:sai|khong dung|khong chinh xac)\b"
)
_DUTY = re.compile(r"\b(?:phai|co the|can|nen|co kha nang|co dieu kien|co nghia vu)\s*$")
_NEGATIVE = re.compile(r"\b(?:khong|chua)(?: (?:he|thuc su|bao gio))?\s*$")
_MODAL_NEGATIVE = re.compile(r"\b(?:khong|chua) (?:the|du kha nang|co kha nang)\s*$")
_LABEL_CLAUSE = {"qua tu tin": "1", "cau tha": "2"}
_RULE = (
    "Phân biệt hai tình huống. Vô ý do cẩu thả là thực tế không thấy trước hậu quả "
    "dù phải và có thể thấy trước. Vô ý vì quá tự tin là đã thấy trước hậu quả "
    "nhưng tin hậu quả sẽ không xảy ra hoặc có thể ngăn ngừa. "
    "Chỉ phân loại khi tình huống cho đủ dữ kiện về lý trí và ý chí."
)


def _article_verified(evidence: Sequence[RetrievedDoc], as_of: date) -> bool:
    sources = {
        doc.content for doc in evidence
        if (doc.doc_id, doc.doc_type, doc.law_code, doc.article_number)
        == ("BLHS2015_D11", "article", "BLHS2015", 11)
        and applicability(doc, as_of) == "active_in_snapshot"
    }
    if len(sources) != 1:
        return False
    content = sources.pop()
    marks = list(CLAUSE_LINE_MARKER.finditer(content))
    if [mark[1] for mark in marks] != ["1", "2"] or re.search(r"…|\.{3}", content):
        return False
    first = normalize_for_search(content[marks[0].end():marks[1].start()])
    second = normalize_for_search(content[marks[1].end():])
    return (
        first.startswith("nguoi pham toi tuy thay truoc ")
        and "nhung cho rang hau qua do se khong xay ra hoac co the ngan ngua duoc" in first
        and second.startswith("nguoi pham toi khong thay truoc ")
        and "mac du phai thay truoc va co the thay truoc hau qua do" in second
    )


def _sentences(answer: str):
    heading = None
    in_code = False
    for raw in answer.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("```", "~~~")):
            in_code = not in_code
            continue
        if in_code or line.startswith(">"):
            continue
        clean = _MARKUP.sub("", line).strip().replace("**", "").replace("__", "")
        normalized = normalize_for_search(clean)
        if title := _HEADING.fullmatch(normalized):
            heading = title[1]
            continue
        # Carry a fault heading only to its own bullets, not a subsequent prose paragraph.
        if not line.startswith(("-", "*", "+")):
            heading = None
        for sentence in _BREAK.split(clean):
            yield sentence, heading


def _actual_foresight(part: str) -> set[bool]:
    claim = normalize_for_search(_PARENTHETICAL.sub(" ", part))
    if not _CONSEQUENCE.search(claim):
        return set()
    seen = set()
    for match in _FORESIGHT.finditer(claim):
        prefix = claim[:match.start()]
        if _DUTY.search(prefix) or _MODAL_NEGATIVE.search(prefix):
            continue
        tail = claim[match.end():].strip()
        near_consequence = _CONSEQUENCE.search(" ".join(tail.split()[:12]))
        if not near_consequence and not _CAUSAL_COMPLEMENT.match(tail):
            continue
        seen.add(not bool(_NEGATIVE.search(prefix)))
    risk = _RISK_PLUS_BELIEF.search(claim)
    if risk and not _NEGATIVE.search(claim[:risk.start()]):
        seen.add(True)
    return seen


def fault_teaching_issue(
    question: str, answer: str, evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    """Ask for repair only when the model makes an explicit contradictory teaching claim."""
    normalized = normalize_for_search(answer)
    if not _FAULT.search(normalized):
        return None
    topic = normalize_for_search(question)
    has_article_eleven = _ARTICLE.search(topic) or _ARTICLE.search(normalized)
    if has_article_eleven and any(_FOREIGN_CRIMINAL_CODE.search(text) for text in (topic, normalized)):
        return None
    cited = bool(has_article_eleven and any(
        ref.article_number == 11 and ref.law_code in (None, "BLHS2015")
        for text in (question, answer) for ref in parse_legal_query(text).citations
    ))
    if (cited or len(set(_FAULT.findall(topic))) != 2) and not _article_verified(evidence, as_of):
        return None

    sentences = list(_sentences(answer))
    for index, (original, heading) in enumerate(sentences):
        if (
            original.endswith("?") or re.search(r"""[“”‘’"'\x60]""", original)
            or (index + 1 < len(sentences) and _REBUTTAL.match(normalize_for_search(sentences[index + 1][0])))
        ):
            continue
        parts = _CONTRAST.split(original)
        for part in parts:
            claim = normalize_for_search(part)
            labels = set(_FAULT.findall(claim))
            if len(labels) > 1 or _DENIAL.search(claim) or _UNCERTAIN.search(claim):
                continue
            label = next(iter(labels), heading if len(parts) == 1 else None)
            if label is None or (claim.startswith("neu ") and not _HYPOTHETICAL.search(claim)):
                continue
            doctrinal_scope = cited and _ARTICLE.search(claim)
            article_refs = [
                ref for ref in parse_legal_query(part).citations
                if ref.article_number == 11 and ref.law_code in (None, "BLHS2015")
            ] if doctrinal_scope else []
            clauses = set(_CLAUSE.findall(claim)) if article_refs else set()
            if len(clauses) == 1 and _LABEL_CLAUSE[label] not in clauses:
                return f"Đối chiếu khoản {_LABEL_CLAUSE[label]} Điều 11 BLHS 2015. {_RULE}"
            lead = normalize_for_search(part.partition(":")[0])
            labeled_definition = ":" in part and bool(
                _HEADING.fullmatch(lead) or (doctrinal_scope and _FAULT.search(lead))
            )
            if labels and not (
                labeled_definition or _DEFINITION.search(claim) or _ATTRIBUTED_LABEL.search(claim)
            ):
                continue
            facts = _actual_foresight(part)
            if facts == ({True} if label == "cau tha" else {False}):
                return ("Đối chiếu Điều 11 BLHS 2015. " if cited else "") + _RULE
    return None
