"""Verify explicit TRUE_FALSE conclusions and selected civil-law implications."""

from dataclasses import dataclass
import re
from collections.abc import Sequence

from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_RE, normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery


_QUOTED = re.compile(r'"[^"\n]+"|“[^”]+”|«[^»]+»|‘[^’]+’')
_SENTENCE_END = re.compile(r"\.(?!\d)|[!?\n;]")
_LABEL = (
    r"(?:(?:nhan dinh|menh de|khang dinh)"
    r"(?: (?:nay|tren|neu tren|trong de bai|rang trich dan))? (?:la )?)?"
)
_VERDICT = r"(?P<verdict>dung|sai|khong dung|khong chinh xac)"
_QUALIFIED = r"(?! (?:mot phan|hay (?:dung|sai)|hoac|ve|voi|neu|khi|trong truong hop)\b)"
_OPENING = re.compile(rf"^(?:ket luan )?{_LABEL}{_VERDICT}\b{_QUALIFIED}")
_CLOSING = re.compile(
    rf"^(?:(?:ket luan|vi vay|do do|vi the|tu do|nhu vay|tom lai|boi vay) )?"
    rf"(?:nhan dinh|menh de|khang dinh)"
    rf"(?: (?:nay|tren|neu tren|trong de bai|rang trich dan))? (?:la )?{_VERDICT}(?: (?:vi|boi vi) .+)?$"
)
_CLOSING_LABEL = re.compile(rf"^ket luan {_VERDICT}$")
_RESTATED = re.compile(rf"^(?:vi vay|do do|vi the|nhu vay|tom lai) {_VERDICT}$")


def _verdict(match: re.Match[str]) -> bool:
    return match["verdict"] == "dung"


def tf_verdict_issue(answer: str) -> tuple[str | None, bool]:
    """Reject conflicting explicit verdicts on the same proposition."""
    # A quoted claim and a Markdown block quotation cannot declare the answer's verdict.
    body = "\n".join(line for line in answer.splitlines() if not line.lstrip().startswith(">"))
    sentences = [
        norm for part in _SENTENCE_END.split(_QUOTED.sub(" trich dan ", body))
        if (norm := normalize_for_search(part))
    ]
    if not sentences or not (initial := _OPENING.match(sentences[0])):
        return "Mở đầu bằng kết luận ĐÚNG hoặc SAI cho nhận định đang hỏi.", False
    for sentence in sentences[1:]:
        explicit = (
            _CLOSING.fullmatch(sentence)
            or _CLOSING_LABEL.fullmatch(sentence)
            or _RESTATED.fullmatch(sentence)
            or re.fullmatch(_VERDICT, sentence)
        )
        if explicit is not None and _verdict(explicit) != _verdict(initial):
            return "Kết luận đầu và kết luận về cùng nhận định ở phần giải thích đang trái nhau. Hãy đối chiếu lại căn cứ và thống nhất kết luận.", True
    return None, False


@dataclass(frozen=True)
class CivilTest:
    """A verdict from a recognized proposition and its controlling clause."""

    article: int
    conclusion: bool
    explanation: str
    counterexample: str

    @property
    def citation(self) -> str:
        return f"Khoản 2 Điều {self.article} BLDS 2015"

    def render(self) -> str:
        verdict = "ĐÚNG" if self.conclusion else "SAI"
        return (
            f"**{verdict}.**\n\n"
            f"**Căn cứ pháp lý** — {self.citation}.\n\n"
            f"**Giải thích** — {self.explanation}\n\n"
            f"**Ví dụ** — {self.counterexample}"
        )


# If the controlling part of a cited clause is absent, leave the candidate to retrieval
# and generation. The bridge passes the actual retrieved documents rather than article IDs alone.
_BASIS = {
    149: ("toa an chi ap dung quy dinh ve thoi hieu", "mot ben hoac cac ben", "truoc khi toa an cap so tham"),
    351: (
        "khong thuc hien dung nghia vu do su kien bat kha khang", "khong phai chiu trach nhiem dan su",
        "tru truong hop co thoa thuan khac hoac phap luat co quy dinh khac",
    ),
    393: (
        "su im lang cua ben duoc de nghi khong duoc coi la chap nhan de nghi giao ket hop dong",
        "tru truong hop co thoa thuan hoac theo thoi quen da duoc xac lap giua cac ben",
    ),
    405: (
        "hop dong theo mau co dieu khoan khong ro rang",
        "ben dua ra hop dong theo mau phai chiu bat loi khi giai thich dieu khoan do",
    ),
}


def _numbered_clause(content: str, clause: int) -> str:
    marks = list(CLAUSE_LINE_RE.finditer(content))
    for index, mark in enumerate(marks):
        if int(mark.group(1)) == clause:
            end = marks[index + 1].start() if index + 1 < len(marks) else len(content)
            return normalize_for_search(content[mark.end():end])
    return ""


def _supports(doc: RetrievedDoc, article: int) -> bool:
    if (
        doc.doc_type != "article"
        or doc.law_code != "BLDS2015"
        or doc.article_number != article
        or doc.doc_id != f"BLDS2015_D{article}"
        or doc.verification_status != "verified_official"
        or not doc.is_active
        or doc.effective_date != "2017-01-01"
    ):
        return False
    clause = _numbered_clause(doc.content, 2)
    return all(fragment in clause for fragment in _BASIS[article])


def _limitation(text: str) -> CivilTest | None:
    if not all(phrase in text for phrase in ("thoi hieu", "toa an", "ap dung")):
        return None
    if "dan su" not in text and "tranh chap hop dong" not in text:
        return None
    no_request = bool(re.search(r"\b(?:khong (?:co )?(?:(?:ben|duong su) nao )?yeu cau|du khong ben nao yeu cau)\b", text))
    automatic = r"(?:tu (?:dong|minh)|mac nhien|tu ap dung)"
    denied_automatic = bool(re.search(rf"\bkhong (?:duoc |the )?{automatic}\b", text))
    necessary_only = bool(re.search(r"\bchi (?:duoc )?(?:ap dung|co the ap dung)\b", text))
    parties = r"(?:mot ben|cac ben|mot trong cac ben)"
    party_request = re.search(
        rf"\b(?:{parties} (?:gui |dua ra )?yeu cau|"
        rf"yeu cau (?:ap dung thoi hieu )?(?:tu|cua) (?:it nhat )?{parties})\b", text,
    )
    timely = not no_request and party_request and re.search(r"\btruoc khi toa an (?:cap )?so tham\b", text)
    insufficient = bool(re.search(
        r"\b(?:chua du|khong du de|khong tu dong|chua the .{0,36}chi (?:do|vi))\b", text,
    ))
    if denied_automatic and (no_request or timely):
        conclusion = True
    elif timely and (insufficient or (necessary_only and "neu" in text)):
        if not re.search(r"\b(?:du yeu cau|bat ke|mac du|dong thoi luon|du co hay khong)\b", text):
            conclusion = True
        else:
            return None
    elif no_request and re.search(rf"\b{automatic}\b", text) and re.search(r"\b(?:da het|het thoi hieu)\b", text):
        conclusion = False
    else:
        return None
    return CivilTest(
        149, conclusion,
        "Để Tòa án áp dụng thời hiệu, ít nhất một bên phải có yêu cầu trước khi Tòa án cấp sơ thẩm ra bản án hoặc quyết định giải quyết vụ, việc. Việc thời hiệu đã hết chỉ xác định tình trạng của thời hiệu. Tòa án còn phải kiểm tra cả yêu cầu của đương sự và thời điểm yêu cầu.",
        "Thời hiệu khởi kiện tranh chấp vay tài sản đã hết. Nếu cả hai bên đều không yêu cầu áp dụng thời hiệu trước khi có bản án sơ thẩm, Tòa án không áp dụng thời hiệu chỉ vì nó đã hết.",
    )


_UNIVERSAL = re.compile(r"\b(?:luon(?: luon)?|khong bao gio|bat ke|moi (?:truong hop|(?:su )?im lang)|bat ky truong hop nao)\b")


def _silence(text: str) -> CivilTest | None:
    if not all(phrase in text for phrase in ("im lang", "chap nhan", "de nghi", "hop dong")):
        return None
    if re.search(r"\bim lang cua ben de nghi\b", text):
        return None
    exception = re.search(
        r"\btru (?:truong hop )?(?:khi )?co thoa thuan (?:hoac|hay) (?:co |theo )?"
        r"thoi quen da duoc xac lap giua (?:cac|hai) ben\b", text,
    )
    ordinary_rejection = bool(re.search(r"\bkhong (?:duoc )?(?:coi|xem) la chap nhan\b", text))
    if exception and ordinary_rejection and not _UNIVERSAL.search(text):
        conclusion = True
    elif _UNIVERSAL.search(text) and not re.search(r"\b(?:thoa thuan|thoi quen|tru truong hop|tru khi)\b", text):
        if not re.search(r"\b(?:coi|xem) la chap nhan\b", text):
            return None
        conclusion = bool(re.search(r"\bkhong phai moi (?:truong hop|(?:su )?im lang)\b", text))
    else:
        return None
    return CivilTest(
        393, conclusion,
        "Về nguyên tắc, im lặng của bên được đề nghị không được coi là chấp nhận giao kết hợp đồng. Kết quả có thể khác khi có thỏa thuận hoặc có thói quen đã được xác lập giữa các bên.",
        "Nếu hai bên đã có thỏa thuận hợp pháp rằng bên nhận đề nghị chấp nhận bằng cách im lặng trong một thời hạn nhất định, sự im lặng trong phạm vi thỏa thuận có thể được coi là chấp nhận. Nếu thiếu cả thỏa thuận lẫn thói quen, riêng việc im lặng chưa thể hiện chấp nhận.",
    )


def _force_majeure(text: str) -> CivilTest | None:
    if "bat kha khang" not in text or "hop dong dan su" not in text or "trach nhiem" not in text:
        return None
    causation = re.search(
        r"\b(?:vi pham|khong thuc hien dung|giao (?:hang )?(?:cham|tre)|(?:cham|tre) giao hang)"
        r" .{0,80}?\bdo (?:mot )?(?:su kien )?bat kha khang\b", text,
    )
    if not causation or re.search(
        r"\b(?:de xuat|du kien|dang dam phan|chua thoa thuan|"
        r"khong (?:phai )?do (?:mot )?(?:su kien )?bat kha khang)\b", text,
    ):
        return None
    agreement = re.search(
        r"\b(?P<denied>khong )?(?:da thoa thuan hop phap|(?:duoc phep|co the) thoa thuan hop phap)\b"
        r".{0,90}\bvan (?:phai )?chiu trach nhiem\b", text,
    )
    exempt = bool(re.search(r"\b(?:duoc mien|khong (?:phai )?chiu) trach nhiem\b", text))
    if agreement and not exempt:
        continuation_denies = re.search(r"\b(?:khong cho phep ap dung|khong duoc ap dung) thoa thuan nay\b", text)
        conclusion = not (agreement["denied"] or continuation_denies)
    elif exempt and _UNIVERSAL.search(text) and not re.search(r"\b(?:tru|thoa thuan|quy dinh khac)\b", text):
        conclusion = False
    else:
        return None
    return CivilTest(
        351, conclusion,
        "Khi bên có nghĩa vụ vi phạm do sự kiện bất khả kháng, nguyên tắc chung là được miễn trách nhiệm dân sự. Khoản này cho phép áp dụng thỏa thuận khác hoặc quy định pháp luật khác. Nếu đã có thỏa thuận hợp pháp giữ trách nhiệm trong trường hợp đó, bên vi phạm vẫn chịu trách nhiệm trong phạm vi đã cam kết.",
        "Một bên phải giao vật đúng hạn. Nếu hai bên đã thỏa thuận hợp pháp rằng một sự kiện bất khả kháng xác định không miễn trách nhiệm giao trễ, bên giao chịu trách nhiệm theo cam kết khi việc giao trễ do sự kiện đó.",
    )


def _standard_contract(text: str) -> CivilTest | None:
    if not all(key in text for key in ("hop dong theo mau", "dieu khoan", "khong ro rang", "chiu bat loi")):
        return None
    if re.search(r"\b(?:khong chiu bat loi|khong phai chiu bat loi|ca hai ben|tru khi)\b", text):
        return None
    drafter = bool(re.search(r"\bben (?:dua ra|soan thao)(?: hop dong(?: theo mau)?)? (?:phai )?chiu bat loi\b", text))
    accepting = bool(re.search(r"\bben chap nhan(?: hop dong)? (?:phai )?chiu bat loi\b", text))
    if drafter == accepting:
        return None
    return CivilTest(
        405, drafter,
        "Điều khoản trong hợp đồng theo mẫu thực sự không rõ ràng được giải thích theo hướng bất lợi cho bên đưa ra hợp đồng. Chữ ký của bên chấp nhận thể hiện việc giao kết. Quy tắc phân bổ bất lợi khi giải thích vẫn áp dụng sau khi ký.",
        "Bên cho thuê soạn hợp đồng theo mẫu với một khoản phí 200.000 đồng, không rõ là phí cho cả thời gian thuê hay cho mỗi ngày. Nếu cả hai cách hiểu đều hợp lý và điều khoản vẫn không rõ ràng, bên cho thuê chịu bất lợi khi giải thích khoản phí.",
    )


_QUESTION_INTRODUCTION = re.compile(
    r"^(?:nhan dinh(?: sau(?: day)?)? )?(?:dung hay sai|dung sai|sai hay dung)"
    r"(?: theo (?:blds|bo luat dan su)(?: nam)? 2015)?(?: va giai thich)?$"
)
_FOLLOWING_INSTRUCTION = re.compile(
    r"^(?:(?:hay |vui long )?giai thich(?: bang (?:blds|bo luat dan su)(?: nam)? 2015)?"
    r"(?: va cho (?:mot )?vi du(?: ngan)?)?|cho (?:mot )?vi du(?: ngan)?)$"
)
_CONTINUATIONS = {
    149: re.compile(r"^(?:phai|can|can phai) co yeu cau .{0,50}truoc khi toa an (?:cap )?so tham (?:ra|tuyen) .+$"),
    351: re.compile(r"^(?:phap luat dan su|blds) (?:khong )?cho phep ap dung thoa thuan nay(?: doi voi .+)?$"),
}


def _single_proposition(parsed: ParsedQuery, article: int) -> bool:
    parts = [
        norm for part in _SENTENCE_END.split(parsed.raw_query)
        if (norm := normalize_for_search(part)) and not _QUESTION_INTRODUCTION.fullmatch(norm)
        and not _FOLLOWING_INSTRUCTION.fullmatch(norm)
    ]
    if len(parts) == 1:
        return True
    continuation = _CONTINUATIONS.get(article)
    return bool(len(parts) == 2 and continuation and continuation.fullmatch(parts[1]))


def verified_civil_test(parsed: ParsedQuery, evidence: Sequence[RetrievedDoc]) -> CivilTest | None:
    if (
        parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLDS2015"}
        or parsed.has_quoted_provision
    ):
        return None
    if len(re.findall(r"\b(?:dung hay sai|dung sai|sai hay dung|nhan dinh (?:sau|tiep theo))\b", parsed.normalized_ascii)) > 2:
        return None
    if re.search(r"(?:^|\n)\s*(?:[2-9]\d*|[b-z])[).:]\s+", parsed.raw_query, re.IGNORECASE):
        return None
    text = re.sub(r"\b(?:blds|bo luat dan su)(?: nam)? 2015\b", "blds", parsed.normalized_ascii)
    if re.search(
        r"\b(?:19\d{2}|200\d|201[0-6]|hop dong (?:lao dong|thuong mai|bao hiem)|"
        r"hanh chinh|to tung hinh su|dong thoi luon|mat khac)\b", text,
    ):
        return None
    matches = [decision for matcher in (_limitation, _force_majeure, _silence, _standard_contract)
               if (decision := matcher(text)) is not None]
    if len(matches) != 1:
        return None
    decision = matches[0]
    if not _single_proposition(parsed, decision.article):
        return None
    if any(
        cited.law_code not in {None, "BLDS2015"}
        or cited.article_number != decision.article
        or cited.clause_number not in {None, 2}
        for cited in parsed.citations
    ):
        return None
    return decision if any(_supports(doc, decision.article) for doc in evidence) else None
