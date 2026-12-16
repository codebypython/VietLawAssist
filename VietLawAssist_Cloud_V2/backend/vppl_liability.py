"""Check narrow VPPL liability assertions using the facts and supplied law."""

from calendar import monthrange
from collections.abc import Sequence
from datetime import date, timedelta
import re

from VietLawAssist_Cloud_V2.backend.source_provenance import applicability
from VietLawAssist_Cloud_V2.backend.traffic_signals import signal_issue
from VietLawAssist_Cloud_V2.backend.vppl_analysis import vppl_inferred_foresight_issue
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_DISCIPLINE = ("BLLD2019", 125)
_TORT = ("BLDS2015", 584)
_LABOUR_CONTEXT = re.compile(
    r"\b(?:noi quy lao dong|noi quy hop le|quan he lao dong|nguoi lao dong|nhan vien|"
    r"nguoi su dung lao dong|ky luat lao dong)\b"
)
_ADMIN_ASSERTION = re.compile(
    r"(?:^(?:vi pham )?hanh chinh\b|"
    r"\b(?:loai vi pham|day la|do la|thuoc loai|ket luan) (?:la )?"
    r"(?:mot )?(?:hanh vi )?(?:vi pham )?hanh chinh\b|"
    r"\bvi pham hanh chinh (?:theo|can cu)\b)"
)
_PAYMENT = re.compile(r"\b(?:phai|can|co nghia vu|buoc) (?:chiu trach nhiem )?boi thuong (?:toan bo )?thiet hai\b")
_NO_DAMAGE = re.compile(r"\b(?:khong (?:he )?gay|khong (?:he )?phat sinh) (?:bat ky )?thiet hai(?: nao)?$")
_MISTAKEN_TAKING = re.compile(r"\b(?:lay|cam|mang|nhan) nham\b")
_INTACT_RETURN = re.compile(r"\b(?:hoan tra|tra)(?: lai)? nguyen (?:trang|ven)$")
_RETURN_UNESTABLISHED = re.compile(
    r"\b(?:khong|chua|se|nen|can|phai|duoc yeu cau|de|noi|ke|khai|bao|cho biet|cho rang)\b"
)
_CONTRARY_DAMAGE = re.compile(
    r"\b(?:thiet hai|ton that|chi phi|boi thuong|mat tien|mat thu nhap|giam thu nhap|"
    r"khong the su dung|khong su dung duoc|hu hong|hong hoc|that lac|bi mat|bi hong|bi vo|"
    r"bi trom|vu viec khac|tinh huong khac|truong hop khac)\b"
)
_LOSS = re.compile(
    r"^(?:hau qua thiet hai )?(?:chiec|cai|mon|vat|tai san)\b.{0,100} \bbi (?:mat|that lac)$"
)
_QUALIFIED = re.compile(
    r"\b(?:neu|gia su|chi khi|khi co|tru truong hop|chi ap dung|vi du|"
    r"khong (?:phai|can|du|the|co can cu|cau thanh|thuoc|duoc xep)|"
    r"chua (?:du|the|ro|co can cu|cau thanh)|bac nhan dinh|"
    r"lieu|co the|noi rang|sai khi|la sai|khai rang|cho rang|can xem xet|"
    r"can kiem tra|kiem tra xem)\b"
)
_OTHER_AUTHORITY = re.compile(r"\b(?:nghi dinh|thong tu|quyet dinh|nghi quyet)\b")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|[\n;]+")


def _matching_source(
    evidence: Sequence[RetrievedDoc], reference: tuple[str, int], as_of: date, statutory_words: str,
) -> bool:
    law, number = reference
    return any(
        doc.doc_type == "article"
        and doc.law_code == law
        and doc.article_number == number
        and applicability(doc, as_of) == "active_in_snapshot"
        and statutory_words in normalize_for_search(doc.content)
        for doc in evidence
    )


def _asserts_under(sentence: str, pattern: re.Pattern[str], reference: tuple[str, int]) -> bool:
    plain = normalize_for_search(sentence)
    if "?" in sentence or not pattern.search(plain) or _QUALIFIED.search(plain):
        return False
    parsed = parse_legal_query(sentence)
    return (
        {(ref.law_code, ref.article_number) for ref in parsed.citations} == {reference}
        and set(parsed.mentioned_laws) <= {reference[0]}
        and not parsed.out_of_corpus_law_mentioned
        and not _OTHER_AUTHORITY.search(plain)
    )


def _property_facts(question: str) -> tuple[bool, bool]:
    """Distinguish an express lack of damage from an intact return alone."""
    facts = [normalize_for_search(sentence) for sentence in _SENTENCE.split(question)
             if "?" not in sentence]
    explicit = []
    for sentence in facts:
        if (absence := _NO_DAMAGE.search(sentence)) and not _QUALIFIED.search(sentence):
            if not _RETURN_UNESTABLISHED.search(sentence[:absence.start()]):
                explicit.append(sentence)
    remaining = [sentence for sentence in facts if sentence not in explicit]
    # Preserve the possibility of consequential loss, mixed facts, or a separate claim.
    if _CONTRARY_DAMAGE.search(" ".join(remaining)):
        return False, False
    intact = any(_INTACT_RETURN.search(sentence) and not _QUALIFIED.search(sentence)
                 and not _RETURN_UNESTABLISHED.search(sentence) for sentence in remaining)
    mistaken = any(_MISTAKEN_TAKING.search(sentence) and not _QUALIFIED.search(sentence)
                  for sentence in remaining)
    return bool(explicit), intact and mistaken


def _asserts_loss(sentence: str) -> bool:
    plain = normalize_for_search(sentence)
    return "?" not in sentence and bool(_LOSS.search(plain)) and not _QUALIFIED.search(plain)


_CONTRACT_DAMAGE = ("BLDS2015", 360)
_EMPLOYER_DAMAGE = ("BLDS2015", 600)
_ABSENCE = r"(?:tu y )?(?:bo|nghi)(?: viec| lam| ca)?"
_ONE_ABSENCE = re.compile(
    rf"\b{_ABSENCE} (?:chi |dung )?(?:mot|1) (?:ca|ngay)(?: (?:lam viec|lam|truc))?\b"
    r"|\b(?:chi |dung )?(?:mot|1) (?:ca|ngay)(?: (?:lam viec|lam|truc))? (?:tu y )?bi bo\b"
)
_OTHER_DISMISSAL_FACT = re.compile(
    r"\b(?:trom cap|tham o|danh bac|gay thuong tich|ma tuy|bi mat kinh doanh|"
    r"bi mat cong nghe|so huu tri tue|quay roi tinh duc|tai pham|chua xoa ky luat|"
    r"(?:de doa )?gay thiet hai (?:dac biet )?nghiem trong|"
    r"(?:(?:5|05|20|nam|hai muoi) ngay|[2-9] ca) (?:cong don|tu y|trong|lien tiep)|"
    r"truoc do.{0,36}(?:bo viec|bo ca|nghi viec|nghi lam)|"
    r"(?:bo|nghi)(?: viec| lam| ca)? them)\b"
)
_DISMISSAL = re.compile(
    r"\b(?:se bi|phai(?: bi)?|duoc|can|buoc phai|du can cu de) "
    r"(?:(?:xu ly )?ky luat )?sa thai\b"
    r"|^(?:ket luan )?sa thai (?:do|vi) (?:tu y )?(?:bo|nghi)\b"
    r"|\b(ap dung|xu ly bang) (?:hinh thuc (?:ky luat )?)?sa thai "
    r"(?:voi|doi voi) (?:nguoi lao dong|nhan vien|cong nhan)\b"
)
_DISMISSAL_SCOPE = re.compile(
    r"\b(?:nguong|dieu kien de|vi du|de nghi|yeu cau|quyet dinh tam dinh chi|"
    r"da (?:ap dung|xu ly bang) (?:hinh thuc (?:ky luat )?)?sa thai|"
    r"(?:khong|chua) (?:\w+ ){0,6}sa thai)\b"
)
_EXCLUDES_EXEMPTION = re.compile(
    r"\b(?:de (?:bai )?(?:da )?loai tru|khong co|loai tru|khong thuoc) "
    r"(?:(?:tinh tiet|can cu) [a-z ]{0,38} va )?(?:(?:moi|cac|bat ky) )?"
    r"(?:(?:can cu|truong hop|tinh tiet) )?mien (?:tru|trach nhiem)\b"
)
_VICTIM_FAULT = r"loi (?:cua )?(?:(?:ben|nguoi) bi (?:thiet hai|hai)|nan nhan)"
_IMPOSES_EXEMPTION = re.compile(
    rf"\b(?:dau hieu mien tru|can cu mien (?:tru|trach nhiem)) (?:la )?"
    rf"(?:thiet hai (?:phat sinh )?)?(?:hoan toan )?do {_VICTIM_FAULT}\b"
    rf"|\b(?:duoc mien (?:tru|trach nhiem)|khong (?:phai|can) boi thuong)"
    rf"\b.{{0,78}}\b(?:hoan toan )?do {_VICTIM_FAULT}\b"
    rf"|\b(?:thiet hai|hau qua|tai nan)(?: (?:phat sinh|xay ra))? hoan toan do {_VICTIM_FAULT}\b"
)
_EXEMPTION_SCOPE = re.compile(
    r"\b(?:khong co|chua du) (?:dau hieu|can cu|du kien)|"
    r"\b(?:khong duoc mien|chua duoc mien|de loai tru|de da loai tru|"
    r"khong hoan toan do|khong the ket luan)\b"
)
_UNRESOLVED_DAMAGE = re.compile(
    r"\b(?:chua (?:duoc )?(?:xac dinh|xac lap|chung minh)|chua ro|chua co "
    r"(?:bang chung|du kien|thong tin)(?: nao)? (?:ve|cho thay)|khong co)"
    r" (?:co |bat ky )?(?:thiet hai|ton that)(?: nao| thuc te| hay khong)*$"
)
_CONTRACT_CONTEXT = re.compile(r"\b(?:hop dong|vi pham nghia vu|ben co nghia vu)\b")
_WORKER = r"(?:cong nhan|nhan vien|nguoi lam cong|nguoi hoc nghe)"
_WORKER_PAYMENT = re.compile(
    rf"\b{_WORKER}\b(?: [a-z]+){{0,3}} (?:phai|can|co nghia vu) (?:truc tiep )?(?:chiu trach nhiem (?:truc tiep )?)?"
    r"boi thuong(?: (?:toan bo )?thiet hai)?\b"
)
_WORKER_IN_QUESTION = re.compile(rf"\b{_WORKER}\b")
_INDIVIDUAL_ACTIVITY = re.compile(
    r"\b(?:viec rieng|ngoai gio lam|khong (?:trong khi|phai) thuc hien cong viec duoc giao|"
    r"tu y lam viec ca nhan|khong lien quan den cong viec)\b"
)
_PAYMENT_TO_EMPLOYER = re.compile(r"\b(?:cho|lai cho) (?:cong ty|don vi|nguoi su dung lao dong|chu su dung)\b")
_PAYMENT_DENIED = re.compile(
    r"\b(?:khong|chua) (?:phai|can|co nghia vu) (?:truc tiep )?(?:chiu trach nhiem (?:truc tiep )?)?boi thuong\b"
)
_ATTRIBUTED = re.compile(r"\b(?:khai rang|noi rang|cho rang|yeu cau|lap luan rang|vien dan sai)\b")
_SAFE_CLAIM = re.compile(r"""[?“”‘’"]""")


def _asserted_claims(answer: str) -> list[str]:
    """Ignore quoted speech, code blocks, and questions in the advice."""
    claims = []
    fenced = False
    for line in answer.splitlines():
        stripped = line.strip()
        if stripped.startswith(("\x60\x60\x60", "~~~")):
            fenced = not fenced
            continue
        if fenced or stripped.startswith(">"):
            continue
        for fragment in _SENTENCE.split(line):
            plain = normalize_for_search(fragment)
            if plain and not (_SAFE_CLAIM.search(fragment) or _ATTRIBUTED.search(plain)):
                claims.append(plain)
    return claims


def _dismissal_issue(
    topic: str, claims: Sequence[str], evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    if (
        _LABOUR_CONTEXT.search(topic) and _ONE_ABSENCE.search(topic)
        and not _OTHER_DISMISSAL_FACT.search(topic)
        and any(
            _DISMISSAL.search(claim) and not _QUALIFIED.search(claim)
            and not _DISMISSAL_SCOPE.search(claim)
            for claim in claims
        )
        and _matching_source(
            evidence, _DISCIPLINE, as_of,
            "tu y bo viec 05 ngay cong don trong thoi han 30 ngay hoac 20 ngay cong don trong thoi han 365 ngay",
        )
    ):
        return (
            "Một ca hoặc một ngày vắng mặt chưa đủ ngưỡng tại khoản 4 Điều 125 Bộ luật Lao động. "
            "Ngưỡng là 05 ngày cộng dồn trong 30 ngày hoặc 20 ngày cộng dồn trong 365 ngày, "
            "không có lý do chính đáng. Xét nội quy hợp lệ, hình thức kỷ luật và thủ tục phù hợp "
            "với dữ kiện. Chỉ kết luận sa thải khi có căn cứ tương ứng."
        )
    return None


def _victim_exemption_issue(
    facts: Sequence[str], claims: Sequence[str], evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    if (
        any(_EXCLUDES_EXEMPTION.search(fact) and not _QUALIFIED.search(fact) for fact in facts)
        and any(
            _IMPOSES_EXEMPTION.search(claim) and not _QUALIFIED.search(claim)
            and not _EXEMPTION_SCOPE.search(claim)
            for claim in claims
        )
        and _matching_source(evidence, _TORT, as_of, "hoac hoan toan do loi cua ben bi thiet hai")
    ):
        return (
            "Đề đã loại trừ căn cứ miễn trách nhiệm. Khoản 2 Điều 584 Bộ luật Dân sự chỉ "
            "cho phép viện căn cứ lỗi của bên bị thiệt hại để miễn trách nhiệm khi thiệt hại "
            "hoàn toàn do lỗi của họ, còn tùy thỏa thuận và luật áp dụng. Việc không thấy "
            "cảnh báo tự nó chưa xác định lỗi. Giữ giả thiết đề và xét hành vi, thiệt hại, nhân quả."
        )
    return None


def _worker_payment_issue(
    topic: str, claims: Sequence[str], evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    if not (
        _WORKER_IN_QUESTION.search(topic) and not _INDIVIDUAL_ACTIVITY.search(topic)
        and any(
            _WORKER_PAYMENT.search(claim)
            and not any(check.search(claim) for check in (_QUALIFIED, _PAYMENT_DENIED, _PAYMENT_TO_EMPLOYER))
            for claim in claims
        )
        and _matching_source(
            evidence, _EMPLOYER_DAMAGE, as_of,
            "do nguoi lam cong nguoi hoc nghe gay ra trong khi thuc hien cong viec duoc giao",
        )
    ):
        return None
    return (
        "Đối chiếu Điều 600 Bộ luật Dân sự. Nếu thiệt hại do người làm công gây ra trong "
        "khi thực hiện công việc được giao, cá nhân hoặc pháp nhân sử dụng người làm công "
        "phải bồi thường và có thể yêu cầu người làm công có lỗi hoàn trả khoản tiền theo "
        "quy định. Hãy xác định điều kiện áp dụng và phân biệt người bồi thường cho nạn nhân "
        "với người hoàn trả theo quan hệ nội bộ."
    )


def _breach_damage_issue(
    topic: str, facts: Sequence[str], sentences: Sequence[str],
    evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    if (
        _CONTRACT_CONTEXT.search(topic) and any(_UNRESOLVED_DAMAGE.search(fact) for fact in facts)
        and any(_asserts_under(sentence, _PAYMENT, _CONTRACT_DAMAGE) for sentence in sentences)
        and _matching_source(evidence, _CONTRACT_DAMAGE, as_of, "co thiet hai do vi pham nghia vu gay ra")
    ):
        return (
            "Phân biệt việc vi phạm nghĩa vụ với trách nhiệm bồi thường. Điều 360 Bộ luật Dân sự "
            "yêu cầu xác định thiệt hại và quan hệ nhân quả với vi phạm, trừ khi thỏa thuận hoặc "
            "luật quy định khác. Nêu điều kiện còn thiếu thay vì khẳng định nghĩa vụ bồi thường."
        )
    return None



_RISK_FORESEEN = re.compile(
    r"\b(?:biet(?: ro)?|nhan thuc(?: duoc)?|thay truoc|luong truoc|du lieu)(?: rang)?"
    r" [a-z ]{0,80}\b(?:hau qua|rui ro|nguy co|co the (?:bi |gay |se )?(?:nga|vap|roi|hong|vo|bi thuong))\b"
)
_BELIEF_IN_PREVENTION = re.compile(
    r"\b(?:tin|cho rang)(?: rang)? [a-z ]{0,75}\b(?:du (?:de )?(?:ngan|bao ve|kiem soat)|"
    r"(?:co the|se) (?:ngan|bao ve|kiem soat)|(?:hau qua|rui ro|tai nan) (?:se )?khong xay ra)\b"
)
_AWARE_OF_DEADLINE = re.compile(
    r"\b(?:biet(?: ro)?|da nhan thong bao(?: rang)?|nhan thuc(?: ro)?) [a-z ]{0,65}"
    r"\b(?:den han|dung hen|dung ngay|dung lich|dung han)\b"
)
_DELAY_FOR_PURPOSE = re.compile(
    r"\b(?:giu(?: lai)?|tri hoan|(?:co tinh|quyet dinh|chu dong) khong (?:tra|giao|nop))"
    r" [a-z ]{1,65}\bde (?:[a-z]+ ){0,5}[a-z]+\b"
)
_DELAY_CLAIM = re.compile(
    r"\b(?:vo y (?:(?:vi|do) )?(?:qua tu tin|cau tha)|loi (?:la )?vo y)\b"
)
_OTHER_CONSEQUENCE = re.compile(
    r"\b(?:doi voi hau qua|muc do|muc nghiem trong|thiet bi hong|tai san hong|"
    r"gay thuong tich|mat thu nhap|mat doanh thu|mat loi nhuan|ve sau)\b"
)
_HARM_INTENT = re.compile(
    r"\b(?:mong muon|(?:chap nhan )?de mac|chap nhan) (?:cho )?"
    r"(?:hau qua|thiet hai|ton that|(?:viec )?(?:[a-z]+ ){1,7}(?:bi thuong|bi nga|mat (?:thu nhap|doanh thu)))\b"
)
_NO_FORESIGHT = re.compile(
    r"\b(?:khong|chua) (?:he )?(?:thay truoc|luong truoc|du lieu) (?:duoc )?"
    r"(?:rang )?(?:hau qua|nguy co|rui ro|viec [a-z ]{0,38}(?:bi nga|bi thuong))\b"
)
_ALTERNATE_SUBJECT = re.compile(
    r"\b(?:nguoi thu (?:hai|ba)|nguoi con lai|tung nguoi|tung chu the|"
    r"mot nguoi khac|hai nguoi (?:cung|deu)|ca hai deu)\b"
)
_REASONING_BOUNDARY = re.compile(r"\b(?:nhung|tuy nhien|trai lai|nguoc lai|con doi voi)\b")
_NONASSERTION = re.compile(
    r"\b(?:sai khi|bac (?:bo|nhan dinh|lap luan)\b|vi du|gia su|gia dinh|theo loi khai|"
    r"can xac minh|can lam ro|can kiem tra|lieu|chua ro|(?:khong|chua) (?:the|du can cu|"
    r"co can cu|du du kien|co du kien|co bang chung)(?: de| rang| cho thay)?|"
    r"khong co dau hieu|chua xac dinh)\b"
)
_DIRECT_NEGATION = re.compile(
    r"\b(?:khong|chang|chua)(?: (?:he|bao gio|nen|duoc(?: phep)?|phai|can|co nghia vu|the))*$"
)
_REJECTED_AFTER = re.compile(
    r"\b(?:la sai|la khong chinh xac|la khong dung|la thieu can cu|la khong phu hop)\b"
)
_AUTOMATIC_DAMAGES = re.compile(
    r"\b(?:(?:tu dong|duong nhien|mac nhien) (?:phai |duoc )?"
    r"(?:(?:an dinh|xac dinh|tinh|ap dung) (?:muc )?)?(?:trach nhiem )?boi thuong|"
    r"(?:muc |trach nhiem )?boi thuong (?:duoc |se )?(?:tu dong|duong nhien|mac nhien) "
    r"(?:an dinh|xac dinh|tinh|ap dung))\b"
)
_ALTERNATE_DAMAGE_RULE = re.compile(
    r"\b(?:theo|can cu|thuc hien|da co) (?:muc |noi dung )?thoa thuan|"
    r"\b(?:thoa thuan|luat quy dinh) (?:truoc|khac|cu the)\b"
)


_INTENT_AS_TO_BREACH = re.compile(
    r"\b(?:hinh thuc loi (?:la )?co y$|(?:co|la|the hien|cho thay|day la) (?:loi )?co y$|"
    r"(?:loi )?co y(?: (?:truc tiep|gian tiep))?$|"
    r"(?:co y|co chu y|co tinh) (?:the hien qua viec )?(?:vi pham|giu|tri hoan|khong (?:giao|tra|nop|thuc hien))\b|"
    r"(?:loi )?(?:co y|co chu y)(?: doi voi (?:viec |hanh vi )?)?"
    r" [a-z ]{0,28}\b(?:vi pham nghia vu|vi pham thoi han|giao tre|qua han|dung han))\b"
)
_INTENT_ONLY_ABOUT_DAMAGE = re.compile(
    r"\b(?:doi voi (?:hau qua|thiet hai|chi phi)|"
    r"co y (?:cua )?(?:ben mua|ben bi thiet hai)|"
    r"(?:co y|co chu y) (?:gay thiet hai|gay ton that|lam hong))\b"
)
_COST = re.compile(
    r"\b(?:chi phi|tien thue|tien mua|(?:thue|mua) (?:[a-z]+ ){1,6}thay the)\b"
)
_COST_CAUSE = re.compile(
    r"\b(?:nhan qua|nguyen nhan|dan den|gay ra|lam phat sinh|phat sinh do|do viec|"
    r"do (?:tra|giao|giu|vi pham|tri hoan))\b"
)
_CERTAINTY = re.compile(r"\b(?:tat yeu|chac chan|mac nhien|duong nhien|tu dong)\b")
_DENIES_CERTAINTY = re.compile(
    r"\b(?:khong phai (?:la )?(?:nguyen nhan|he qua)|"
    r"khong (?:the )?(?:coi|xem) .{1,50} (?:la )?(?:nguyen nhan|he qua))\b"
)
_STIPULATED_CAUSE = re.compile(
    r"\b(?:hai ben (?:thong nhat|thua nhan|xac nhan)|"
    r"(?:giam dinh|bien ban|ket luan|de bai) (?:da )?(?:ket luan|xac nhan|xac dinh|neu ro)|"
    r"hoan toan do)\b"
)
_EXPLICIT_COST_CAUSE = re.compile(
    r"\b(?:vi|do) (?:viec )?(?:giu|tra|giao|vi pham nghia vu|tri hoan)"
    r" [a-z ]{1,40} (?:da |phai |phat sinh )?(?:thue|mua|chi phi)\b"
)
_TRANSACTION = (
    r"(?:\b(?:giao dich|hop dong) (?:da |duoc |da duoc )?(?:xac lap|giao ket|ky(?: ket)?)\b|"
    r"\b(?:xac lap|giao ket|ky(?: ket)?) (?:giao dich|hop dong)\b|\bgiao ket\b)"
)
_CALENDAR = (
    r"(?:(?:ngay )?(?:\d{1,2} thang \d{1,2}(?: nam)? \d{4}|\d{1,2} \d{1,2} \d{4}|"
    r"\d{4} \d{1,2} \d{1,2})|thang \d{1,2}(?: nam)? \d{4}|nam \d{4})"
)
_TRANSACTION_DATE = re.compile(
    rf"(?:{_TRANSACTION} (?:vao |trong )?(?P<after_offset>sau |truoc |tu )?(?P<after>{_CALENDAR})\b"
    rf"|\b(?P<before_offset>sau |truoc |tu )?(?P<before>{_CALENDAR}) "
    rf"(?:cac ben |hai ben |cac chu the )?(?:da )?{_TRANSACTION})"
)


def _nonassertive_prefix(prefix: str) -> bool:
    return bool(
        _NONASSERTION.search(prefix)
        or _DIRECT_NEGATION.search(prefix)
        or re.search(r"\bneu\b", prefix)
    )


def _asserts_scoped(claim: str, pattern: re.Pattern[str]) -> bool:
    """Keep negation local and retain an explicit assertion after an adversative."""
    if _REJECTED_AFTER.search(claim):
        return False
    if re.match(r"^(?:neu|gia su|gia dinh)\b", claim):
        return False
    for clause in _REASONING_BOUNDARY.split(claim):
        for match in pattern.finditer(clause):
            prefix = clause[:match.start()].rstrip()
            if _nonassertive_prefix(prefix):
                continue
            return True
    return False


def _subjective_fault_issue(topic: str, facts: Sequence[str], claims: Sequence[str]) -> str | None:
    """Use explicit risk awareness, prevention belief or deliberate delay as anchors."""
    if _ALTERNATE_SUBJECT.search(topic):
        return None
    established_harm_intent = any(_asserts_scoped(fact, _HARM_INTENT) for fact in facts)
    prevention = any(
        _asserts_scoped(fact, _RISK_FORESEEN) and _asserts_scoped(fact, _BELIEF_IN_PREVENTION)
        for fact in facts
    )
    if prevention and not established_harm_intent:
        if any(
            _asserts_scoped(claim, _HARM_INTENT) or _asserts_scoped(claim, _NO_FORESIGHT)
            for claim in claims
        ):
            return (
                "Phân tích lỗi vô ý vì quá tự tin theo đúng dữ kiện. Lý trí — đã thấy trước "
                "nguy cơ. Ý chí — tin có thể ngăn ngừa hậu quả hoặc tin hậu quả sẽ không xảy ra. "
                "Tách ý định thực hiện thao tác với ý chí đối với hậu quả. Bỏ nhận định chưa thấy "
                "trước hoặc mong muốn, để mặc hậu quả khi đề không cho dữ kiện đó."
            )
    deliberate_delay = _CONTRACT_CONTEXT.search(topic) and any(
        _asserts_scoped(fact, _AWARE_OF_DEADLINE) and _asserts_scoped(fact, _DELAY_FOR_PURPOSE)
        for fact in facts
    )
    deliberate_fault_is_missing = (
        # Scope omissions to complete analyses. A reply focused on a single
        # element can legitimately discuss just the actor's attitude to harm.
        all(any(label in claim for claim in claims) for label in ("ly tri", "y chi"))
        and any("mat chu quan" in claim for claim in claims)
        and not any(
            _asserts_scoped(claim, _INTENT_AS_TO_BREACH)
            and not _INTENT_ONLY_ABOUT_DAMAGE.search(claim)
            for claim in claims
        )
    )
    if deliberate_delay and (deliberate_fault_is_missing or any(
        (_asserts_scoped(claim, _DELAY_CLAIM) and not _OTHER_CONSEQUENCE.search(claim))
        or (not established_harm_intent and _asserts_scoped(claim, _HARM_INTENT))
        for claim in claims
    )):
        return (
            "Đề đã nêu chủ thể biết hạn và chủ động giữ lại hoặc trì hoãn vì mục đích khác. "
            "Hãy xác định ý chí đối với việc vi phạm nghĩa vụ và kết luận việc chậm thực hiện có chủ ý. "
            "Đánh giá riêng hậu quả phát sinh. "
            "Chỉ gán mong muốn hay chấp nhận hậu quả khi dữ kiện chứng minh trạng thái tâm lý đó."
        )
    return None


def _automatic_damage_issue(
    topic: str, claims: Sequence[str], evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    if (
        _CONTRACT_CONTEXT.search(topic)
        and not _ALTERNATE_DAMAGE_RULE.search(topic)
        and any(_asserts_scoped(claim, _AUTOMATIC_DAMAGES)
                and not _ALTERNATE_DAMAGE_RULE.search(claim) for claim in claims)
        and _matching_source(evidence, _CONTRACT_DAMAGE, as_of, "co thiet hai do vi pham nghia vu gay ra")
    ):
        return (
            "Điều 360 Bộ luật Dân sự yêu cầu đối chiếu thiệt hại thực tế và nhân quả giữa "
            "vi phạm nghĩa vụ với từng khoản thiệt hại, trừ khi có thỏa thuận hoặc luật quy định khác. "
            "Nêu khoản thiệt hại cần chứng minh và căn cứ xác định mức bồi thường. "
            "Bỏ kết luận mức bồi thường tự động phát sinh."
        )
    return None


def _unproved_cost_causation_issue(
    topic: str, facts: Sequence[str], claims: Sequence[str],
    evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    if not _CONTRACT_CONTEXT.search(topic) or not _COST.search(topic):
        return None
    for fact in facts:
        if _COST.search(fact) and (
            _asserts_scoped(fact, _EXPLICIT_COST_CAUSE)
            or (_COST_CAUSE.search(fact) and _asserts_scoped(fact, _STIPULATED_CAUSE))
        ):
            return None
    if any(
        _COST.search(claim) and _COST_CAUSE.search(claim) and _asserts_scoped(claim, _CERTAINTY)
        and not _DENIES_CERTAINTY.search(claim)
        for claim in claims
    ) and _matching_source(evidence, _CONTRACT_DAMAGE, as_of, "co thiet hai do vi pham nghia vu gay ra"):
        return (
            "Điều 360 Bộ luật Dân sự yêu cầu chứng minh quan hệ nhân quả với khoản thiệt hại. "
            "Hãy kiểm tra chứng từ về chi phí và xác định chi phí có phát sinh do vi phạm nghĩa vụ "
            "hay không dựa vào dữ kiện của đề. Trình bày phần chưa xác lập dưới dạng điều kiện."
        )
    return None


def _calendar_interval(text: str, offset: str) -> tuple[date, date] | None:
    numbers = [int(word) for word in re.findall(r"\d+", text)]
    if len(numbers) == 3:
        if numbers[0] >= 1000:
            year, month, day = numbers
        else:
            day, month, year = numbers
    else:
        year = numbers[-1]
        month = numbers[0] if len(numbers) == 2 else 1
        day = 1
    try:
        start = date(year, month, day)
        if len(numbers) == 3:
            end = start
        elif len(numbers) == 2:
            end = date(year, month, monthrange(year, month)[1])
        else:
            end = date(year, 12, 31)
        if offset == "sau":
            return end + timedelta(days=1), date.max
        if offset == "truoc":
            return date.min, start - timedelta(days=1)
        if offset == "tu":
            return start, date.max
    except (ValueError, OverflowError):
        return None
    return start, end


def _transaction_timing(claims: Sequence[str]) -> list[tuple[date, date]]:
    ranges = []
    for claim in claims:
        for match in _TRANSACTION_DATE.finditer(claim):
            pattern = re.compile(r"\b" + re.escape(match.group()) + r"\b")
            if not _asserts_scoped(claim, pattern):
                continue
            text = match.group("before") or match.group("after")
            offset = (match.group("before_offset") or match.group("after_offset") or "").strip()
            if interval := _calendar_interval(text, offset):
                ranges.append(interval)
    return ranges


def _ungrounded_transaction_timing_issue(
    topic: str, facts: Sequence[str], claims: Sequence[str],
) -> str | None:
    if not (_CONTRACT_CONTEXT.search(topic) or re.search(r"\bgiao dich\b", topic)):
        return None
    asserted = _transaction_timing(claims)
    if not asserted:
        return None
    established = _transaction_timing(facts)
    # A date can be restated at lower precision, or as a bound it entails.
    if any(
        not any(start <= actual_start <= actual_end <= end for actual_start, actual_end in established)
        for start, end in asserted
    ):
        return (
            "Chỉ nêu ngày giao kết hoặc xác lập giao dịch khi đề đã cung cấp. "
            "Ngày hiệu lực của văn bản không xác định ngày giao kết. "
            "Nếu việc chọn luật phụ thuộc vào mốc chưa biết, nêu điều kiện tương ứng."
        )
    return None


_PROPERTY_ACTION = r"(?:lay|cam|mang|nhan)"
_PROPERTY_CLASSIFIER = r"(?:(?:mot )?(?:chiec|cai|mon|vat) )?"
_MISTAKEN_AS_OWN = re.compile(
    rf"\b{_PROPERTY_ACTION} nham {_PROPERTY_CLASSIFIER}"
    r"(?P<property>[a-z]+(?: [a-z]+){0,11}?) "
    r"(?:vi|do|boi) (?:nham )?tuong (?:(?:do|no|vat do|tai san do) )?"
    r"(?:la )?(?:(?:do|vat|tai san) )?cua minh\b"
)
_PROPERTY_DESCRIPTION = re.compile(r"\b(?:giong het|giong nhu|cua)\b")
_PROPERTY_HEDGE_WORDS = (
    r"co the|co kha nang|duoc cho la|noi|ke|khai|bao|cho biet|theo loi khai|"
    r"khong ro|khong chac|chua ro|khong cho biet|chua cho biet|sai neu"
)
_PROPERTY_HEDGE = re.compile(rf"\b(?:{_PROPERTY_HEDGE_WORDS}|dinh)\b")
_DIFFERENT_EVENT = re.compile(
    r"\b(?:vu (?:viec )?khac|tinh huong khac|truong hop khac|lan (?:thu hai|sau)|"
    r"tiep do|ve sau|sau do|sau khi|luc tra|khi tra|bay gio|luc nay)\b"
)
_COUNTER_ARGUMENT = re.compile(
    r"^(?:nhan dinh|ket luan|cach lap luan|lap luan) (?:do|tren|nay) "
    r"(?:la )?(?:sai|khong dung|khong chinh xac|khong co can cu|thieu can cu)\b"
)
_AT_OR_BEFORE_TAKING = re.compile(
    rf"\b(?:truoc khi|ngay khi|ngay luc|trong luc|luc|khi|tai thoi diem) "
    rf"(?:(?:anh|chi|nguoi nay|chu the) )?{_PROPERTY_ACTION}\b"
)
_FOUND_OUT_LATER = re.compile(
    r"\b(?:chi (?:biet|nhan thuc)|moi (?:biet|nhan thuc)|sau khi|ve sau|sau do|khi (?:phat hien|"
    r"kiem tra|quay lai|mo tui|duoc bao|duoc goi|duoc nhac))\b"
)
_CONTINUES_TAKING = re.compile(rf"\b(?:nhung )?van (?:co y |co tinh )?{_PROPERTY_ACTION}\b")
_RETURNED = re.compile(r"\b(?:hoan tra|tra)(?: lai)? ")
_RETURN_CONDITION = re.compile(r"\b(?:dinh|se|nen|can|phai|de|khong|chua|khong the|duoc yeu cau)$")


_CARELESS_FAULT = r"(?:loi )?vo y (?:(?:do|vi) )?cau tha"
_OVERCONFIDENT_FAULT = r"(?:loi )?vo y (?:(?:do|vi) )?qua tu tin"


def _fault_ruling(fault: str) -> re.Pattern[str]:
    return re.compile(
        rf"^(?:(?:\d+ )?(?:(?:dau hieu |phan loai |loai |ve )?loi(?: nay)?|"
        rf"mat chu quan|ket luan)(?: duoc xac dinh)?(?: la)? )?{fault}\b"
        rf"|^(?:loi )?loi trong truong hop nay la {fault}\b"
        rf"|\b(?:da|co|mac|pham|thuoc(?: loai| dang)?|day la|do la|"
        rf"loi(?: nay)?(?: duoc xac dinh)? la) {fault}\b"
    )


_CARELESS_RULING = _fault_ruling(_CARELESS_FAULT)
_OVERCONFIDENT_RULING = _fault_ruling(_OVERCONFIDENT_FAULT)
_FAULT_QUALIFIER = re.compile(
    r"\b(?:neu|gia su|gia dinh|chi khi|trong truong hop|"
    r"can (?:danh gia|xem xet|doi chieu)|chua (?:xac lap|chung minh)|"
    r"khong (?:nhat thiet|chung minh duoc|xac lap duoc|roi vao truong hop))\b"
    r"|\b(?:co the|co kha nang)(?: (?:da|se|bi|duoc))*$"
)
_FAULT_RULE_OR_HYPOTHESIS = re.compile(
    r"^(?:la (?:truong hop|khi|mot dang)|duoc hieu|co the|hay khong|neu|doi hoi|can co|"
    r"chi (?:khi|dat ra|co the|duoc|ap dung)|nay (?:co the|chi)|"
    r"can (?:danh gia|xem xet|doi chieu)|"
    r"theo .{0,50} (?:doi hoi|can|duoc hieu|la truong hop))\b"
)
_CARE_ACTION = (
    r"(?:thay truoc|luong truoc|du lieu|nhan biet|nhan ra|nhan thuc|phan biet|"
    r"biet|kiem tra|xac minh|doi chieu|doc (?:duoc |ro )?(?:ten|nhan|ma))"
)
_CARE_DUTY = re.compile(
    rf"\b(?:phai|bat buoc|co nghia vu|co trach nhiem) "
    rf"(?:va (?:dong thoi )?(?:co the|co kha nang) )?{_CARE_ACTION}\b"
)
_CARE_CAPACITY = re.compile(
    rf"\b(?:co the|co (?:du )?kha nang|du kha nang|du dieu kien) (?:de )?{_CARE_ACTION}\b"
)
_CARE_FACT_UNCERTAINTY = re.compile(
    r"\b(?:gia su|gia dinh|chi khi|trong truong hop|noi|ke|khai|bao|cho biet|"
    r"co the (?:phai|co nghia vu|co kha nang))\b"
)


def _has_care_fact(facts: Sequence[str], condition: re.Pattern[str], other_actor: re.Pattern[str]) -> bool:
    for fact in facts:
        if not _asserts_scoped(fact, condition):
            continue
        match = condition.search(fact)
        prefix = fact[:match.start()].rstrip()
        if not any(guard.search(prefix) for guard in (
            _CARE_FACT_UNCERTAINTY, _DIFFERENT_EVENT, other_actor,
        )):
            return True
    return False


def _asserts_property_fault(
    claim: str, ruling: re.Pattern[str], other_actor: re.Pattern[str],
) -> bool:
    match = ruling.search(claim)
    if not match or not _asserts_scoped(claim, ruling):
        return False
    prefix, suffix = claim[:match.start()].rstrip(), claim[match.end():].lstrip()
    return not (
        _FAULT_QUALIFIER.search(prefix)
        or _DIFFERENT_EVENT.search(prefix)
        or other_actor.search(prefix)
        or _FAULT_RULE_OR_HYPOTHESIS.search(suffix)
    )


def _original_property(facts: Sequence[str]) -> tuple[int, str, str] | None:
    """Extract only an explicit mistaken belief attached to a named item."""
    mentions = []
    for index, fact in enumerate(facts):
        if not _asserts_scoped(fact, _MISTAKEN_AS_OWN):
            continue
        for match in _MISTAKEN_AS_OWN.finditer(fact):
            prefix = fact[:match.start()].strip()
            if any(guard.search(prefix) for guard in (_PROPERTY_HEDGE, _DIFFERENT_EVENT, _DIRECT_NEGATION)):
                continue
            description = match["property"]
            property_name = _PROPERTY_DESCRIPTION.split(description, maxsplit=1)[0].strip()
            _, _, owner = description.partition(" cua ")
            if property_name and len(property_name.split()) <= 5:
                mentions.append((index, property_name, owner))
    if len(mentions) != 1:
        return None
    index, property_name, _ = mentions[0]
    item = rf"{_PROPERTY_CLASSIFIER}{re.escape(property_name)}\b"
    repeated_taking = re.compile(rf"\b{_PROPERTY_ACTION} (?:di )?{item}")
    if any(_asserts_scoped(fact, repeated_taking) for i, fact in enumerate(facts) if i != index):
        return None
    return mentions[0]


def _returned_same_item(facts: Sequence[str], index: int, item: str) -> bool:
    for local_index in range(index, min(index + 2, len(facts))):
        fact = facts[local_index]
        if not _asserts_scoped(fact, _RETURNED):
            continue
        for returned in _RETURNED.finditer(fact):
            prefix = fact[:returned.start()].strip()
            if _RETURN_CONDITION.search(prefix) or _PROPERTY_HEDGE.search(prefix):
                continue
            outcome = fact[returned.end():]
            if _DIFFERENT_EVENT.search(outcome):
                continue
            if re.fullmatch(rf"{item}(?: cua [a-z]+(?: [a-z]+){{0,3}})? nguyen (?:trang|ven)", outcome):
                return True
            if re.fullmatch(r"nguyen (?:trang|ven)", outcome) and (
                local_index == index or re.match(
                    r"^(?:(?:ngay )?(?:sau )?khi (?:biet|phat hien)(?: lay)? nham|"
                    r"(?:sau do|tiep do|roi))\b", prefix,
                )
            ):
                return True
    return False


_MISTAKE_DISCOVERY = re.compile(
    r"\b(?:biet|phat hien|nhan ra)(?: rang| la)?(?: minh)?(?: da)? "
    rf"(?:(?:{_PROPERTY_ACTION}) )?nham(?: lan)?\b"
)
_BELIEVED_OWN = re.compile(
    r"\b(?:tuong|nghi|tin)(?: rang)?(?: [a-z]+){0,9} (?:la )?cua minh\b"
)
_DISCOVERY_HEDGE = re.compile(
    rf"\b(?:{_PROPERTY_HEDGE_WORDS}|du dinh|du kien|cho rang|trong truong hop)\b"
    r"|(?<!\by )\bdinh\b"
    r"|\b(?:co y dinh|se|can|phai|nen)(?: (?:som|lai|tu|tu minh|ngay|kip|chac chan|cuoi cung))*$"
)
_DISCOVERY_CONDITION = re.compile(r"\b(?:neu|gia su|gia dinh|chi khi)\b")
_EARLY_DISCOVERY = re.compile(
    rf"\b(?:truoc khi|ngay khi|ngay luc|tai thoi diem) (?:[a-z]+ )?{_PROPERTY_ACTION}\b"
)
_RETURN_INTACT = r"nguyen (?:trang|ven)"
_RETURN_VERB = re.compile(r"\b(?:(?:hoan tra|tra)(?: lai)?|dua lai) ")
_UNCERTAIN_RETURN = re.compile(
    r"\b(?:du dinh|du kien|se|nen|can|phai|chua|khong|dinh|de)"
    r"(?: (?:duoc|lai|ngay|som))*$"
)
_THEFT = re.compile(r"\btrom cap\b")
_FULL_VPPL = ("xac dinh vi pham phap luat", "phan tich cau thanh", "xac dinh loai vi pham")


def _mentions_discovery(claims: Sequence[str], other_actor: re.Pattern[str]) -> bool:
    for claim in claims:
        if any(guard.search(claim) for guard in (
            _DISCOVERY_CONDITION, _EARLY_DISCOVERY, _REJECTED_AFTER,
        )):
            continue
        for clause in _REASONING_BOUNDARY.split(claim):
            for match in _MISTAKE_DISCOVERY.finditer(clause):
                prefix = clause[:match.start()].rstrip()
                # Apply the guards to the candidate itself. A noun such as
                # "ý định chiếm đoạt" does not qualify the discovery event.
                if not (
                    _nonassertive_prefix(prefix)
                    or _DISCOVERY_HEDGE.search(prefix)
                    or other_actor.search(prefix)
                ):
                    return True
    return False


def _mentions_initial_belief(claims: Sequence[str], other_actor: re.Pattern[str]) -> bool:
    return any(
        _asserts_scoped(claim, _BELIEVED_OWN)
        and not any(guard.search(claim[:match.start()].rstrip())
                    for guard in (_DIFFERENT_EVENT, _PROPERTY_HEDGE, other_actor))
        for claim in claims
        for match in _BELIEVED_OWN.finditer(claim)
    )


def _mentions_intact_return(
    claims: Sequence[str], item: str, other_actor: re.Pattern[str],
) -> bool:
    item_or_pronoun = rf"(?:{item}|tai san|do vat|no)(?: (?:do|nay))?"
    to_recipient = r"cho [a-z]+(?: [a-z]+){0,3}"
    details = re.compile(
        rf"(?:{item_or_pronoun} )?(?:{to_recipient} )?{_RETURN_INTACT}\b"
        rf"|{_RETURN_INTACT} {item_or_pronoun}\b"
    )
    return any(
        _asserts_scoped(claim, _RETURN_VERB)
        and not any(guard.search(claim[:match.start()].rstrip())
                    for guard in (_UNCERTAIN_RETURN, _PROPERTY_HEDGE, other_actor))
        and details.match(claim[match.end():])
        for claim in claims
        for match in _RETURN_VERB.finditer(claim)
    )


def _complete_property_analysis(claims: Sequence[str]) -> bool:
    return (
        all(any(section in claim for claim in claims) for section in _FULL_VPPL)
        or all(any(label in claim for claim in claims) for label in
               ("khach quan", "chu quan", "chu the", "khach the", "ly tri", "y chi"))
    )


def _other_property_actor(stated_owner: str) -> re.Pattern[str]:
    owner = "|" + re.escape(stated_owner) if stated_owner and stated_owner != "nguoi khac" else ""
    return re.compile(
        rf"\b(?:chu so huu|chu tai san|nguoi chung kien|nguoi quan kho{owner})"
        r"(?: (?:da|van|cung))?$"
    )


def _property_fact_issue(facts: Sequence[str], claims: Sequence[str]) -> str | None:
    """Compare the actor's awareness and the same item's outcome with explicit facts."""
    anchor = _original_property(facts)
    if anchor is None:
        return None
    fact_index, property_name, stated_owner = anchor
    item = rf"{_PROPERTY_CLASSIFIER}{re.escape(property_name)}\b"
    owner = "nguoi khac" if not stated_owner else rf"(?:nguoi khac|{re.escape(stated_owner)})"
    actor_taking = rf"minh (?:dang |da )?{_PROPERTY_ACTION}"
    ownership = re.compile(
        r"\b(?:biet(?: ro)?|nhan thuc(?: duoc| ro)?)(?: rang)? "
        rf"{item}(?: (?:do|no))?(?: {actor_taking})? (?:la cua {owner}|khong phai (?:la )?cua minh)\b"
    )
    item_loss = rf"{item}(?: cua {owner})? (?:da )?bi (?:mat|that lac)\b"
    stated_loss = re.compile(rf"{item_loss}|\b(?:lam|danh) mat {item}(?: cua {owner})?")
    other_actor = _other_property_actor(stated_owner)
    returned = _returned_same_item(facts, fact_index, item) and not any(
        _asserts_scoped(fact, stated_loss) for fact in facts
    )
    loss_claim = re.compile(rf"^(?:(?:hau qua(?: thiet hai)?|khach quan|thiet hai|can cu) )?{item_loss}$")
    wrong_knowledge = False
    wrong_loss = False
    careless_fault_asserted = False
    overconfidence_asserted = False
    for index, claim in enumerate(claims):
        if index + 1 < len(claims) and _COUNTER_ARGUMENT.match(claims[index + 1]):
            continue
        careless_fault_asserted |= _asserts_property_fault(claim, _CARELESS_RULING, other_actor)
        overconfidence_asserted |= _asserts_property_fault(claim, _OVERCONFIDENT_RULING, other_actor)
        aware = ownership.search(claim)
        if aware:
            prefix, suffix = claim[:aware.start()].rstrip(), claim[aware.end():].lstrip()
            if (
                _asserts_scoped(claim, ownership)
                and not any(pattern.search(prefix) for pattern in (_PROPERTY_HEDGE, _DIFFERENT_EVENT, other_actor))
                and not _FOUND_OUT_LATER.search(" ".join((prefix, suffix)))
                and (
                    _AT_OR_BEFORE_TAKING.search(claim)
                    or _CONTINUES_TAKING.search(suffix)
                    or claim.startswith("ly tri ")
                    or (index > 0 and re.search(r"\bly tri$", claims[index - 1]))
                    or (re.search(rf"\b{actor_taking}\b", aware[0])
                        and re.search(r"\b(?:nhung tin|cho thay)\b", suffix))
                )
            ):
                wrong_knowledge = True
        if returned and loss_claim.fullmatch(claim) and _asserts_scoped(claim, loss_claim):
            wrong_loss = True

    guidance = []
    if wrong_knowledge:
        guidance.append(
            "Giữ dữ kiện lý trí tại thời điểm lấy. Đề nêu chủ thể tưởng đó là tài sản của mình. "
            "Tách thời điểm nhận ra nhầm lẫn. Chỉ xác định lỗi khi có đủ dữ kiện về lý trí và ý chí."
        )
    if careless_fault_asserted and not (
        _has_care_fact(facts, _CARE_DUTY, other_actor)
        and _has_care_fact(facts, _CARE_CAPACITY, other_actor)
    ):
        guidance.append(
            "Chưa đủ dữ kiện để khẳng định lỗi vô ý do cẩu thả. "
            "Đối chiếu riêng căn cứ cho thấy chủ thể phải và có thể thấy trước hậu quả "
            "tại thời điểm lấy. Nếu còn thiếu dữ kiện, trình bày dưới dạng điều kiện. "
            "Giữ riêng việc nhầm về quyền sở hữu với đánh giá lỗi và mục đích chiếm đoạt."
        )
    if overconfidence_asserted and not (
        _has_care_fact(facts, _RISK_FORESEEN, other_actor)
        and _has_care_fact(facts, _BELIEF_IN_PREVENTION, other_actor)
    ):
        guidance.append(
            "Chưa đủ căn cứ xác định lỗi vô ý vì quá tự tin. Kiểm tra riêng việc chủ thể đã thấy trước "
            "hậu quả lúc thực hiện hành vi và tin hậu quả sẽ không xảy ra hoặc có thể ngăn ngừa. "
            "Nêu phần dữ kiện còn thiếu nếu chỉ có căn cứ để phân tích có điều kiện."
        )
    if _complete_property_analysis(claims):
        if not wrong_knowledge and not _mentions_initial_belief(claims, other_actor):
            guidance.append("Nêu rõ chủ thể tưởng tài sản là của mình tại thời điểm lấy.")
        if _mentions_discovery(facts[fact_index:fact_index + 2], other_actor) and not (
            _mentions_discovery(claims, other_actor)
            or any(_FOUND_OUT_LATER.search(claim) and _asserts_scoped(claim, ownership)
                   for claim in claims)
        ):
            guidance.append("Ghi rõ mốc nhận ra nhầm sau khi lấy, tách khỏi nhận thức lúc lấy.")
        if returned and not _mentions_intact_return(claims, item, other_actor):
            guidance.append("Đề cho biết cùng tài sản đã trả nguyên trạng. Nêu tình tiết này trong lời giải.")
    if wrong_loss:
        guidance.append(
            "Giữ dữ kiện cùng tài sản đã được trả nguyên trạng. "
            "Bỏ khẳng định tài sản đó bị mất nếu đề không xác lập. Xét riêng thiệt hại khác nếu có dữ kiện."
        )
    return " ".join(guidance) or None



def property_timeline_guidance(question: str) -> str:
    """Ask for the original sequence and the legal conclusion supported by the question."""
    facts = _asserted_claims(question)
    anchor = _original_property(facts)
    if anchor is None:
        return ""
    index, property_name, owner = anchor
    item = rf"{_PROPERTY_CLASSIFIER}{re.escape(property_name)}\b"
    guidance = [
        "Kiểm tra dữ kiện gốc theo hai mốc. Khi lấy, chủ thể tưởng tài sản là của mình.",
    ]
    if _mentions_discovery(facts[index:index + 2], _other_property_actor(owner)):
        guidance.append("Ghi riêng thời điểm nhận ra nhầm lẫn sau khi lấy.")
    if _returned_same_item(facts, index, item):
        guidance.append(
            "Nêu rõ cùng tài sản được trả nguyên trạng. "
            "Chỉ xác định thiệt hại khác và quan hệ nhân quả khi đề cho căn cứ."
        )
    guidance.append(
        "Chỉ phân loại lỗi khi đề đủ dữ kiện. Với lỗi vô ý vì quá tự tin, phải có dữ kiện "
        "chủ thể đã thấy trước hậu quả và tin hậu quả sẽ không xảy ra hoặc có thể ngăn ngừa. Với lỗi vô ý do cẩu thả, "
        "kiểm tra riêng việc chủ thể phải và có thể thấy trước hậu quả. "
        "Khi thiếu căn cứ, nêu đúng phần chưa thể xác định; có thể giải thích điều kiện áp dụng."
    )
    if _THEFT.search(normalize_for_search(question)):
        guidance.append(
            "Kết bài bằng câu trả lời trực tiếp về việc có đủ cấu thành tội trộm cắp "
            "theo Điều 173 từ dữ kiện đề cho hay không. Đối chiếu mục đích chiếm đoạt "
            "với nhận thức lúc lấy. Nếu nêu mức hình phạt, gắn với đúng khoản và điều kiện áp dụng."
        )
    return " ".join(guidance)


def liability_issue(
    question: str, answer: str, evidence: Sequence[RetrievedDoc], as_of: date,
) -> str | None:
    """Return a repair request only for a determinate, statutory contradiction."""
    if issue := signal_issue(question, answer, evidence, as_of):
        return issue
    sentences = _SENTENCE.split(answer)
    topic = normalize_for_search(question)
    facts = _asserted_claims(question)
    claims = _asserted_claims(answer)
    issue = (
        _victim_exemption_issue(facts, claims, evidence, as_of)
        or _dismissal_issue(topic, claims, evidence, as_of)
        or _worker_payment_issue(topic, claims, evidence, as_of)
        or _breach_damage_issue(topic, facts, sentences, evidence, as_of)
        or _automatic_damage_issue(topic, claims, evidence, as_of)
        or vppl_inferred_foresight_issue(question, answer)
    )
    # A single repair attempt may need to address several independent problems.
    partial_issues = (
        issue,
        _subjective_fault_issue(topic, facts, claims),
        _property_fact_issue(facts, claims),
        _unproved_cost_causation_issue(topic, facts, claims, evidence, as_of),
        _ungrounded_transaction_timing_issue(topic, facts, claims),
    )
    if combined := " ".join(partial for partial in partial_issues if partial):
        return combined
    if (
        _LABOUR_CONTEXT.search(topic)
        and any(_asserts_under(sentence, _ADMIN_ASSERTION, _DISCIPLINE) for sentence in sentences)
        and _matching_source(evidence, _DISCIPLINE, as_of, "hinh thuc xu ly ky luat sa thai")
    ):
        return (
            "Điều 125 Bộ luật Lao động quy định hình thức kỷ luật lao động sa thải. "
            "Muốn kết luận có vi phạm hành chính, cần chỉ ra quy phạm xử phạt và đối chiếu hành vi "
            "của đúng chủ thể. Xét nội quy và điều kiện từng hình thức xử lý theo dữ kiện đề."
        )

    if not any(_asserts_under(sentence, _PAYMENT, _TORT) for sentence in sentences):
        return None
    if not _matching_source(evidence, _TORT, as_of, "ma gay thiet hai thi phai boi thuong"):
        return None
    no_damage, intact_return = _property_facts(question)
    if no_damage or (intact_return and any(map(_asserts_loss, sentences))):
        return (
            "Đối chiếu dữ kiện về tài sản và hậu quả. Điều 584 Bộ luật Dân sự đòi hỏi "
            "thiệt hại thực tế và quan hệ nhân quả để kết luận phải bồi thường. "
            "Nếu đề chưa xác lập thiệt hại, hãy nêu điều kiện cần chứng minh."
        )
    return None
