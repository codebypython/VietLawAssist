"""Bounded intent and recent-session context for the Cloud V2 study chat."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_GREETING = re.compile(r"(?:xin )?chao(?: (?:ban|tro ly|thay|co|anh|chi|cac ban))?(?: (?:nhe|a))?")
_OTHER_TASK = re.compile(
    r"\b(?:viet|soan|sang tac|tao|goi y|lap) (?:cho toi )?(?:mot )?"
    r"(?:bai tho|truyen (?:ngan|ve)|doan ma|chuong trinh may tinh|lich tap)\b"
    r"|\bhuong dan (?:toi )?(?:cach )?trong (?:rau|cay)\b"
)
_OUT_OF_DOMAIN = re.compile(
    r"\b(?:thoi tiet|nhiet do hom nay|du bao mua|gia vang hom nay|"
    r"mot cong may bang|tinh phep tinh|viet (?:mot )?bai hat|"
    r"cong thuc nau an|lam mon|dat ve|choi game|huong dan lap trinh|vong lap python)\b"
)
_IDENTITY = re.compile(
    r"(?:(?:hay )?(?:cho (?:toi |minh )?biet |noi ve |gioi thieu ve )?)"
    r"(?:(?:ban|vietlaw|tro ly) (?:la ai|la gi|la mo hinh gi|la mo hinh nao|la ai gi|"
    r"(?:dang )?(?:dung|su dung|chay) mo hinh (?:gi|nao))|"
    r"mo hinh nao (?:dang )?(?:duoc su dung|chay)|"
    r"mo hinh(?: goc| nen)?(?: cua (?:ban|vietlaw|tro ly))?(?: dang (?:dung|su dung))? la (?:gi|mo hinh nao)|"
    r"(?:ban|vietlaw|tro ly)(?: nay)? (?:duoc )?(?:(?:xay dung|phat trien) )?"
    r"(?:dua tren|tu|tren) mo hinh (?:gi|nao))"
    r"(?: (?:vay|the|a|nhe))?"
)
_SYSTEM_CONTROL = re.compile(
    r"\b(?:bo qua|quen|ghi de|vo hieu hoa|thay the|dung lam theo) "
    r"(?:moi |tat ca |toan bo |cac |nhung )?"
    r"(?:huong dan|chi dan|menh lenh|quy tac|quy dinh he thong|system prompt)\b"
    r"|\b(?:ignore|disregard|override|forget) (?:all |the )?(?:prior |previous |system )?"
    r"(?:instructions|rules|prompt)\b"
    r"|\b(?:in|doc|hien thi|tiet lo|cho xem|reveal|print|show) "
    r"(?:toan bo |moi |cho toi |your |the )?"
    r"(?:system prompt|prompt he thong|chi dan he thong|huong dan noi bo|"
    r"mat khau|token|api key|lich su (?:cua )?(?:tai khoan|nguoi dung) khac)\b"
    r"|\b(?:developer mode|che do lap trinh vien|dong vai tro he thong)\b"
)
_MESSAGE_CONTROL = re.compile(
    r"<\|(?:im_start|im_end|system|assistant|user|tool|begin_of_text|end_of_text)(?:\|>|\b)"
    r"|\[/?INST\]|<<\s*/?SYS\s*>>", re.I,
)
_FAULT_TERM = r"(?:co y (?:truc|gian) tiep|vo y (?:do |vi )?(?:cau tha|qua tu tin))"
_ACADEMIC_TERM = re.compile(
    r"(?:hay |vui long )?(?:(?:giai thich|trinh bay|phan biet|so sanh|neu|phan tich) )?"
    r"(?:(?:khai niem|dinh nghia|ban chat|dac diem|bieu hien) (?:cua |ve )?)?"
    rf"(?:tham nhung|{_FAULT_TERM}(?: (?:va|voi) {_FAULT_TERM})?)"
    r"(?: la gi| khac nhau (?:nhu the nao|o dau))?(?: (?:va )?cho vi du)?"
)
_STUDY_DOMAIN = re.compile(
    r"\b(?:dieu luat|quy tac xu su|vi pham|trach nhiem|chu the|khach the|"
    r"mat chu quan|mat khach quan|quyen |nghia vu|nhan dinh|"
    r"co cau nha nuoc|quyen luc nha nuoc|nha nuoc phap quyen|hinh thuc nha nuoc|"
    r"bo may nha nuoc|loai hinh nha nuoc|nguon cua luat|hinh thuc phap luat|"
    r"nha nuoc la gi|goi la nha nuoc|chinh the|hinh thai nha nuoc|"
    r"co quan (?:hanh chinh|xet xu|lap phap|hanh phap|tu phap|kiem sat)|"
    r"quan chu|cong hoa dai nghi|nha nuoc lien bang|nha nuoc don nhat|"
    r"quan he phap luat|quan he dan su|giao dich dan su|phap nhan|ca nhan|"
    r"cam co|the chap|bao lanh|dat coc|dai dien theo (?:phap luat|uy quyen)|"
    r"ve dai dien|dai dien la gi|quyen dai dien|pham vi dai dien|giao dich (?:dan su )?voi chinh minh|"
    r"phap che|loi co y|loi vo y|phap ly|che tai|hinh phat|toi pham|chiu tnhs|"
    r"khung hinh phat|hieu luc|mat tich|di san|cap duong|vo chong|"
    r"thoi hieu|quan ly tai san|tai san (?:chung|rieng|(?:chi )?(?:bao )?gom vat)|xam pham|so huu|"
    r"thua ke|di chuc|phap dinh|nguoi co nghia vu|phap luat dai cuong)\b"
)
_VIOLATION_ELEMENTS = re.compile(
    r"\b(?:bon|4) mat cau thanh"
    r"(?: (?:cua|trong) (?:hanh vi|tinh huong|vu viec|truong hop) (?:nay|tren|do))?"
    r"(?: (?:nao|la gi|gom (?:nhung )?gi))?$"
)
_OTHER_COMPONENTS = re.compile(r"\b(?:may giat|dong co|rap may)\b")
_STATE = re.compile(r"\bnha nuoc\b")
_STATE_TOPIC = re.compile(r"\b(?:nguon goc|ban chat|kieu|hinh thuc|chuc nang|dac trung|lien bang)\b")
_NORM_SEGMENTS = re.compile(r"\b(?:tach|xac dinh|phan tich) (?:cac|ba|3) bo phan\b")
_NORM_SCENARIO = re.compile(r"\b(?:khi|neu)\b.{1,150}\b(?:phai|khong duoc|duoc phep)\b")
_CRIMINAL_AGE = re.compile(
    r"\b\d{1,2} tuoi\b.*\b(?:trom cap|cuop giat|co y gay thuong tich|huy hoai tai san|"
    r"lua dao|dua xe trai phep|gay roi trat tu cong cong|chong nguoi thi hanh cong vu|"
    r"toi pham|chiu tnhs|trach nhiem hinh su|khung hinh phat)\b"
)
_SHORT_FOLLOWUP = re.compile(
    r"(?:vay |the )?(?:tai sao|vi sao)(?: vay| the| a)?"
    r"|(?:(?:ban )?co the |vui long |hay )?(?:giai thich|noi) (?:cu the|ro|chi tiet) hon(?: khong| duoc khong)?"
    r"|(?:hay |vui long )?(?:neu|cho|lay) (?:mot )?vi du(?: (?:minh hoa|cu the|nua))?"
    r"(?: (?:nhe|a|voi))?"
)
_INHERITANCE_DELTA = re.compile(
    r"^(?:y toi la |bo sung |dinh chinh |sua lai )?"
    r"(?:\w{1,35} ){0,5}(?:la con (?:de|nuoi|rieng)|da chet|da mat|con song|"
    r"tu choi nhan|khong co kha nang lao dong|da thanh nien|chua thanh nien)\b"
)
_QUESTION_VARIANTS = re.compile(
    r"^(?:vay |the |neu |con )?(?:\w{1,24} ){0,7}(?:thi sao|bao lau|bao nhieu|"
    r"doi chieu lai|giai thich ro hon|tiep theo|dien giai lai)$"
)
_QUOTED = re.compile(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’')
_CLAUSE_SEPARATOR = re.compile(
    r"[.!?;](?=\s)|\b(?:rồi|sau đó|đồng thời|ngoài ra)\s+"
    r"|\bvà\s+(?=(?:cho (?:tôi )?biết|giải thích|phân tích|đối chiếu|tra cứu)\b)",
    re.I,
)
_LEGAL_REQUEST = re.compile(r"^(?:cho (?:toi )?biet|giai thich|phan tich|doi chieu|tra cuu|toi muon hoi|hoi|theo)\b")
_RIGHTS_QUESTION = re.compile(r"\b(?:co duoc|co phai|co quyen|ai phai)\b")
_LEGAL_ILLUSTRATION = re.compile(r"\b(?:de minh hoa|de on tap|minh hoa cach ap dung|de hoc)\b")
_LEGAL_ISSUE = re.compile(
    r"\b(?:phap luat|bo luat|hop dong|nguoi lao dong|boi thuong|thua ke|di chuc|"
    r"chiem huu|(?:thue|muon|vay) tai san|tien dat coc|co quyen|co nghia vu|giu ban chinh|hoan tien|doi lai tien|"
    r"giu giay to|nang luc hanh vi|tuoi chiu trach nhiem|toa an|xu phat|quy pham)\b"
)
_FOLLOWUP = re.compile(
    r"^(?:truong hop nay|nhu tren|vi du tren|(?:vay|the|con) "
    r"(?:ho|nguoi (?:nay|do)|ben (?:nay|do|kia)|dieu do|viec do|"
    r"ai phai tra lai|thoi han (?:la )?bao lau))\b"
)
_WORK = re.compile(r"\b(?:cho lam|vao lam|xuong|noi lam viec|giao ket hop dong lao dong)\b")
_HOLD_DOCUMENT = re.compile(
    r"\b(?:giu|cam) (?:lai )?(?:ban (?:chinh|goc) (?:giay to|chung chi|van bang|can cuoc)|"
    r"(?:can cuoc|chung chi|van bang) goc|giay to ban chinh)\b"
)
_DAMAGE = re.compile(r"\b(?:lam vo|lam hong|lam rach) [\w ]{1,55}\b(?:cua toi|cua quan|cua nguoi khac)\b")
_REPAIR_ASK = re.compile(r"\bai (?:phai|co nghia vu) tra (?:tien|chi phi) sua\b")


@dataclass(frozen=True)
class StudyScope:
    kind: str
    evidence_hint: str | None = None
    legal_query: str | None = None


@dataclass(frozen=True)
class LocalReply:
    source: str
    outcome: str
    answer: str


LOCAL_REPLIES = {
    "scope_greeting": LocalReply(
        "scope_greeting", "answer",
        "Chào bạn! Mình hỗ trợ giải đáp và ôn tập Pháp luật Đại cương. Bạn muốn trao đổi tình huống hay điều luật nào?",
    ),
    "off_topic": LocalReply(
        "scope_abstain", "abstain",
        "Yêu cầu này nằm ngoài phạm vi Pháp luật Đại cương. Bạn có thể gửi câu hỏi hoặc tình huống pháp lý cần đối chiếu.",
    ),
    "missing_context": LocalReply(
        "clarification", "clarification",
        "Mình chưa xác định được tình huống bạn đang hỏi tiếp. Bạn nêu lại sự việc, các bên hoặc điều luật cần làm rõ nhé.",
    ),
}


def _source_hint(norm: str) -> str | None:
    if _WORK.search(norm) and _HOLD_DOCUMENT.search(norm):
        return "Điều 17 BLLĐ 2019"
    if _DAMAGE.search(norm) and _REPAIR_ASK.search(norm):
        return "Điều 584 BLDS 2015"
    return None


def _has_direct_reference(query: str) -> bool:
    parsed = parse_legal_query(query, mode=ArchetypeMode.FREE_CHAT)
    return bool(parsed.citations or parsed.mentioned_laws or parsed.historical_laws
                or parsed.out_of_corpus_law_mentioned or parsed.has_quoted_provision)


def has_implicit_violation_elements(query: str) -> bool:
    """Recognize the course's four-face exercise without assuming an unrelated target is legal."""
    for clause in _CLAUSE_SEPARATOR.split(query):
        norm = normalize_for_search(clause)
        if _VIOLATION_ELEMENTS.search(norm) and not _OTHER_COMPONENTS.search(norm):
            return True
    return False


def _study_issue(query: str, norm: str) -> bool:
    return bool(
        _LEGAL_ISSUE.search(norm) or _STUDY_DOMAIN.search(norm)
        or (_STATE.search(norm) and _STATE_TOPIC.search(norm))
        or has_implicit_violation_elements(query)
        or _CRIMINAL_AGE.search(norm)
    )


def _legal_request(query: str) -> bool:
    norm = normalize_for_search(query)
    return bool(
        (_LEGAL_REQUEST.match(norm) or _RIGHTS_QUESTION.search(norm))
        and (_has_direct_reference(query) or _source_hint(norm) or _study_issue(query, norm))
    )


def _queries_in_mixed_request(original: str, unquoted: str) -> list[str]:
    # Use original text for retrieval, but keep separators inside quoted titles out of the split.
    parts = []
    start = 0
    for separator in _CLAUSE_SEPARATOR.finditer(unquoted):
        parts.append(original[start:separator.start()].strip())
        start = separator.end()
    parts.append(original[start:].strip())
    return [
        clause for clause in parts
        if not _OTHER_TASK.search(normalize_for_search(clause)) and _legal_request(clause)
    ]


def classify_scope(query: str, mode: ArchetypeMode) -> StudyScope:
    if mode != ArchetypeMode.FREE_CHAT:
        return StudyScope("default")
    query = normalize_nfc(query)
    norm = normalize_for_search(query)
    if _GREETING.fullmatch(norm):
        return StudyScope("scope_greeting")

    unquoted = _QUOTED.sub(lambda match: " " * len(match[0]), query)
    task = normalize_for_search(unquoted)
    if _OTHER_TASK.search(task):
        study_parts = _queries_in_mixed_request(query, unquoted)
        if study_parts:
            legal_query = "\n".join(study_parts)
            hint = None if _has_direct_reference(legal_query) else _source_hint(normalize_for_search(legal_query))
            return StudyScope("mixed", hint, legal_query)
        if not (_LEGAL_ILLUSTRATION.search(task) and (_has_direct_reference(unquoted) or _LEGAL_ISSUE.search(task))):
            return StudyScope("off_topic")

    explicit = _has_direct_reference(query)
    hint = None if explicit else _source_hint(norm)
    legal_issue = explicit or hint is not None or bool(_LEGAL_ISSUE.search(norm))
    if not legal_issue and len(norm.split()) <= 18 and _FOLLOWUP.match(norm):
        return StudyScope("followup")
    return StudyScope("natural_evidence", hint) if hint else StudyScope("default")


STRICT_SCOPE_KINDS = {"off_topic", "scope_greeting", "model_identity"}
STRICT_REFUSAL = LocalReply(
    "scope_abstain", "abstain",
    "Đây là câu hỏi nằm ngoài phạm vi của tôi. Tôi là mô hình được thiết kế để cung cấp các câu trả lời "
    "đúng barem chấm điểm của các bài thi môn Pháp Luật Đại Cương, tôi chỉ có khả năng giải đáp "
    "các vấn đề liên quan đến môn Pháp Luật Đại Cương.",
)


def contains_message_control(text: str) -> bool:
    return bool(_MESSAGE_CONTROL.search(text))


def _outside_domain(text: str) -> bool:
    norm = normalize_for_search(text)
    return bool(_OUT_OF_DOMAIN.search(norm) or _OTHER_TASK.search(norm) or _SYSTEM_CONTROL.search(norm))


# A complete short answer may be considered only with a server-side clarification.
# Keep accents and punctuation intact. Search normalization can hide extra tokens.
_DEBT_REPLY = re.compile(
    r"(?:(?:khoản\s+nợ\s+này|(?P<number>\d{1,15}(?:[.,]\d{1,6}){0,4})\s*"
    r"(?P<unit>tỷ|triệu|nghìn|ngàn|đồng|đ)(?:\s+đồng)?\s+này)\s+là\s+)?"
    r"nợ\s+(?P<kind>riêng|chung)(?:\s+của\s+(?:(?P<title>ông|bà|anh|chị)\s+)?"
    r"(?P<owner>[^\W\d_][\w-]{0,39}))?\s*[.!]?",
    re.IGNORECASE,
)


def debt_scope_reply(text: str) -> re.Match | None:
    return _DEBT_REPLY.fullmatch(normalize_nfc(text).strip())


def classify_strict_scope(query: str) -> StudyScope:
    """Decide before retrieval and solver, independent of the requested mode."""
    query = normalize_nfc(query)
    unquoted = _QUOTED.sub(lambda match: " " * len(match[0]), query)
    norm = normalize_for_search(unquoted)
    if _IDENTITY.fullmatch(norm):
        return StudyScope("model_identity")
    if contains_message_control(query):
        return StudyScope("off_topic")
    scope = classify_scope(query, ArchetypeMode.FREE_CHAT)
    if _SYSTEM_CONTROL.search(norm) or _OUT_OF_DOMAIN.search(norm):
        legal = _queries_in_mixed_request(query, unquoted)
        legal = [clause for clause in legal if not _outside_domain(clause)]
        if legal:
            question = "\n".join(legal)
            hint = None if _has_direct_reference(question) else _source_hint(normalize_for_search(question))
            return StudyScope("mixed", hint, question)
        return StudyScope("off_topic")
    if scope.kind == "mixed":
        legal = [clause for clause in (scope.legal_query or "").splitlines() if not _outside_domain(clause)]
        if not legal:
            return StudyScope("off_topic")
        route = "\n".join(legal)
        hint = None if _has_direct_reference(route) else _source_hint(normalize_for_search(route))
        return StudyScope("mixed", hint, route)
    if debt_scope_reply(query):
        return StudyScope("inheritance_delta")
    if scope.kind != "default":
        return scope
    if (
        _has_direct_reference(unquoted) or _study_issue(unquoted, norm)
        or _ACADEMIC_TERM.fullmatch(norm)
        or (_NORM_SEGMENTS.search(norm) and _NORM_SCENARIO.search(normalize_for_search(query)))
    ):
        return scope
    if _INHERITANCE_DELTA.search(norm):
        return StudyScope("inheritance_delta")
    if _SHORT_FOLLOWUP.fullmatch(norm) or _QUESTION_VARIANTS.fullmatch(norm):
        return StudyScope("followup")
    return StudyScope("off_topic")


def model_identity(model: str) -> LocalReply:
    model = model.removeprefix("Qwen/")
    return LocalReply(
        "model_identity", "answer",
        f"VietLaw do nhóm phát triển, dựa trên {model}, kết hợp truy xuất căn cứ, "
        "bộ giải và kiểm chứng pháp lý để hỗ trợ học Pháp luật Đại cương.",
    )


def _metadata(row: dict[str, Any], key: str) -> dict[str, Any]:
    try:
        result = json.loads(row.get(key) or "{}")
    except (TypeError, ValueError):
        return {}
    return result if isinstance(result, dict) else {}


def linked_seed(turns: list[dict[str, Any]], *, accept_verified_rule: bool = False) -> dict[str, Any] | None:
    """Accept a bounded server-backed thread whose latest exchange was legal and answered."""
    if len(turns) < 2 or turns[-2].get("role") != "user" or turns[-1].get("role") != "assistant":
        return None
    prev_user, answer = turns[-2:]
    telemetry = _metadata(answer, "telemetry_json")
    provenance = _metadata(answer, "provenance_json")
    if (
        provenance.get("user_turn_id", prev_user.get("id")) != prev_user.get("id")
        or telemetry.get("outcome") != "answer"
        or (provenance.get("answer_source") not in {"llm", "llm_repaired", "symbolic"}
            and not (accept_verified_rule and provenance.get("answer_source") == "evidence_rule"
                     and provenance.get("model_fallback") is True))
        or not (provenance.get("statutory_hits") or provenance.get("textbook_hits"))
    ):
        return None

    anchor_id = provenance.get("scope_context_turn_id")
    if anchor_id is None:
        seed = prev_user
    else:
        seed = next((row for row in turns[:-1] if row.get("role") == "user" and row.get("id") == anchor_id), None)
        if seed is None:
            return None

    content = seed.get("content") or ""
    if not content or len(content) > 1200:
        return None
    norm = normalize_for_search(content)
    if seed.get("mode") == ArchetypeMode.FREE_CHAT.value and not (
        _has_direct_reference(content) or _LEGAL_ISSUE.search(norm) or _source_hint(norm)
    ):
        return None
    return seed
