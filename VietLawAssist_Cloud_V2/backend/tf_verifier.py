"""Verify explicit TRUE_FALSE conclusions and selected civil-law implications."""

from datetime import date
import re
from collections.abc import Sequence

from VietLawAssist_Cloud_V2.backend.tf_civil_basics import (
    basic_proposition, basic_source, collateral_transfer_proposition,
    conditional_transaction_form, passage_matches,
)
from VietLawAssist_Cloud_V2.backend.tf_minor_transactions import minor_transaction_test
from VietLawAssist_Cloud_V2.backend.tf_obligations import CivilTest, ExamFact as _ExamFact, scenario_decisions
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_RE, normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.backend.source_provenance import applicability
from VietLawAssist_Cloud_V2.backend.study_scope import contains_message_control
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query


_QUOTED = re.compile(r'"[^"\n]+"|“[^”]+”|«[^»]+»|‘[^’]+’')
_SENTENCE_END = re.compile(r"\.(?!\d)|[!?\n;]")
_PROPOSITION = (
    r"(?:nhan dinh|menh de|khang dinh)"
    r"(?: (?:nay|tren|neu tren|trong de bai|rang trich dan))?"
)
_LABEL = rf"(?:{_PROPOSITION} (?:la )?)?"
_CLOSING_PROPOSITION = rf"(?:{_PROPOSITION}|(?:phat bieu|cau noi) (?:nay|tren|neu tren|trich dan))"
_VERDICT = r"(?P<verdict>dung|sai|khong dung|khong chinh xac)"
_QUALIFIED = r"(?! (?:mot phan|hay (?:dung|sai)|hoac|ve|voi|neu|khi|trong truong hop)\b)"
_OPENING = re.compile(rf"^(?:ket luan )?{_LABEL}{_VERDICT}\b{_QUALIFIED}")
_SUMMARY = r"(?:vi vay|do do|vi the|tu do|nhu vay|tom lai|boi vay|tong hop lai|tong ket lai|ket lai)"
_AUTHOR = r"(?:toi|minh|chung toi)"
_CLOSING = re.compile(
    rf"^(?:{_SUMMARY} )?"
    rf"(?:(?:ket luan(?: cuoi cung)?(?: cua {_AUTHOR})? (?:ve|doi voi) (?:toan bo )?)"
    rf"|(?:{_AUTHOR} ket luan (?:rang )?)|(?:ket luan ))?"
    rf"{_CLOSING_PROPOSITION} (?:la )?{_VERDICT}(?: (?:vi|boi vi) .+)?$"
)
_CLOSING_LABEL = re.compile(rf"^ket luan {_VERDICT}$")
_RESTATED = re.compile(rf"^{_SUMMARY} {_VERDICT}$")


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


# If the controlling part of a cited clause is absent, leave the candidate to retrieval
# and generation. The bridge passes the actual retrieved documents rather than article IDs alone.
_BASIS = {
    (16, 3): ("co tu khi nguoi do sinh ra", "cham dut khi nguoi do chet"),
    (17, 2): ("quyen so huu quyen thua ke va quyen khac doi voi tai san",),
    (21, 1): ("nguoi chua thanh nien la nguoi chua du muoi tam tuoi",),
    (21, 2): ("nguoi chua du sau tuoi", "nguoi dai dien theo phap luat cua nguoi do xac lap thuc hien"),
    (21, 3): ("tu du sau tuoi den chua du muoi lam tuoi", "nguoi dai dien theo phap luat dong y",
              "tru giao dich dan su phuc vu nhu cau sinh hoat hang ngay phu hop voi lua tuoi"),
    (21, 4): ("tu du muoi lam tuoi den chua du muoi tam tuoi", "tu minh xac lap thuc hien giao dich dan su",
              "tru giao dich dan su lien quan den bat dong san dong san phai dang ky",
              "nguoi dai dien theo phap luat dong y"),
    (328, 1): ("ben dat coc", "ben nhan dat coc", "de bao dam giao ket hoac thuc hien hop dong"),
    (328, 2): (
        "ben dat coc tu choi viec giao ket thuc hien hop dong thi tai san dat coc thuoc ve ben nhan dat coc",
        "ben nhan dat coc tu choi viec giao ket thuc hien hop dong thi phai tra cho ben dat coc tai san dat coc",
        "mot khoan tien tuong duong gia tri tai san dat coc", "tru truong hop co thoa thuan khac",
    ),
    (457, None): ("chuyen quyen so huu cho ben duoc tang cho", "ben duoc tang cho dong y nhan"),
    (570, 1): ("nguoi da cong khai hua thuong phai tra thuong",
               "thuc hien cong viec theo yeu cau cua nguoi hua thuong"),
    (572, 2): ("moi nguoi thuc hien doc lap voi nhau", "nguoi hoan thanh dau tien duoc nhan thuong"),
    (572, 3): ("nhieu nguoi cung hoan thanh cong viec duoc hua thuong vao cung mot thoi diem",
               "phan thuong duoc chia deu cho nhung nguoi do"),
    (572, 4): ("cung cong tac de thuc hien cong viec duoc hua thuong do nguoi hua thuong yeu cau",
               "moi nguoi duoc nhan mot phan cua phan thuong tuong ung voi phan dong gop cua minh"),
    (630, 1): (
        "minh man sang suot trong khi lap di chuc", "khong bi lua doi de doa cuong ep",
        "noi dung cua di chuc khong vi pham dieu cam cua luat khong trai dao duc xa hoi",
        "hinh thuc di chuc khong trai quy dinh cua luat",
    ),
    (630, 3): (
        "nguoi bi han che ve the chat hoac cua nguoi khong biet chu",
        "nguoi lam chung lap thanh van ban va co cong chung hoac chung thuc",
    ),
    (630, 4): (
        "di chuc bang van ban khong co cong chung chung thuc chi duoc coi la hop phap",
        "co du cac dieu kien duoc quy dinh tai khoan 1 dieu nay",
    ),
    (633, None): (
        "nguoi lap di chuc phai tu viet va ky vao ban di chuc",
        "khong co nguoi lam chung phai tuan theo quy dinh tai dieu 631",
    ),
    (149, 2): ("toa an chi ap dung quy dinh ve thoi hieu", "mot ben hoac cac ben", "truoc khi toa an cap so tham"),
    (351, 2): (
        "khong thuc hien dung nghia vu do su kien bat kha khang", "khong phai chiu trach nhiem dan su",
        "tru truong hop co thoa thuan khac hoac phap luat co quy dinh khac",
    ),
    (393, 2): (
        "su im lang cua ben duoc de nghi khong duoc coi la chap nhan de nghi giao ket hop dong",
        "tru truong hop co thoa thuan hoac theo thoi quen da duoc xac lap giua cac ben",
    ),
    (405, 2): (
        "hop dong theo mau co dieu khoan khong ro rang",
        "ben dua ra hop dong theo mau phai chiu bat loi khi giai thich dieu khoan do",
    ),
    (212, 1): ("thanh vien gia dinh cung song chung", "tai san do cac thanh vien dong gop"),
    (212, 2): (
        "bat dong san dong san co dang ky tai san la nguon thu nhap chu yeu",
        "tat ca cac thanh vien gia dinh la nguoi thanh nien co nang luc hanh vi dan su day du",
        "tru truong hop luat co quy dinh khac",
    ),
    (574, None): (
        "khong co nghia vu thuc hien cong viec", "tu nguyen thuc hien",
        "vi loi ich cua nguoi co cong viec", "khong biet hoac biet ma khong phan doi",
    ),
    (576, 1): (
        "thanh toan cac chi phi hop ly", "ke ca truong hop cong viec khong dat duoc ket qua",
    ),
    (579, 2): (
        "duoc loi ve tai san ma khong co can cu phap luat lam cho nguoi khac bi thiet hai",
        "hoan tra khoan loi do cho nguoi bi thiet hai", "dieu 236",
    ),
    (127, None): ("do bi lua doi", "co quyen yeu cau toa an tuyen bo giao dich dan su do la vo hieu"),
    (132, 1): (
        "125 126 127 128 va 129", "la 02 nam", "nguoi bi nham lan bi lua doi biet hoac phai biet",
        "giao dich duoc xac lap do bi nham lan do bi lua doi",
    ),
    (132, 2): ("khong co yeu cau tuyen bo giao dich dan su vo hieu", "giao dich dan su co hieu luc"),

}


def _numbered_clause(content: str, clause: int) -> str:
    marks = list(CLAUSE_LINE_RE.finditer(content))
    for index, mark in enumerate(marks):
        if int(mark.group(1)) == clause:
            end = marks[index + 1].start() if index + 1 < len(marks) else len(content)
            return normalize_for_search(content[mark.end():end])
    return ""


def _supports(doc: RetrievedDoc, article: int, clause: int | None) -> bool:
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
    if basic_source(article, clause):
        return passage_matches(doc, article, clause)
    content = normalize_for_search(doc.content) if clause is None else _numbered_clause(doc.content, clause)
    return all(fragment in content for fragment in _BASIS[(article, clause)])


_NO_LIMITATION_REQUEST = re.compile(
    r"\b(?:(?:khong|chang) (?:co )?(?:(?:mot )?(?:ben|duong su) nao )?yeu cau"
    r"|(?:cac ben|hai ben) deu khong yeu cau)\b"
)
_AUTOMATIC_LIMITATION = r"(?:tu (?:dong|minh)|mac nhien|duong nhien|tu ap dung)"
_PARTY_REQUEST = re.compile(
    r"\b(?:(?:it nhat )?(?:mot ben|cac ben|mot trong cac ben)"
    r" (?:phai |gui |dua ra )?yeu cau|yeu cau (?:ap dung thoi hieu )?"
    r"(?:tu|cua) (?:it nhat )?(?:mot ben|cac ben|mot trong cac ben))\b"
)
_BEFORE_FIRST_INSTANCE = r"\btruoc khi toa an (?:cap )?so tham (?:ra|tuyen)\b"


_FIRST_REQUEST_ON_APPEAL = re.compile(
    r"(?:toa an )?(?:van )?phai ap dung (?:thoi hieu )?(?:neu|khi) "
    r"(?:mot ben|mot trong cac ben|duong su) "
    r"(?:yeu cau(?: ap dung thoi hieu)? lan dau|lan dau yeu cau(?: ap dung thoi hieu)?) "
    r"(?:tai|o|trong) (?:cap |phien toa |giai doan )?phuc tham"
)
_CONTRAST = re.compile(r"\b(?:nhung|tuy nhien|song|trai lai)\b")


def _limitation(text: str) -> CivilTest | None:
    if not all(phrase in text for phrase in ("thoi hieu", "toa an", "ap dung")):
        return None
    if "dan su" not in text and "tranh chap hop dong" not in text:
        return None
    if re.search(r"\b(?:nguoi lam chung|co quan dieu tra|khong bat buoc tu minh)\b", text):
        return None

    no_request = _NO_LIMITATION_REQUEST.search(text)
    automatic = re.search(rf"\b{_AUTOMATIC_LIMITATION}\b", text)
    denied = re.search(rf"\bkhong (?:duoc |the |phai )?{_AUTOMATIC_LIMITATION}\b", text)
    timely = not no_request and _PARTY_REQUEST.search(text) and re.search(_BEFORE_FIRST_INSTANCE, text)
    necessary = re.search(r"\bchi (?:duoc )?(?:ap dung|co the ap dung)\b", text) or re.search(
        r"\bde toa an ap dung .{0,72}\bphai (?:co )?yeu cau\b", text,
    )
    insufficient = re.search(r"\b(?:chua du|khong du de|khong tu dong|chua the .{0,36}chi (?:do|vi))\b", text)
    expired = re.search(r"\b(?:da het|het thoi hieu)\b", text)

    # A necessary request and its deadline are distinct conditions. A valid
    # first clause cannot settle a second assertion about a later request.
    claims = _CONTRAST.split(text)
    if len(claims) > 1 or "phuc tham" in text:
        if not (
            len(claims) == 2 and denied and no_request
            and max(denied.end(), no_request.end()) <= len(claims[0])
            and _FIRST_REQUEST_ON_APPEAL.fullmatch(claims[1].strip())
        ):
            return None
        return CivilTest(
            149, False,
            "Vế đầu đúng vì Tòa án không tự động áp dụng thời hiệu khi không bên nào yêu cầu. "
            "Vế sau sai vì yêu cầu phải được đưa ra trước khi Tòa án cấp sơ thẩm ra bản án "
            "hoặc quyết định giải quyết vụ, việc. Yêu cầu lần đầu ở phúc thẩm đã quá mốc đó.",
            "Nếu bên vay chỉ yêu cầu áp dụng thời hiệu khi xét xử phúc thẩm thì Tòa án "
            "không thể dựa vào yêu cầu muộn đó để áp dụng thời hiệu.",
        )
    if denied and (no_request or timely):
        conclusion = True
    elif timely and (necessary or insufficient) and not re.search(
        r"\b(?:du yeu cau|bat ke|mac du|dong thoi|du co hay khong|van tu dong|bat buoc ap dung)\b", text,
    ):
        conclusion = True
    elif no_request and automatic and expired:
        conclusion = False
    else:
        return None

    return _limitation_verdict(conclusion)


def _limitation_verdict(conclusion: bool) -> CivilTest:
    return CivilTest(
        149, conclusion,
        "Để Tòa án áp dụng thời hiệu, ít nhất một bên phải có yêu cầu trước khi Tòa án cấp sơ thẩm ra bản án hoặc quyết định giải quyết vụ, việc. Việc thời hiệu đã hết chỉ xác định tình trạng của thời hiệu. Tòa án còn phải kiểm tra cả yêu cầu của đương sự và thời điểm yêu cầu.",
        "Thời hiệu khởi kiện tranh chấp vay tài sản đã hết. Nếu cả hai bên đều không yêu cầu áp dụng thời hiệu trước khi có bản án sơ thẩm, Tòa án không áp dụng thời hiệu chỉ vì nó đã hết.",
    )


_UNIVERSAL = re.compile(r"\b(?:luon(?: luon)?|khong bao gio|bat ke|moi (?:truong hop|(?:su )?im lang)|bat ky truong hop nao)\b")


_ACCEPT_BY_SILENCE = r"(?:ve (?:viec )?)?chap nhan (?:de nghi )?bang (?:su )?im lang"
_TIMELY_SILENCE = re.compile(
    rf"(?:(?:neu|khi) )?(?:(?:hai|cac) ben )?(?:da )?co thoa thuan hop phap {_ACCEPT_BY_SILENCE} "
    r"(?:su )?im lang dung han cua ben duoc de nghi "
    r"(?P<rejection>khong (?:phai )?)?(?:(?:duoc )?(?:coi|xem|tinh) )?la "
    r"chap nhan de nghi giao ket hop dong"
)


def _silence(text: str) -> CivilTest | None:
    if not all(phrase in text for phrase in ("im lang", "chap nhan", "de nghi", "hop dong")):
        return None
    if re.search(r"\bim lang cua ben de nghi\b", text):
        return None
    exception = re.search(
        r"\btru (?:truong hop )?(?:khi )?co thoa thuan (?:hoac|hay) (?:co |theo )?"
        r"thoi quen da duoc xac lap giua (?:cac|hai) ben\b", text,
    )
    ordinary_rejection = re.search(
        r"\bkhong (?:bao gio )?(?:(?:duoc )?(?:coi|xem|tinh) |phai )?la chap nhan\b",
        text,
    )
    no_exception = re.search(
        r"\bkhong co thoa thuan (?:va (?:cung )?khong co |(?:hoac|hay|lan) (?:khong co )?)thoi quen\b",
        text,
    )
    acceptance = re.search(r"\b(?:coi la|xem la|tinh la|la) chap nhan\b", text)
    # A denial about a different term of the contract does not negate
    # an express agreement about the means of accepting this offer.
    claims = _CONTRAST.split(text)
    agreed = _TIMELY_SILENCE.fullmatch(claims[-1].strip())
    if agreed and (len(claims) == 1 or (
        len(claims) == 2 and no_exception and no_exception.end() <= len(claims[0])
        and claims[0][no_exception.end():].startswith(" ve ")
        and not re.search(r"\b(?:im lang|chap nhan)\b", claims[0])
    )):
        return CivilTest(
            393, not agreed["rejection"],
            "Im lặng thường không được coi là chấp nhận đề nghị giao kết hợp đồng. "
            "Ở đây hai bên đã có thỏa thuận hợp pháp về việc chấp nhận bằng im lặng. "
            "Bên được đề nghị im lặng đúng hạn nên thuộc ngoại lệ theo thỏa thuận. "
            "Không cần đồng thời có thói quen đã được xác lập giữa các bên.",
            "Nếu hai bên không thỏa thuận về im lặng và cũng không có thói quen tương ứng, "
            "bên nhận đề nghị không trả lời khi hết hạn chưa đủ để kết luận đã chấp nhận.",
        )
    if len(claims) > 1:
        return None
    if no_exception and acceptance:
        tail = text[no_exception.end():].strip()
        # Only an unqualified absence or a qualification on silence
        # supports this rule. The condition can precede or follow the claim.
        qualifier = (
            r"(?:nao )?(?:(?:da )?duoc xac lap giua (?:cac|hai) ben )?"
            rf"(?:(?:{_ACCEPT_BY_SILENCE}|ve (?:su )?im lang) )?"
        )
        if acceptance.start() < no_exception.start():
            if not re.fullmatch(qualifier, tail + " " if tail else ""):
                return None
        elif not re.match(rf"^{qualifier}(?:thi )?(?:su )?im lang\b", tail):
            return None
        conclusion = bool(ordinary_rejection)
    elif exception and ordinary_rejection and not _UNIVERSAL.search(text):
        conclusion = True
    elif _UNIVERSAL.search(text) and not re.search(r"\b(?:thoa thuan|thoi quen|tru truong hop|tru khi)\b", text):
        if not acceptance:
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
        "Cùng một việc giao hàng trễ do bất khả kháng, nếu thiếu cả thỏa thuận và quy định pháp luật giữ trách nhiệm thì bên giao được miễn trách nhiệm dân sự. Khi có thỏa thuận hợp pháp giữ trách nhiệm, bên giao vẫn chịu trách nhiệm trong phạm vi thỏa thuận.",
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
        "Bên cho thuê soạn hợp đồng theo mẫu với một khoản phí 200.000 đồng, không rõ là phí cho cả thời gian thuê hay cho mỗi ngày. Nếu cả hai cách hiểu đều hợp lý và điều khoản vẫn không rõ ràng, cách hiểu thu 200.000 đồng cho cả thời gian thuê được chọn vì có lợi cho bên thuê và bất lợi cho bên cho thuê đã đưa ra mẫu.",
    )



def _reasonable_costs(text: str) -> CivilTest | None:
    if "cong viec khong co uy quyen" not in text or "thanh toan" not in text:
        return None
    if re.search(r"\b(?:hoan tra|tra lai|thu lao|tam ung|tien ung truoc|uy quyen hop phap)\b", text):
        return None
    all_spending = re.search(r"\b(?:toan bo|tat ca|moi) (?:cac )?(?:so tien|khoan (?:tien |chi )?|chi phi)", text)
    unconditional = _UNIVERSAL.search(text) or re.search(r"\b(?:chi vi|chi can|du bat hop ly)\b", text)
    reasonable = re.search(r"\b(?:duoc thanh toan|phai thanh toan) (?:cac )?chi phi hop ly\b", text)
    denies_all_spending = re.search(
        r"\bkhong (?:phai |duong nhien )?(?:moi|toan bo|tat ca|luon|duoc thanh toan|phai thanh toan)\b",
        text,
    )
    if all_spending and denies_all_spending and not reasonable:
        conclusion = True
    elif all_spending and unconditional and "hop ly" not in text:
        conclusion = False
    elif reasonable and not re.search(r"\b(?:chi khi|khong duoc thanh toan|khong phai thanh toan)\b", text):
        conclusion = True
    else:
        return None

    return CivilTest(
        576, conclusion,
        "Chế định này đòi hỏi người thực hiện vốn không có nghĩa vụ, tự nguyện làm vì lợi ích của người có công việc, và người có công việc không biết hoặc biết mà không phản đối. Khi bàn giao, chỉ chi phí hợp lý để thực hiện công việc phải được thanh toán, kể cả khi kết quả không đạt như mong muốn. Có lợi cho người khác riêng lẻ chưa đủ để phát sinh quyền đòi mọi khoản đã chi.",
        "Hàng xóm đi vắng, một người tự thuê thợ che phần mái thủng để tránh mưa làm hỏng đồ. Tiền vật liệu và tiền công ở mức hợp lý được thanh toán khi bàn giao. Khoản tự bỏ thêm để trang trí phần mái còn nguyên vẹn nằm ngoài chi phí hợp lý của việc che mái.",
        clause=1, additional_sources=((574, None),),
    )


_TRANSFER_AMOUNT = r"\d+(?: \d+){0,4}(?: (?:nghin|ngan|trieu|ty))? (?:dong|vnd|usd|eur|jpy|gbp)"
_TRANSFER = re.compile(
    r"^(?P<wrong_account>(?:do|vi) (?:go |nhap )?nham so tai khoan )?"
    r"(?P<payer>[a-z]+(?: [a-z]+){0,4}) (?:da )?chuyen (?:khoan )?(?P<mistake>nham )?"
    rf"(?:(?P<amount>{_TRANSFER_AMOUNT})|(?:mot khoan |so )?tien)"
    r"(?: tu (?:tien|tai khoan)(?: rieng)? cua minh)? (?:cho|sang tai khoan cua) "
    r"(?P<recipient>[a-z]+(?: [a-z]+){0,4}?)"
    r"(?: va (?:biet )?so tien da vao tai khoan cua (?P<account_holder>[a-z ]+))?$"
)
_NO_PAYMENT_BASIS = (
    r"khong co (?:can cu(?: phap luat)? (?:de )?(?:nhan|giu|huong)|quyen (?:nhan|giu|huong))"
)
_RETURN_DUTY = r"(?:phai hoan tra|co nghia vu hoan tra|phai tra lai)"
_PRIMARY_INCOME = r"nguon thu nhap (?:chu yeu|chinh)"
_INCOME_ASSET = re.compile(
    rf"\b(?:mua|tao lap) (?P<asset>[a-z]+(?: [a-z]+){{0,10}}?) "
    rf"(?:la|lam|tao(?: ra)?|mang lai) {_PRIMARY_INCOME} cua gia dinh\b"
)
_FULL_CAPACITY = r"(?:nang luc hanh vi dan su day du|day du nang luc hanh vi dan su)"


def _mistaken_payment_application(assertion: str, facts: tuple[_ExamFact, ...]) -> str | None:
    transfers = [
        (fact, match)
        for fact in facts
        if (match := _TRANSFER.fullmatch(fact.normalized)) and (match["mistake"] or match["wrong_account"])
    ]
    if len(transfers) != 1:
        return None

    fact, transfer = transfers[0]
    payer, recipient = transfer["payer"], transfer["recipient"]
    if (
        payer == recipient
        or transfer["account_holder"] not in (None, recipient)
        or re.search(r"\b(?:va|hoac)\b", f"{payer} {recipient}")
    ):
        return None
    if any(
        other is not fact and re.search(r"\bchuyen (?:khoan |nham |tien\b|\d)", other.normalized)
        for other in facts
    ):
        return None

    recipient_ref = rf"(?:{re.escape(recipient)}|nguoi nhan(?: tien| khoan tien)?)"
    if not any(re.match(
        rf"^{recipient_ref} "
        r"(?:duoc [a-z ]{1,50} thong bao (?:ve )?(?:viec )?(?:chuyen nham|nham lan) )?"
        rf"(?:biet (?:rang |minh )?)?{_NO_PAYMENT_BASIS}\b",
        other.normalized,
    ) for other in facts):
        return None

    claim = re.search(
        rf"^(?:(?:vi|boi vi|do) .{{1,120}}? nen )?{recipient_ref} "
        rf"(?:khong |van |se )?{_RETURN_DUTY}\b(?P<details>.*)$",
        assertion,
    )
    if claim is None:
        return None
    details = re.split(r"\b(?:vi|boi vi|do)\b", claim["details"], maxsplit=1)[0]
    claim_amount = re.search(rf"\b{_TRANSFER_AMOUNT}\b", details)
    payee = re.search(r"\bcho (.+)$", details)
    if claim_amount and claim_amount[0] != transfer["amount"]:
        return None
    if re.search(r"\b(?:mot phan|mot nua|chi|lai suat|tien lai|tien phat|ke ca|du|neu|tru)\b", details):
        return None
    if payee and payee[1] not in (payer, "nguoi chuyen", "nguoi chuyen tien", "nguoi chuyen nham"):
        return None

    payer_name = fact.phrase(transfer, "payer") or "người chuyển"
    recipient_name = fact.phrase(transfer, "recipient") or "người nhận"
    amount = fact.phrase(transfer, "amount")
    if transfer["amount"] and (
        not amount or not re.fullmatch(r"[\w .,]+", amount)
    ):
        return None
    amount = amount or "khoản tiền nhận nhầm"
    return (
        f"Khoản chuyển nhầm làm {payer_name} mất tiền và {recipient_name} được lợi tương ứng. "
        f"Vì khoản lợi thiếu căn cứ pháp luật, {recipient_name} phải hoàn trả {amount} cho {payer_name}. "
        "Nghĩa vụ này phát sinh theo luật ngay cả khi hai bên không giao kết hợp đồng."
    )


def _unjust_enrichment(assertion: str, facts: tuple[_ExamFact, ...]) -> CivilTest | None:
    text = " ".join((*(fact.normalized for fact in facts), assertion))
    if re.search(r"\b(?:boi thuong|tra no|thu hoi do giao dich vo hieu|da xac lap quyen so huu)\b", text):
        return None
    if not re.search(rf"\b{_RETURN_DUTY}\b", assertion):
        return None

    explicit_enrichment = re.search(
        r"\bduoc loi ve tai san .{0,12}khong co can cu phap luat lam (?:cho )?(?:nguoi khac|ben kia) bi thiet hai\b", text,
    )
    if re.search(r"\b(?:khong chuyen nham|khong phai (?:do )?nham|khong bi thiet hai)\b", text):
        return None
    application = _mistaken_payment_application(assertion, facts)
    if not (explicit_enrichment or application):
        return None

    denies_duty = re.search(rf"\bkhong {_RETURN_DUTY}\b", assertion)
    no_contract = re.search(r"\bkhong (?:co|giao ket|ky ket|ky) hop dong\b", assertion)
    if denies_duty and not (no_contract or explicit_enrichment):
        return None

    if application is None:
        application = (
            "Khi có khoản lợi về tài sản, khoản lợi thiếu căn cứ pháp luật và làm người khác bị thiệt hại, "
            "người hưởng lợi phải hoàn trả khoản lợi cho người bị thiệt hại. Cần xem xét ngoại lệ xác lập "
            "quyền sở hữu được dẫn chiếu tại chính khoản này nếu có dữ kiện liên quan. "
            "Nghĩa vụ hoàn trả có thể phát sinh theo luật ngay cả khi giữa hai người không có hợp đồng."
        )
    return CivilTest(
        579, not denies_duty,
        application,
        "Một người chuyển trùng một khoản tiền sau khi đã thanh toán đủ. Nếu khoản chuyển trùng không nhằm thực hiện nghĩa vụ khác và không có căn cứ để giữ, người nhận phải hoàn trả khoản đã nhận trùng.",
    )


def _family_property(assertion: str, facts: tuple[_ExamFact, ...]) -> CivilTest | None:
    text = " ".join((*(fact.normalized for fact in facts), assertion))
    property_facts = " ".join(fact.normalized for fact in facts) if facts else assertion
    joint_property = re.search(
        r"\b(?:tai san chung|cung (?:dong gop|gop tien)|cac thanh vien (?:gop tien|gop von|dong gop))\b", property_facts,
    )
    category = re.search(rf"\b(?:bat dong san|dong san co dang ky|{_PRIMARY_INCOME})\b", property_facts)
    dispose = re.search(r"\b(?:ban|dinh doat|chuyen nhuong|tang cho)\b", assertion)
    if not (joint_property and category and dispose):
        return None
    if re.search(
        r"\b(?:tai san rieng|tai san chung cua vo chong|tai san cua doanh nghiep|"
        r"chua thanh nien|mat nang luc|han che nang luc|luat khac cho phep|"
        r"khong (?:phai )?(?:la )?nguon thu nhap|khong (?:co|du|day du) nang luc hanh vi dan su)\b",
        text,
    ):
        return None
    if re.search(r"\b(?:chu ky|(?:phai|can|deu|bat buoc) (?:truc tiep |dich than |tu minh )?ky)\b", assertion):
        return None
    if not ("gia dinh" in text and "thanh nien" in text and re.search(rf"\b{_FULL_CAPACITY}\b", text)):
        return None
    unanimous = re.search(r"\b(?:tat ca|toan the) (?:cac )?thanh vien\b", assertion)
    majority_is_enough = re.search(
        r"\b(?:chi can .{0,25}da so|da so .{0,75}(?:la du|du de)|da du de .{0,35}\bdu .{0,35}phan doi)\b",
        assertion,
    )
    no_other_law = re.search(r"\b(?:khong co luat (?:khac )?quy dinh|tru (?:truong hop )?luat co quy dinh khac)\b", text)
    if majority_is_enough and not re.search(r"\b(?:khong du|khong the|chua du)\b", assertion):
        conclusion = False
    elif (
        unanimous and no_other_law and "thanh nien" in assertion and re.search(rf"\b{_FULL_CAPACITY}\b", assertion)
        and re.search(r"\b(?:phai co|can co|can su)\b", assertion)
        and not re.search(r"\b(?:khong phai co|khong can|khong bat buoc)\b", assertion)
    ):
        conclusion = True
    else:
        return None

    application = ""
    income_assets = [(fact, match) for fact in facts if (match := _INCOME_ASSET.search(fact.normalized))]
    if len(income_assets) > 1:
        return None
    if income_assets:
        fact, match = income_assets[0]
        item = re.split(r"\b(?:du|mac du|khi|neu|vi)\b", assertion[dispose.end():].strip(), maxsplit=1)[0].strip()
        if item and item not in ("tai san", "tai san nay", "tai san do") and not (
            item == match["asset"] or match["asset"].startswith(f"{item} ")
        ):
            return None
        asset = fact.phrase(match, "asset")
        if asset:
            application = f"Trong tình huống này, {asset} do các thành viên cùng tạo lập và là nguồn thu nhập chủ yếu của gia đình. "
            if not conclusion and "thanh vien con lai phan doi" in assertion:
                application += (
                    "Vì thành viên còn lại phản đối, gia đình còn thiếu sự thỏa thuận "
                    "của một người thuộc nhóm đủ điều kiện."
                )
    if not application and not conclusion:
        application = "Sự đồng ý của đa số chưa đủ nếu còn thành viên đủ điều kiện phản đối."

    return CivilTest(
        212, conclusion,
        "Tài sản do các thành viên gia đình cùng sống chung đóng góp hoặc cùng tạo lập là tài sản chung của họ. "
        "Định đoạt tài sản chung là bất động sản, động sản có đăng ký hoặc nguồn thu nhập chủ yếu của gia đình "
        "cần sự thỏa thuận của tất cả thành viên gia đình đã thành niên và có đầy đủ năng lực hành vi dân sự, "
        "trừ trường hợp luật có quy định khác."
        + (f" {application.rstrip()}" if application else ""),
        "Một gia đình dùng máy bơm nước góp chung để tạo nguồn thu nhập chủ yếu. Nếu một thành viên đã thành niên "
        "và có đầy đủ năng lực hành vi dân sự phản đối, sự đồng ý của các thành viên còn lại chưa đủ để bán máy "
        "khi luật không có quy định khác.",
        additional_sources=((212, 1),),
    )


def _deceit_and_invalidity(assertion: str, facts: tuple[str, ...]) -> CivilTest | None:
    text = " ".join((*facts, assertion))
    if not all(part in text for part in ("giao dich dan su", "bi lua doi", "vo hieu")):
        return None
    if re.search(
        r"\b(?:dieu cam|dao duc xa hoi|gia tao|de doa|cuong ep|nguoi thu ba ngay tinh|"
        r"nham lan|bat dau lai thoi hieu|gian doan)\b", text,
    ):
        return None

    request = re.search(r"\byeu cau.{0,10}\btoa an tuyen bo\b", assertion)
    automatic = re.search(r"\b(?:duong nhien|tu dong|mac nhien) vo hieu\b", assertion)
    qualified = re.search(r"\bkhong (?:can|duong nhien|mac nhien|tu dong)\b", assertion)
    duration = re.search(r"\b(?:2|02|hai) nam\b", assertion)
    knows = re.search(r"\b(?:biet hoac phai biet|biet hay phai biet)\b", assertion)
    signed = re.search(r"\b(?:tu ngay|ke tu ngay) (?:ky|xac lap|giao ket) (?:giao dich|hop dong)\b", assertion)

    discusses_time_limit = re.match(r"^(?:thoi hieu|(?:nguoi|ben) bi lua doi co quyen)\b", assertion)
    if discusses_time_limit and request and duration and (bool(knows) != bool(signed)) and not qualified:
        article, clause, conclusion = 132, 1, bool(knows)
        additional_sources = ((127, None), (132, 2))
    elif automatic and (not request or qualified):
        article, clause, conclusion = 127, None, bool(re.search(
            r"\bkhong (?:duong nhien|tu dong|mac nhien) vo hieu\b", assertion,
        ))
        additional_sources = ((132, 1), (132, 2))
    else:
        return None

    return CivilTest(
        article, conclusion,
        "Bên xác lập giao dịch do bị lừa dối có quyền yêu cầu Tòa án tuyên bố giao dịch vô hiệu theo Điều 127. Điểm b khoản 1 Điều 132 tính hai năm từ ngày người bị lừa dối biết hoặc phải biết giao dịch được xác lập do bị lừa dối. Theo khoản 2 Điều 132, khi hết thời hiệu này mà không có yêu cầu tuyên bố vô hiệu thì giao dịch có hiệu lực.",
        "Một người ký hợp đồng ngày 5 tháng 3. Đến ngày 5 tháng 5 người đó mới biết và trước đó cũng không phải biết mình bị lừa để ký. Mốc tính hai năm là ngày 5 tháng 5. Bên bị lừa dối có quyền yêu cầu Tòa án tuyên bố vô hiệu trong thời hiệu này.",
        clause=clause, additional_sources=additional_sources,
    )



_QUESTION_INTRODUCTION = re.compile(
    r"^(?:nhan dinh(?: (?:sau(?: day)?|nay|tren))? )?(?:dung hay sai|dung sai|sai hay dung)"
    r"(?: theo (?:blds|bo luat dan su)(?: nam)? 2015)?(?: va giai thich)?$"
)
_FOLLOWING_INSTRUCTION = re.compile(
    r"^(?:(?:hay |vui long )?giai thich(?:(?: bang | theo )(?:blds|bo luat dan su)(?: nam)? 2015)?"
    r"(?: va (?:cho|neu) (?:mot )?(?:phan )?vi du(?: ngan)?)?|cho (?:mot )?vi du(?: ngan)?)$"
)
_FORM_EXAMPLE_REQUEST = re.compile(
    r"(?:hay |vui long )?(?:neu|chi ro) can cu(?: phap ly)?"
    r"(?: va (?:neu |cho )?(?:mot )?(?:phan )?vi du(?: ngan| cu the)?)?"
)
_EXCEPTION_ASSUMPTION = re.compile(
    r"^(?:gia su|gia dinh) khong (?:co luat khac quy dinh|thuoc dieu 236(?: (?:blds|bo luat dan su)(?: nam)? 2015)?)$"
)
_CONTINUATIONS = {
    149: re.compile(r"^(?:phai|can|can phai) co yeu cau .{0,50}truoc khi toa an (?:cap )?so tham (?:ra|tuyen) .+$"),
    351: re.compile(r"^(?:phap luat dan su|blds) (?:khong )?cho phep ap dung thoa thuan nay(?: doi voi .+)?$"),
}


def _split_exam_statement(raw_query: str) -> tuple[tuple[_ExamFact, ...], tuple[_ExamFact, ...]] | None:
    """Separate a clearly marked assertion from its facts and optional instructions."""
    parts = []
    for part in _SENTENCE_END.split(raw_query):
        before, colon, after = part.partition(":")
        sections = (before, after) if colon and _QUESTION_INTRODUCTION.fullmatch(normalize_for_search(before)) else (part,)
        parts.extend(
            _ExamFact(section, normalized) for section in sections
            if (normalized := normalize_for_search(section)) and not _FOLLOWING_INSTRUCTION.fullmatch(normalized)
        )
    if parts and re.fullmatch(r"(?:(?:hay|vui long) )?(?:neu|cho|lay) (?:mot )?phan vi du", parts[-1].normalized):
        parts.pop()
    intros = [index for index, part in enumerate(parts) if _QUESTION_INTRODUCTION.fullmatch(part.normalized)]
    if len(intros) > 1:
        return None
    start = intros[0] if intros else -1
    return tuple(parts[:max(start, 0)]), tuple(parts[start + 1:])


_COLLATERAL_COMPARISON = re.compile(
    r"(?:(?:hay |vui long )?(?:minh hoa|(?:neu|cho|lay) (?:mot )?vi du)(?: de)? "
    r"(?:(?:diem|su) khac biet voi|diem phan biet voi|phan biet voi|su khac nhau voi) )"
    r"(?P<kind>cam co|the chap)(?: tai san)?"
)


def _single_exam_claim(parsed: ParsedQuery, assertion: str) -> bool:
    if parsed.has_quoted_provision:
        # The format for a quoted exam claim starts with an explicit question.
        # Quoted excerpts supplied as legal authority do not establish the claim.
        quotes = list(_QUOTED.finditer(parsed.raw_query))
        if len(quotes) != 1:
            return False
        quote = quotes[0]
        prefix = normalize_for_search(parsed.raw_query[:quote.start()])
        if (
            not _QUESTION_INTRODUCTION.fullmatch(prefix)
            or normalize_for_search(quote[0][1:-1]) != assertion
        ):
            return False
    return True


_SUBLEASE_ACTION = (
    r"(?:cho nguoi khac thue lai|cho thue lai)"
    r"(?: tai san(?: ma minh da thue| minh da thue| da thue)?)?"
)
_SUBLEASE_PERMISSION_WITHOUT_CONSENT = re.compile(
    rf"(?:he )?ben thue (?:muon {_SUBLEASE_ACTION} thi )?"
    rf"(?:(?:van|luon|mac nhien) )?(?:duoc(?: quyen)?|co quyen|co the) {_SUBLEASE_ACTION}(?: ngay)? "
    r"(?:(?:du|cho du|mac du|ngay ca khi|ke ca khi|khi|ma) ben cho thue (?:chua|khong) dong y"
    r"|khong can (?:su )?dong y cua ben cho thue)"
)
_SUBLEASE_REQUEST = re.compile(
    r"(?:(?:hay|vui long) )?(?:neu|chi ro) can cu(?: phap ly)?"
    r"(?: va (?:neu |cho )?(?:ngoai le|(?:mot )?(?:phan )?vi du(?: cu the)?))?"
)
_SUBLEASE_ISSUE = (
    "Theo Điều 475 BLDS 2015, chỉ được cho thuê lại tài sản đã thuê khi bên cho thuê đồng ý."
)


def sublease_decision(
    question: str, evidence: Sequence[RetrievedDoc], as_of: date,
) -> CivilTest | None:
    """Resolve a single, generic subletting proposition against the full unnumbered article."""
    parsed = parse_legal_query(question, mode=ArchetypeMode.TRUE_FALSE)
    if (
        parsed.historical_laws or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLDS2015"} or parsed.citations
        or contains_message_control(question)
        or not re.match(r"^\s*(?:đúng hay sai|đúng sai|sai hay đúng)\s*[:?]", question, re.IGNORECASE)
    ):
        return None
    split = _split_exam_statement(question)
    if split is None:
        return None
    facts, statements = split
    if facts or not (1 <= len(statements) <= 2):
        return None
    assertion = statements[0].normalized
    if (
        not _single_exam_claim(parsed, assertion)
        or not _SUBLEASE_PERMISSION_WITHOUT_CONSENT.fullmatch(assertion)
        or (len(statements) == 2 and not _SUBLEASE_REQUEST.fullmatch(statements[1].normalized))
    ):
        return None
    if not any(
        _supports(doc, 475, None) and applicability(doc, as_of) == "active_in_snapshot"
        for doc in evidence
    ):
        return None
    return CivilTest(
        475, False, _SUBLEASE_ISSUE + " Bên thuê muốn cho thuê lại cũng phải đáp ứng điều kiện này.",
        "Lan thuê một chiếc xe máy của Minh. Minh từ chối cho thuê lại, nên Lan không được tự ý "
        "cho người khác thuê lại chiếc xe đó.",
        clause=None,
    )


def sublease_draft_issue(answer: str) -> str | None:
    """Detect an affirmative verdict or an explicit opposite permission."""
    body = _QUOTED.sub(" trich dan ", answer)
    statements = [norm for text in _SENTENCE_END.split(body) if (norm := normalize_for_search(text))]
    if statements:
        leading = re.sub(r"^(?:dung hay sai|dung sai|sai hay dung) ", "", statements[0])
        opening = _OPENING.match(leading)
        if opening and _verdict(opening):
            return _SUBLEASE_ISSUE
    for statement in statements:
        claim = re.sub(r"^(?:(?:theo|can cu) )?(?:khoan \d+ )?dieu 475 (?:blds|bo luat dan su) 2015 (?:quy dinh )?", "", statement)
        if _SUBLEASE_PERMISSION_WITHOUT_CONSENT.fullmatch(claim):
            return _SUBLEASE_ISSUE
    return None


_SUBLEASE_LOAN_ISSUE = (
    "Phân biệt hợp đồng thuê và hợp đồng mượn. Không dùng quy định về quyền bên cho mượn "
    "làm căn cứ cho bên cho thuê. Đối chiếu điều kiện cho thuê lại tại Điều 475 BLDS 2015."
)


def sublease_loan_issue(answer: str) -> str | None:
    """Check positive reliance on the lending rule, within the single sublease scope."""
    for sentence in _SENTENCE_END.split(_QUOTED.sub(" trich dan ", answer)):
        text = normalize_for_search(sentence)
        if not re.search(r"\bdieu 499\b", text):
            continue
        if re.search(
            r"\b(?:khong (?:the |duoc |nen )?(?:ap dung|dung|vien dan|dieu chinh|phai la can cu)"
            r"|khac voi|phan biet voi|khong lien quan)\b", text,
        ):
            continue
        if re.search(r"\b(?:ben cho thue|ben thue|cho thue lai|muon lai|ap dung cho hop dong thue)\b", text):
            return _SUBLEASE_LOAN_ISSUE
    return None


def sublease_citation_error(citations: list[dict], evidence: Sequence[RetrievedDoc]) -> bool:
    """Recover after one missing clause of an article already supplied to the model."""
    failed = [citation for citation in citations if not citation["verified"]]
    if len(failed) != 1:
        return False
    reference = failed[0]
    return (
        reference["reason"] == "MISSING_IN_CORPUS"
        and reference["law_code"] == "BLDS2015"
        and reference["clause_number"] is not None
        and any(
            doc.doc_type == "article" and doc.law_code == reference["law_code"]
            and doc.article_number == reference["article_number"]
            for doc in evidence
        )
    )



_AUTOMATIC_CIVIL_CLAIM = re.compile(
    r"(?:(?:trong|doi voi) (?:vu an|vu viec|tranh chap) dan su )?"
    r"(?:(?:khi|neu) (?:da )?het thoi hieu )?"
    r"toa an (?:se |phai |duoc )?(?:tu(?: dong|minh)?|duong nhien|mac nhien) ap dung "
    r"(?:quy dinh ve )?thoi hieu(?: (?:trong|cho|doi voi) (?:moi )?"
    r"(?:vu an|vu viec|tranh chap)(?: dan su)?)? "
    r"(?:khi|du|mac du|ke ca khi|ngay ca khi|cho du) "
    r"(?:(?:khong|chang) (?:co )?(?:ben nao|ai|duong su nao)|(?:cac ben|hai ben) deu khong) "
    r"yeu cau(?: ap dung thoi hieu)?"
)
_REQUEST_DEADLINE = re.compile(
    r"(?:hay |vui long )?(?:giai thich|neu|chi ro|cho biet) "
    r"(?:thoi diem|thoi han|moc thoi gian) (?:phai |can )?yeu cau(?: ap dung thoi hieu)?"
)


def _automatic_limitation_claim(parsed: ParsedQuery, facts, statements) -> CivilTest | None:
    if facts or len(statements) not in (1, 2):
        return None
    if len(statements) == 2 and not _REQUEST_DEADLINE.fullmatch(statements[1].normalized):
        return None
    assertion = statements[0].normalized
    if not _single_exam_claim(parsed, assertion) or not _AUTOMATIC_CIVIL_CLAIM.fullmatch(assertion):
        return None
    return _limitation_verdict(False)


_UNATTESTED_WILL_CLAIM = re.compile(
    r"di chuc (?:duoc |lap )?bang van ban (?:khong (?:co |duoc )?|thieu )"
    r"cong chung (?:(?:hoac|hay|va) (?:khong )?)?chung thuc (?:thi )?"
    r"(?:(?:luon|luon luon|duong nhien|mac nhien|luc nao cung) vo hieu|khong the hop phap)"
)
_WILL_EXAMPLE_REQUEST = re.compile(
    r"(?:hay |vui long )?(?:chi ro|neu|giai thich|trinh bay|cho|lay) ?"
    r"(?:(?:cac )?dieu kien(?: hop phap)?(?: va (?:neu |cho )?(?:mot )?(?:phan )?vi du)?"
    r"|(?:mot )?(?:phan )?vi du)?"
)


def _unattested_will_candidate(
    parsed: ParsedQuery, facts: tuple[_ExamFact, ...], statements: tuple[_ExamFact, ...],
) -> CivilTest | None:
    if facts or len(statements) not in (1, 2) or re.search(r"[¬≠=<>∧∨⇒]", parsed.raw_query):
        return None
    if len(statements) == 2 and not _WILL_EXAMPLE_REQUEST.fullmatch(statements[-1].normalized):
        return None
    assertion = statements[0].normalized
    if not _single_exam_claim(parsed, assertion) or not _UNATTESTED_WILL_CLAIM.fullmatch(assertion):
        return None
    return CivilTest(
        article=630,
        clause=4,
        conclusion=False,
        additional_sources=((630, 1), (630, 3), (633, None)),
        explanation=(
            "Di chúc bằng văn bản không có công chứng, chứng thực có thể hợp pháp khi đủ điều kiện "
            "tại khoản 1 Điều 630. Người lập phải minh mẫn, sáng suốt khi lập di chúc và không bị "
            "lừa dối, đe dọa, cưỡng ép. Nội dung không vi phạm điều cấm của luật, không trái đạo đức "
            "xã hội. Hình thức không trái quy định của luật. Riêng di chúc của người bị hạn chế về "
            "thể chất hoặc người không biết chữ phải do người làm chứng lập thành văn bản và phải "
            "có công chứng hoặc chứng thực theo khoản 3 Điều 630."
        ),
        counterexample=(
            "Một người thành niên biết chữ, minh mẫn và tự nguyện, tự viết và ký tên vào "
            "bản di chúc không có người làm chứng theo Điều 633. Bản di chúc có đủ nội dung "
            "theo luật và đáp ứng các điều kiện trên, nên vẫn có thể hợp pháp dù không được "
            "công chứng hoặc chứng thực."
        ),
    )


_WILL_LAWFUL_CONTENT_AND_FORM = re.compile(
    r"\bnoi dung va hinh thuc (?:cua di chuc )?(?:deu )?(?:phai )?(?:hop phap|dung luat)\b"
)
_WILL_NO_WITNESS = re.compile(r"\bkhong (?:co )?(?:nguoi lam chung|nhan chung)\b")
_WILL_OMITS_SELF_WRITING_OR_SIGNATURE = re.compile(
    r"\bkhong (?:can|bat buoc|phai)(?: phai)? (?:tu (?:tay )?viet|(?:tu )?ky(?: ten)?)\b"
)
_WILL_CONDITIONS = (
    (r"\b(?:minh man|sang suot|tinh tao)\b", "minh mẫn, sáng suốt khi lập"),
    (
        r"\b(?:tu nguyen|tu do y chi|khong (?:bi )?lua doi (?:bi )?de doa (?:hoac |va )?(?:bi )?cuong ep)\b",
        "tự nguyện, không bị lừa dối, đe dọa hoặc cưỡng ép",
    ),
    (
        r"\b(?:noi dung (?:cua )?(?:di chuc )?(?:phai |la )?(?:hop phap|phu hop (?:voi )?phap luat)"
        r"|khong (?:vi pham dieu cam(?: cua luat)?|trai dieu cam(?: cua luat)?).{0,65}"
        r"khong trai dao duc xa hoi)\b",
        "nội dung không vi phạm điều cấm của luật, không trái đạo đức xã hội",
    ),
    (
        r"\b(?:hinh thuc (?:cua )?(?:di chuc )?(?:phai )?"
        r"(?:hop phap|phu hop (?:voi )?(?:phap luat|quy dinh cua luat)|khong trai (?:phap luat|quy dinh cua luat))"
        r"|(?:dap ung|tuan thu|dung) (?:cac )?(?:dieu kien|quy dinh|yeu cau) ve hinh thuc)\b",
        "hình thức phù hợp quy định của luật",
    ),
)
_WILL_FALSE_SHORTCUT = re.compile(
    r"\b(?:chi can (?:tu )?ky(?: ten)? (?:vao (?:ban )?di chuc )?(?:la du|la hop phap)"
    r"|chi can (?:nguoi lap(?: di chuc)? )?(?:minh man|sang suot|tinh tao) .{0,75}"
    r"noi dung (?:hop phap|khong vi pham dieu cam)(?: la| thi| cung)?(?: duong nhien| duoc coi la)?"
    r" (?:du|hop phap|di chuc(?: se| duong nhien)? hop phap)"
    r"|khong (?:can|bat buoc|phai)(?: phai)? (?:tu nguyen|minh man|tinh tao)"
    r"|khong (?:can|bat buoc|phai)(?: phai)? (?:co )?(?:noi dung|hinh thuc) hop phap"
    r"|(?:du|ke ca|ngay ca) (?:thuoc )?(?:truong hop )?khoan 3 dieu 630 "
    r"(?:cung |van )?(?:khong can|khong phai|khong bat buoc) cong chung)\b"
)
_WILL_REJECTS_WRONG_RULE = re.compile(
    r"\b(?:la |thi )?(?:sai|khong dung|khong chinh xac)\b"
)


def will_form_explanation_issue(draft: str) -> str | None:
    """Review an answer already anchored to Article 630(4) and Article 633."""
    norm = normalize_for_search(draft)
    lawful_content_and_form = bool(_WILL_LAWFUL_CONTENT_AND_FORM.search(norm))
    missing = [condition for index, (pattern, condition) in enumerate(_WILL_CONDITIONS)
               if not (lawful_content_and_form and index >= 2) and not re.search(pattern, norm)]
    if missing:
        return "Khoản 4 Điều 630 BLDS 2015 dẫn chiếu đủ điều kiện khoản 1. Bổ sung " + ", ".join(missing) + "."
    for sentence in re.split(r"[.!?;]|\n\s*\n", draft):
        line = normalize_for_search(sentence)
        claims = list(_WILL_FALSE_SHORTCUT.finditer(line))
        if _WILL_NO_WITNESS.search(line):
            claims.extend(_WILL_OMITS_SELF_WRITING_OR_SIGNATURE.finditer(line))
        for claim in claims:
            before, after = line[:claim.start()].rstrip(), line[claim.end():].lstrip()
            if (_WILL_REJECTS_WRONG_RULE.match(after)
                    or re.search(r"\b(?:sai khi|khong dung khi|khong phai)$", before)):
                continue
            return (
                "Giữ đủ điều kiện khoản 1 và yêu cầu riêng của khoản 3 Điều 630 BLDS 2015. "
                "Theo Điều 633, người lập di chúc bằng văn bản không có người làm chứng phải tự viết và ký."
            )
    example = re.search(r"\b(?:phan vi du|vi du|gia su)\b(?P<text>.+)$", norm)
    if example and _WILL_NO_WITNESS.search(example["text"]):
        if not (re.search(r"\btu (?:tay )?viet\b", example["text"])
                and re.search(r"\b(?:ky (?:ten|vao|ban|di chuc)|tu ky)\b", example["text"])):
            return "Sửa phản ví dụ theo Điều 633 BLDS 2015. Người lập phải tự viết và ký vào bản di chúc."
    return None

_ALL_PARTIES = r"(?:(?:tat ca |ca )?(?:cac|hai) ben|moi ben)"
_CONSENT = r"(?:dong y|dong thuan|nhat tri|thong nhat)"
_OTHER_PARTY = r"(?:phia )?ben (?:con lai|kia|doi dien)"
_JOINT_REQUEST = re.compile(
    rf"\b(?:(?:phai|can|doi hoi|bat buoc) (?:dua (?:tren|vao) )?(?:co )?(?:su )?"
    rf"(?:{_CONSENT}|chu ky|yeu cau) (?:cua |tu ){_ALL_PARTIES}"
    rf"|{_ALL_PARTIES} (?:deu )?(?:phai|can) (?:theo quy dinh nay )?(?:cung )?(?:co )?(?:yeu cau|{_CONSENT})"
    rf"|(?:doi hoi|bat buoc|(?:phai|can) cho (?:toi khi|den khi)|chi ap dung (?:quy dinh ve )?thoi hieu (?:neu|khi)) "
    rf"{_ALL_PARTIES} (?:deu |cung )?(?:co )?(?:yeu cau|{_CONSENT})"
    rf"|(?:phai|can) (?:cho |co (?:su )?{_CONSENT} cua ){_OTHER_PARTY}(?: {_CONSENT})?"
    rf"|{_OTHER_PARTY} (?:con |cung )?(?:phai|can) {_CONSENT})\b"
)
_BENEFIT_RESTRICTION = re.compile(
    r"\b(?:chi (?:nguoi|ben) (?:duoc )?huong loi (?:moi )?(?:co quyen|duoc) yeu cau"
    r"|chi (?:co quyen|duoc) yeu cau(?: ap dung thoi hieu)? (?:neu|khi) (?:ben do |minh )?"
    r"(?:duoc )?huong loi)\b"
)
_LATE_STAGE = (
    r"(?:(?:o|tai|trong|den) (?:cap |giai doan |phien toa |phien |phien xu )?phuc tham"
    r"|sau khi (?:toa an |toa )?(?:cap )?so tham (?:da )?(?:ra (?:ban an|quyet dinh)|tuyen an))"
)
_REQUEST_ACT = r"(?:dua ra |dua |neu |gui )?yeu cau(?: ap dung thoi hieu)?(?: lan dau(?: tien)?)?"
_PERMISSION = r"(?:co the|duoc(?: quyen)?|co quyen)"
_LATE_REQUEST = re.compile(
    rf"\b(?:{_PERMISSION} {_REQUEST_ACT} {_LATE_STAGE}"
    rf"|{_LATE_STAGE} (?:duong su |mot ben |cac ben )?(?:van )?{_PERMISSION} {_REQUEST_ACT}"
    rf"|{_REQUEST_ACT} {_LATE_STAGE} (?:van )?(?:hop le|dung han|duoc chap nhan))\b"
)
_AUTOMATIC_APPLICATION = re.compile(
    r"\b(?:tu(?: dong| minh)?|duong nhien|mac nhien) ap dung (?:quy dinh ve )?thoi hieu\b"
)
_NO_REQUEST = re.compile(
    r"\b(?:(?:khong|chang) (?:co )?(?:ben nao|ai|duong su nao) |"
    r"(?:cac ben|hai ben) (?:deu )?khong (?:co )?)yeu cau\b"
)
# Negation must govern the claim. A preceding fact such as "không còn thời hiệu" does not.
_REJECTS_REQUIREMENT = re.compile(
    r"\b(?:(?:khong|chang|chua)(?: he| the| nhat thiet| duoc(?: phep)?| phai cho den khi| can(?: phai)?| bat buoc| phai)?"
    r"(?: noi rang| cho rang| cho| tu)?|bac bo|sai (?:khi|o cho)(?: coi| cho rang)?(?: dieu kien la)?)$"
)
_REJECTS_AFTER = re.compile(
    r"^(?:(?:truoc khi|khi|du|neu) .{0,65} )?(?:la |thi )?(?:sai|khong dung|khong chinh xac|khong phu hop|khong hop le)\b"
)


def _limitation_asserted(line: str, claim: re.Match[str]) -> bool:
    before = line[:claim.start()].rstrip()
    after = line[claim.end():].lstrip()
    denied = bool(_REJECTS_REQUIREMENT.search(before))
    disputed = bool(_REJECTS_AFTER.match(after))
    # Reject affirmative errors and explicit refutations of a valid negation.
    return denied == disputed


def limitation_explanation_issue(draft: str) -> str | None:
    """Check explicit conditions in an answer already anchored to Article 149(2)."""
    for sentence in re.split(r"[.!?;]|\n\s*\n", draft):
        line = normalize_for_search(sentence)
        for claim in _JOINT_REQUEST.finditer(line):
            if re.match(r" (?:de |khi )?(?:chot |ky |dat )?(?:thoa thuan )?hoa giai\b", line[claim.end():]):
                continue
            if _limitation_asserted(line, claim):
                return (
                    "Khoản 2 Điều 149 BLDS 2015 cho phép một bên yêu cầu. "
                    "Bỏ điều kiện tất cả các bên đồng ý hoặc cùng yêu cầu. "
                    "Nêu rõ mốc trước khi Tòa án cấp sơ thẩm ra bản án, quyết định giải quyết vụ, việc."
                )
        if any(_limitation_asserted(line, claim) for claim in _BENEFIT_RESTRICTION.finditer(line)):
            return (
                "Khoản 2 Điều 149 BLDS 2015 phân biệt quyền yêu cầu của một bên hoặc các bên "
                "với quyền từ chối áp dụng thời hiệu của người được hưởng lợi."
            )
        if any(_limitation_asserted(line, claim) for claim in _LATE_REQUEST.finditer(line)):
            return (
                "Theo khoản 2 Điều 149 BLDS 2015, yêu cầu phải được đưa ra trước khi Tòa án cấp sơ thẩm "
                "ra bản án, quyết định giải quyết vụ, việc. Yêu cầu lần đầu ở phúc thẩm là quá muộn."
            )
        if _NO_REQUEST.search(line) and any(
            _limitation_asserted(line, claim) for claim in _AUTOMATIC_APPLICATION.finditer(line)
        ):
            return "Khoản 2 Điều 149 BLDS 2015 đòi hỏi yêu cầu đúng hạn của ít nhất một bên."
    return None


_MINOR_EXAMPLE_REQUEST = re.compile(
    r"(?:hay |vui long )?(?:neu|cho|lay|minh hoa) (?:mot )?"
    r"(?:ngoai le|vi du|phan vi du)(?: cu the)?"
)


def _minor_candidate(
    parsed: ParsedQuery, facts: tuple[_ExamFact, ...], statements: tuple[_ExamFact, ...],
) -> CivilTest | None:
    if facts or len(statements) not in (1, 2):
        return None
    if not re.search(r"\b(?:dung hay sai|dung sai|sai hay dung)\b", parsed.normalized_ascii):
        return None
    if re.search(r"[¬≠=<>∧∨⇒]", parsed.raw_query):
        return None
    if len(statements) == 2 and not _MINOR_EXAMPLE_REQUEST.fullmatch(statements[1].normalized):
        return None
    assertion = statements[0].normalized
    if not _single_exam_claim(parsed, assertion):
        return None
    return minor_transaction_test(assertion)


def _collateral_candidate(
    parsed: ParsedQuery, facts: tuple[_ExamFact, ...], statements: tuple[_ExamFact, ...],
) -> CivilTest | None:
    if facts or len(statements) not in (1, 2) or (len(statements) == 1 and not parsed.has_quoted_provision):
        return None
    if re.search(r"[¬≠=<>!∧∨⇒]", parsed.raw_query):
        return None
    assertion = statements[0].normalized
    if not _single_exam_claim(parsed, assertion):
        return None
    comparison = None
    if len(statements) == 2:
        match = _COLLATERAL_COMPARISON.fullmatch(statements[1].normalized)
        if not match:
            return None
        comparison = match["kind"]
    return collateral_transfer_proposition(assertion, comparison)


def _transaction_form_candidate(
    parsed: ParsedQuery, facts: tuple[_ExamFact, ...], statements: tuple[_ExamFact, ...],
) -> CivilTest | None:
    parts = facts + statements
    if parts and _FORM_EXAMPLE_REQUEST.fullmatch(parts[-1].normalized):
        parts = parts[:-1]
    if len(parts) != 1 or re.search(r"[¬≠=<>!∧∨⇒]", parsed.raw_query):
        return None
    assertion = parts[0].normalized
    if not _single_exam_claim(parsed, assertion):
        return None
    return conditional_transaction_form(assertion)


def _civil_test_candidate(parsed: ParsedQuery) -> CivilTest | None:
    if (
        parsed.mode != ArchetypeMode.TRUE_FALSE
        or parsed.historical_laws
        or parsed.out_of_corpus_law_mentioned
        or set(parsed.mentioned_laws) - {"BLDS2015"}
    ):
        return None
    if len(re.findall(r"\b(?:dung hay sai|dung sai|sai hay dung|nhan dinh (?:sau|tiep theo))\b", parsed.normalized_ascii)) > 2:
        return None
    if re.search(r"(?:^|\n)\s*(?:[2-9]\d*|[b-z])[).:]\s+", parsed.raw_query, re.IGNORECASE):
        return None

    split = _split_exam_statement(parsed.raw_query)
    if split is None:
        return None
    facts, statements = split
    candidate = (
        _collateral_candidate(parsed, facts, statements)
        or _minor_candidate(parsed, facts, statements)
        or _transaction_form_candidate(parsed, facts, statements)
        or _automatic_limitation_claim(parsed, facts, statements)
        or _unattested_will_candidate(parsed, facts, statements)
    )
    if candidate:
        if all(
            ref.law_code in (None, "BLDS2015") and any(
                ref.article_number == article and ref.clause_number in (None, clause)
                for article, clause in candidate.required_sources
            )
            for ref in parsed.citations
        ):
            return candidate
        return None
    if parsed.has_quoted_provision:
        return None
    # Keep a single preceding claim when the verdict question comes last.
    if len(facts) + len(statements) == 1 and not re.search(r"[¬≠=<>!∧∨⇒]", parsed.raw_query):
        single = (facts or statements)[0]
        explicit = bool(re.search(r"\b(?:dung hay sai|dung sai|sai hay dung)\b", parsed.normalized_ascii))
        direct = basic_proposition(single.normalized, explicit=explicit)
        if direct and all(
            ref.law_code in (None, "BLDS2015") and ref.article_number == direct.article
            and ref.clause_number in (None, direct.clause) for ref in parsed.citations
        ):
            return direct
    parts = tuple(part.normalized for part in statements)
    context = re.sub(r"\b(?:blds|bo luat dan su)(?: nam)? 2015\b", "blds", parsed.normalized_ascii)
    if not parts or re.search(
        r"\b(?:19\d{2}|200\d|201[0-6]|hop dong (?:lao dong|thuong mai|bao hiem)|"
        r"hanh chinh|to tung hinh su|mat khac|ngoai ra)\b", context,
    ):
        return None
    assertion = parts[0]
    after = parts[1:]
    if len(after) == 1 and _EXCEPTION_ASSUMPTION.fullmatch(after[0]):
        facts, after = (*facts, _ExamFact(after[0], after[0])), ()

    matches = scenario_decisions((*facts, *statements[:-1]), statements[-1])
    if re.search(r"\bdong thoi\b", context) and not matches:
        return None
    if not facts:
        for matcher in (
            _limitation, _force_majeure, _silence, _standard_contract, _reasonable_costs,
        ):
            if decision := matcher(" ".join(parts)):
                continuation = _CONTINUATIONS.get(decision.article)
                if not after or (len(after) == 1 and continuation and continuation.fullmatch(after[0])):
                    matches.append(decision)
    if not after:
        matches.extend(decision for decision in (
            _unjust_enrichment(assertion, facts),
            _family_property(assertion, facts),
            _deceit_and_invalidity(assertion, tuple(fact.normalized for fact in facts)),
        ) if decision is not None)
    if len(matches) != 1:
        return None

    decision = matches[0]
    allowed_citations = set(decision.required_sources)
    if decision.article == 579 and any(
        _EXCEPTION_ASSUMPTION.fullmatch(fact.normalized) and "dieu 236" in fact.normalized
        for fact in facts
    ):
        allowed_citations.add((236, None))
    if any(
        cited.law_code not in {None, "BLDS2015"}
        or not any(
            cited.article_number == article and (cited.clause_number is None or cited.clause_number == clause)
            for article, clause in allowed_citations
        )
        for cited in parsed.citations
    ):
        return None
    return decision


def civil_test_source_requirements(parsed: ParsedQuery) -> tuple[tuple[int, int | None], ...]:
    """Identify which BLDS clauses to retrieve for a recognized exam proposition."""
    candidate = _civil_test_candidate(parsed)
    return candidate.required_sources if candidate is not None else ()


def verified_civil_test(parsed: ParsedQuery, evidence: Sequence[RetrievedDoc]) -> CivilTest | None:
    decision = _civil_test_candidate(parsed)
    if decision is None:
        return None
    return decision if all(
        any(_supports(doc, article, clause) for doc in evidence) for article, clause in decision.required_sources
    ) else None
