"""Check a generated explanation against facts already established by VietLaw."""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re
import unicodedata

from VietLawAssist_Cloud_V2.backend.collateral import delivery_conflict
from VietLawAssist_Cloud_V2.backend.inheritance_assumptions import (
    canonicalize_representation_sentences, verified_assumptions, whole_estate_is_intestate,
)
from VietLawAssist_Cloud_V2.backend.inheritance_ledger import CASH, allocation_ledger, name_key, parse_money_cell, total_claims_match
from VietLawAssist_Cloud_V2.backend.tf_minor_transactions import minor_transaction_explanation_issue
from VietLawAssist_Cloud_V2.backend.tf_verifier import (
    civil_test_source_requirements, limitation_explanation_issue, tf_verdict_issue, will_form_explanation_issue,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import ART_12_CLAUSE_2_CATALOG
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, strip_vietnamese_diacritics


VPPL_FAULT_REPAIR_GUIDANCE = (
    "Trong mục Mặt chủ quan, viết riêng hai mục: "
    "Lý trí — đối chiếu dữ kiện về khả năng nhận thức hành vi và thấy trước hậu quả. "
    "Ý chí — đối chiếu dữ kiện về việc mong muốn, chấp nhận, tin ngăn ngừa được "
    "hoặc không dự liệu hậu quả. Nếu dữ kiện xác lập không có lỗi, nêu căn cứ. "
    "Nếu thiếu dữ kiện, chỉ rõ mục nào chưa đủ dữ kiện và không suy đoán lỗi."
)


_VPPL_FAULT_ITEMS = {"ly tri": "lý trí", "y chi": "ý chí"}
_VPPL_FAULT_TERM = r"\b(?:ly[ \t]+tri|y[ \t]+chi)\b"
# Formatting and numbering use disjoint character classes.
_VPPL_FIELD_START = r"(?:^|(?<=[.!?;|\n]))[ \t#>*_+\-]*(?:\d+[.)][ \t#>*_+\-]*)?"
_VPPL_HEADING_PREFIX = r"(?:(?:xet(?:[ \t]+ve)?|ve|mat|khia canh)[ \t]+){0,2}"
_VPPL_FAULT_HEADING = rf"{_VPPL_HEADING_PREFIX}(?P<heading>{_VPPL_FAULT_TERM})"
_VPPL_FIELDS = re.compile(
    rf"{_VPPL_FIELD_START}{_VPPL_FAULT_HEADING}"
    rf"|(?P<inline>{_VPPL_FAULT_TERM})(?=[*_ \t]*[:—–-])"
)
# Scope a clearly marked subsection. Plain inline barem labels can coexist
# with a separate discussion following the four components.
_VPPL_SUBJECTIVE_START = re.compile(
    r"(?:^|(?<=\n))[ \t#>*_+\-]*(?:\d+[.)][ \t#>*_+\-]*)?(?:mat[ \t]+)?chu quan\b"
    rf"|{_VPPL_FIELD_START}mat[ \t]+chu quan\b"
)
_VPPL_FIELD_END = re.compile(
    _VPPL_FIELD_START
    + r"(?:mat[ \t]+)?(?:chu quan|khach quan|chu the|khach the|phan [123]|"
      r"ket luan|can cu phap ly|hinh thuc loi|loai loi)\b"
)
_VPPL_CONTRAST = re.compile(
    rf",\s*(?:con|trong khi|nhung)[ \t]+(?={_VPPL_FAULT_HEADING})"
    rf"|(?P<end_label>(?:{_VPPL_FAULT_TERM})\)),(?=[ \t]+\w)"
)
_VPPL_JOINED_LABELS = re.compile(
    rf"^(?:(?:va|hoac)[ \t]+)?{_VPPL_FAULT_TERM}(?:[ \t]+(?:va|hoac))?$"
)
_VPPL_PLACEHOLDER = re.compile(
    r"(?:(?:xem|doc|doi chieu)(?:[ \t]+(?:muc|phan|noi dung))?[ \t]+(?:o tren|ben tren|phia tren|ly tri|y chi)"
    r"|(?:giong|nhu|tuong tu)(?:[ \t]+(?:muc|phan|noi dung))?[ \t]+(?:tren|o tren|ly tri|y chi)"
    r"|(?:se|can|co the|nen)[ \t]+(?:phan tich|bo sung|trinh bay|xem xet)(?:[ \t]+(?:sau|them))?"
    r"|(?:theo|can cu|dua vao)[ \t]+(?:de|du kien)(?:[ \t]+(?:bai|da neu))?"
    r"|cua[ \t]+[a-z0-9]+|\d+)\Z"
)
_VPPL_CLAUSE = re.compile(r"[.!?;\n|]+")


def _vppl_fault_bodies(folded: str) -> dict[str, set[str]]:
    """Find separate text spans for each fault component."""
    bodies: dict[str, set[str]] = {}
    fields = list(_VPPL_FIELDS.finditer(folded))
    for field, following in zip(fields, [*fields[1:], None]):
        label = normalize_for_search(field["heading"] or field["inline"])
        segment = folded[field.end():following.start() if following else len(folded)]
        end = _VPPL_FIELD_END.search(segment)
        body = normalize_for_search(segment[:end.start()] if end else segment)
        parts = bodies.setdefault(label, set())
        if not body or _VPPL_JOINED_LABELS.fullmatch(body) or _VPPL_PLACEHOLDER.fullmatch(body):
            continue
        # Two labels joined as one heading share the same claim.
        if re.match(r"^[ \t*_]*(?:va|hoac)[ \t]*(?:ve[ \t]+)?$", segment):
            continue
        parts.add(body)
    for clause in _VPPL_CLAUSE.split(folded):
        labels = {normalize_for_search(label) for label in re.findall(_VPPL_FAULT_TERM, clause)}
        if len(labels) != 1:
            continue
        label, = labels
        if label in bodies:
            continue
        # Explicit headings above own their spans. Unheaded prose must
        # discuss the component in its own clause to count as analysis.
        remainder = normalize_for_search(re.sub(_VPPL_FAULT_TERM, "", clause))
        if len(remainder.split()) > 2 and not _VPPL_PLACEHOLDER.fullmatch(remainder):
            bodies.setdefault(label, set()).add(remainder)
    return bodies


def missing_vppl_fault_items(text: str) -> tuple[str, ...]:
    """Check that the VPPL fault subparts contain separate explanations."""
    folded = strip_vietnamese_diacritics(text).lower()
    subject = _VPPL_SUBJECTIVE_START.search(folded)
    if subject:
        end = _VPPL_FIELD_END.search(folded, subject.end())
        folded = folded[subject.end():end.start() if end else len(folded)]
    folded = _VPPL_CONTRAST.sub(lambda match: (match["end_label"] or "") + "; ", folded)
    bodies = _vppl_fault_bodies(folded)
    missing = {label for label in _VPPL_FAULT_ITEMS if not bodies.get(label)}
    # Independently reasoned uncertainty may share a short opening.
    if not missing and len(set.union(*bodies.values())) == 1:
        missing.update(_VPPL_FAULT_ITEMS)
    return tuple(display for label, display in _VPPL_FAULT_ITEMS.items() if label in missing)


_CURRENCY = r"(?:tỷ|tỉ|triệu|nghìn|ngàn|vnd|vnđ|đồng|đ)"
_AMOUNT = r"(?<![\w.,/])([+\-−]?(?:[0-9]{1,3}(?:[.,\u00a0\u202f ][0-9]{3})+|[0-9]+)(?:[.,][0-9]+)?)(?![0-9.,/])"
_MONEY = re.compile(_AMOUNT + rf"\s*({_CURRENCY})\b", re.IGNORECASE)
_STEPS = re.compile(r"^\s{0,3}(?:#{1,6}\s+)?\**\s*Bước\s+([0-9]+)\b", re.IGNORECASE | re.MULTILINE)
_TF = re.compile(r"^(?:ket luan )?(?:(?:nhan dinh|menh de|khang dinh)(?: (?:nay|tren))? (?:la )?)?(khong dung|khong chinh xac|dung|sai)\b")
_AGE = re.compile(r"\b([0-9]+) tuoi(?: ([0-9]+) thang)?(?: ([0-9]+) ngay)?\b")
# A correct result can still follow a wrong derivation. Restrict this check to
# an explicit subtraction of calendar years followed by an age in years.
_AGE_EQUATION = re.compile(
    r"\b(\d{4})\s*[-−–]\s*(\d{4})(?:\s*([-−–+])\s*(\d{1,3}))?"
    r"\s*=\s*(\d{1,3})(?:\\?\))?[\s*$]*tu[oổ]i\b", re.IGNORECASE,
)
_AGE_FACT = re.compile(
    r"^tuoi(?: khi pham toi)?(?= (?:la )?\d+\b)"
    r"|^chu the(?= (?:la |co tuoi la )?\d+ tuoi\b)"
    r"|\b(?:tuoi (?:cua nguoi|khi thuc hien|tai thoi diem|la)|khi thuc hien hanh vi|tai thoi diem thuc hien hanh vi)\b"
)
_AGE_PREDICATE_BOUND = re.compile(
    r"\b(?P<relation>chua du|khong du|khong duoi|khong tren|khong qua|duoi|tren|(?:da )?du) $"
)
_AGE_HYPOTHESIS = re.compile(r"\b(?:neu|gia su|gia dinh|gia thiet|truong hop)\b")
_AGE_BOUND_LINK = (
    r"(?: (?:khi thuc hien hanh vi|tai thoi diem (?:thuc hien hanh vi|duoc neu)))?"
    r"(?: (?:va|nen|do do|vi vay|nhung|van|thi|hien|nay|chi|con|tuoi))* "
)
_AGE_THRESHOLD = re.compile(r"(?:\btu (?:du )?|\bden (?:duoi )?)$")
_AGE_THRESHOLD_AFTER = re.compile(r"^ la (?:mot )?(?:moc|nguong)\b")
_AGE_LABEL = re.compile(r"\b(?:dac biet nghiem trong|rat nghiem trong|it nghiem trong|nghiem trong)\b")
_AGE_VERDICT = re.compile(
    r"\b(?P<no>(?:khong|chua) (?:(?:he|hoan toan|thuc su) )?)?(?:dap ung|du|dat)(?: (?:dieu kien|moc))? tuoi\b"
)
_AGE_LAW_PREFIX = re.compile(
    r"^(?:theo (?:quy dinh(?: tai| cua)? )?|can cu )?(?:(?:khoan [12] )dieu 12|dieu 12(?: khoan [12])?)"
    r"(?: cua)?(?: blhs(?: 2015)?| bo luat hinh su(?: 2015)?)?"
    r"(?: sua doi bo sung 2017)? (?=(?:nguoi|chu the|ca nhan) )"
)
_AGE_LAW_SUBJECT = r"(?:nguoi|ca nhan)"
_LIABILITY = r"(?:trach nhiem hinh su|tnhs)"
_AGE_LAW_SUBJECT_PREFIX = rf"{_AGE_LAW_SUBJECT} (?:(?:tu |chua )?du |tu |duoi )\d+"
_VERY_OR_EXTREME = (
    r"(?:rat nghiem trong (?:hoac |va )?(?:toi (?:pham )?)?dac biet nghiem trong|"
    r"dac biet nghiem trong (?:hoac |va )(?:toi (?:pham )?)?rat nghiem trong)"
)
_AGE_CATALOGUE = (
    r"(?:(?:thuoc|nam trong|duoc liet ke trong) (?:danh muc|danh sach)"
    r"(?: (?:tai|cua|o|quy dinh tai))?(?: khoan 2 dieu 12)?(?: blhs(?: 2015)?)?|"
    r"(?:duoc )?quy dinh tai (?:mot trong )?cac dieu sau day)"
)
_AGE_LAW_UNDER_16 = re.compile(
    rf"^{_AGE_LAW_SUBJECT} tu du 14(?: tuoi)? den duoi 16 tuoi chi (?:phai )?chiu {_LIABILITY}"
    rf" (?:ve|doi voi) (?:cac )?toi (?:pham )?{_VERY_OR_EXTREME} (?:va )?{_AGE_CATALOGUE}$"
)
_AGE_LAW_UNDER_16_GROUP = re.compile(
    rf"^(?:khoan 2 )?dieu 12(?: blhs(?: 2015)?)? gioi han {_AGE_LAW_SUBJECT} tu du 14(?: tuoi)?"
    rf" den duoi 16 tuoi o nhom toi (?:pham )?{_VERY_OR_EXTREME} (?:va )?{_AGE_CATALOGUE}$"
)
_AGE_LAW_16_OR_OLDER = re.compile(
    rf"^{_AGE_LAW_SUBJECT} tu du 16 tuoi(?: tro len)? phai chiu {_LIABILITY} ve (?:moi|tat ca) toi pham"
    r" (?:tru (?:nhung |cac )?(?:toi pham|truong hop) (?:ma )?(?:bo luat(?: nay)?|blhs|luat)"
    r" (?:co )?quy dinh khac|tru truong hop co quy dinh khac)$"
)
_AGE_LAW_UNDER_14 = re.compile(
    rf"^{_AGE_LAW_SUBJECT} (?:chua du|duoi) 14 tuoi khong (?:phai )?chiu {_LIABILITY}$"
)
_GUILT = re.compile(
    rf"\b(?:co toi|(?:phai |can )?(?:chiu|ganh(?: chiu)?) {_LIABILITY}|"
    rf"bi (?:truy cuu {_LIABILITY}|truy to hinh su))\b"
)
_PENDING_LIABILITY = re.compile(
    r"^(?:(?:ket luan|luu y|can luu y|dong thoi) )?"
    r"(?:(?:chua|khong) the|chua du can cu de|can xem xet them truoc khi|"
    r"can them can cu de) (?:ket luan|khang dinh|xac dinh|nhan dinh)\b"
)
_SCOPED_AGE_PREDICATE = re.compile(r"\b(?:dieu kien tuoi|moc tuoi|do tuoi)(?: de)? ?$")
_NEGATION = re.compile(r"\b(?:khong|chua) $")
_AGE_LEADING_WORD = re.compile(r"\b([^\W\d_]+)(?=\s+\d+\s+tuổi\b)", re.I)
_AGE_RANGE_WORDS = {"từ", "đến", "dưới", "trên", "tu", "den", "duoi", "tren"}
_SEVERITY_DEFINITION = re.compile(
    rf"^toi (?:pham )?{_AGE_LABEL.pattern} la (?:toi (?:pham )?co|loai toi (?:pham )?co|"
    r"loai co|toi ma|toi pham ma|loai toi ma) .+$"
)
_SEVERITY_LIST = re.compile(
    r"^(?:dieu 9(?: blhs(?: 2015)?)?|bo luat hinh su|toi pham)"
    r" (?:chia|phan|phan loai|chia toi pham|phan loai toi pham|phan chia|duoc chia)"
    r" (?:thanh|lam) (?:4 |bon )?(?:loai(?: gom)? )?(?:toi (?:pham )?)?.+$"
)
_SEVERITY_THRESHOLD = re.compile(
    r"\b(?:chua dat|khong dat|duoi nguong|khong thuoc|khong phai|khong duoc xep(?: vao)?)"
    r"(?: muc(?: do)?| nguong| nhom| loai| toi| pham)* $"
)
_SEVERITY_APPLIED = re.compile(
    r"\b(?:la|thuoc|duoc xep(?: vao)?|xep vao|duoc phan loai(?: la)?|xac dinh la|"
    r"phan loai(?: la)?|phan loai theo dieu 9(?: blhs(?: 2015)?)?)"
    r"(?: muc(?: do)?| nhom| loai| toi| pham)* $"
)
_CASE_SEVERITY = re.compile(
    r"\b(?:hanh vi|toi(?: pham)?|khung(?: hinh phat)?|truong hop|vu viec)"
    r"(?: nay| dang xet| neu tren)? (?P<excluded>khong |chua )?"
    r"(?:(?:co tinh chat|o muc(?: do)?|roi vao(?: nhom| loai)?) )?$"
)
_SEVERITY_REPEATED_PREDICATE = re.compile(
    r"\b(?:va|hoac) (?:cung )?(?P<excluded>khong |chua )?"
    r"(?:co tinh chat|o muc(?: do)?|roi vao(?: nhom| loai)?) $"
)
_SEVERITY_ARTICLE_CONTEXT = re.compile(r"^theo dieu 9(?: blhs(?: 2015)?)? ")
_SEVERITY_CLASSIFICATION_TITLE = re.compile(
    r"^(?:buoc \d+ )?phan loai(?: toi pham)?(?: theo (?:dieu 9(?: blhs(?: 2015)?)?|khung(?: hinh)? phat))? "
)
_APPLIED_CLAUSE = re.compile(
    r"(?i)(?:\s*[,–—]\s*|\s+)(?:còn|song|nhưng|trong khi|tuy nhiên|và)\s+"
    r"(?=(?:khung|hành vi|đây|khoản|trường hợp|tội này)\b)"
    r"|\b(?:nhưng|tuy nhiên|trái lại|do đó|vì vậy)\b"
)
_EXPLICIT_AGE_QUALIFIER = re.compile(
    r"\b(?:ve (?:mat |dieu kien )?tuoi|(?:xet|tinh) (?:rieng |ve )?tuoi|"
    r"(?:vi|do) chua du (?:\d+ )?tuoi|chua du \d+ tuoi)\b"
)
_MAXIMUM_VALUE = r"(?:tu chung than|tu hinh|\d+ nam tu|\d+ thang tu)"
_MAXIMUM_ASSERTION = re.compile(
    rf"\bmuc cao nhat(?: cua khung(?: hinh phat)?)? la "
    rf"(?P<first>{_MAXIMUM_VALUE})(?: hoac (?P<alternative>{_MAXIMUM_VALUE}))?\b"
)
_SEVERITIES = {
    "LESS_SERIOUS": "it nghiem trong",
    "SERIOUS": "nghiem trong",
    "VERY_SERIOUS": "rat nghiem trong",
    "EXTREMELY_SERIOUS": "dac biet nghiem trong",
}
_SEVERITY_LABELS = {
    "LESS_SERIOUS": "tội phạm ít nghiêm trọng",
    "SERIOUS": "tội phạm nghiêm trọng",
    "VERY_SERIOUS": "tội phạm rất nghiêm trọng",
    "EXTREMELY_SERIOUS": "tội phạm đặc biệt nghiêm trọng",
}
_ART_9_BOUNDARIES = {
    3: (7, "trên 3 năm tù đến 7 năm tù"),
    7: (15, "trên 7 năm tù đến 15 năm tù"),
    15: (20, "trên 15 năm tù đến 20 năm tù, tù chung thân hoặc tử hình"),
}
_ART_9_RANGE = re.compile(
    r"\b(?:tu (?P<lower_qualifier>tren |du )?|(?P<over>tren ))"
    r"(?P<lower>\d+) nam(?: tu)? (?:den|toi) "
    r"(?P<upper_qualifier>duoi |tren |hon )?(?P<upper>\d+) nam(?: tu)?\b"
)
_ART_9_RANGE_CONTEXT = re.compile(
    r"\b(?:khoang|pham vi|nguong|tieu chi|gioi han|phan loai|thuoc muc|theo dieu 9)\b"
)
_ART_9_CITATION = re.compile(r"\bdieu 9\b")
_CASE_CATALOGUE_CLAIM = re.compile(
    r"\b(?P<negative>khong |chua )?(?:thuoc|nam trong|co trong|(?:duoc )?liet ke (?:trong|tai)) "
    rf"(?:danh (?:muc|sach)(?: 28 (?:toi danh|dieu luat))?"
    rf"(?: toi (?:pham )?{_VERY_OR_EXTREME})?(?: (?:tai|cua|o|theo|quy dinh tai))? "
    r"(?:(?:khoan 2 dieu 12|dieu 12 khoan 2)|nay)\b|(?:khoan 2 dieu 12|dieu 12 khoan 2)\b)"
)
_CATALOGUE_CASE_SUBJECT = re.compile(
    r"\b(?:toi danh (?:nay|dang xet|gia dinh|da (?:duoc )?xac dinh)"
    r"|toi (?:pham )?(?:nay|dang xet))\b"
)
_CATALOGUE_REPORTED = re.compile(
    r"\b(?:neu|gia su|cho rang|nhan dinh|y kien|bac bo|la sai|la khong dung|"
    r"can xet|can doi chieu|chua ro|chua the)\b"
)
_SECTION = re.compile(r"^\s*(?:#{1,6}\s*)?(?:\*{1,2})?\s*(?:phần\s+)?([1-3])\s*[.):]", re.IGNORECASE | re.MULTILINE)


def _money(number: str, unit: str = "") -> int | None:
    multiplier = {
        "ty": 1_000_000_000, "ti": 1_000_000_000, "trieu": 1_000_000,
        "nghin": 1_000, "ngan": 1_000,
    }.get(normalize_for_search(unit), 1)
    raw = number.replace("−", "-")
    if multiplier == 1 or re.fullmatch(r"[+-]?\d{1,3}(?:[.,\u00a0\u202f ]\d{3}){2,}", raw):
        if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:[.,\u00a0\u202f ]\d{3})+)", raw):
            return None
        raw = re.sub(r"[.,\s]", "", raw)
    else:
        raw = re.sub(r"\s+", "", raw).replace(",", ".")
    try:
        value = Decimal(raw) * multiplier
    except InvalidOperation:
        return None
    return int(value) if value == value.to_integral_value() else None


def _money_values(text: str) -> list[int]:
    # Strip emphasis before parsing so "**400.000.000** đồng" is recognized.
    return [
        value for match in _MONEY.finditer(text.replace("*", ""))
        if (value := _money(*match.groups())) is not None
    ]


def _money_mentions(text: str) -> set[int]:
    return set(_money_values(text))


_BRANCH_CLAIM = re.compile(
    r"\b(?:the vi|(?:(?:cha|me|bo|con|chau|chat) (?:ruot |de |nuoi )?cua|(?:la|lam) (?:cha|me|bo|con|chau|chat))|"
    r"hang (?:thu |thua ke thu )?nhat|(?:chet|mat|qua doi) (?:truoc|sau|cung)|"
    r"(?:huong|nhan) truc tiep|truc tiep (?:huong|nhan)|(?:khong|chua) (?:duoc )?(?:huong|nhan))\b"
)


def _representation_issue(draft: str, question: str, reference: str, proof: Mapping) -> str | None:
    """Check the verified branch description and any additional claims about those people."""
    stages = _STEPS.split(draft)
    steps = tuple(map(normalize_for_search, proof["representation_steps"]))
    step_four = normalize_for_search(stages[8])
    if any(f" {step} " not in f" {step_four} " for step in steps):
        return "Ghi đủ các câu đã kiểm chứng tại Bước 4 về người hưởng trực tiếp và từng nhánh hưởng thế vị."
    tree = proof["representation_basis"]
    people = {row["name"] for row in tree["direct"]}
    for row in tree["represented"]:
        people.update((row["name"], row["parent"], row["root"]))
    names = re.compile(r"(?<!\w)(?:" + "|".join(
        re.escape(name_key(person)) for person in sorted(people) if name_key(person)
    ) + r")(?!\w)")
    given_sentences = {
        normalize_for_search(line)
        for text in (question, reference)
        for line in re.split(r"\.(?!\d)|[!?\n;]", text)
    }
    # The model can add statutory explanation and clarify stage labels. When it
    # makes further person-specific relationship claims, keep them tied to the
    # question or the verified branch statements.
    prose = allocation_ledger(draft).prose
    for raw in re.split(r"\.(?!\d)|[!?\n;]", prose):
        line = normalize_for_search(raw)
        if not line or not names.search(name_key(raw)) or not _BRANCH_CLAIM.search(line):
            continue
        if line in steps or line in given_sentences:
            continue
        return "Giữ nguyên quan hệ gia đình, thời điểm qua đời và vai trò hưởng trực tiếp hoặc hưởng thế vị đã kiểm chứng."
    return None


_CONDITIONAL_LEAD = re.compile(
    r"\b(?:bang chia(?: duoi day)?|ket qua|phep chia)(?: nay)? "
    r"chi (?:co gia tri |duoc )?ap dung (?:neu|khi)\b"
)
_UNCONDITIONAL = re.compile(
    r"\b(?:khong (?:can (?:thoa man|dap ung|kiem tra)|phu thuoc vao) "
    r"(?:cac |nhung |bat ky )?(?:gia dinh|dieu kien)|"
    r"(?:gia dinh|dieu kien)(?: nay| tren)? khong can (?:thoa man|dap ung)|"
    r"(?:bang chia|ket qua|phep chia)(?: nay)? (?:luon|van) ap dung "
    r"(?:du|ngay ca khi|ke ca khi)|"
    r"(?:bang chia|ket qua|phep chia)(?: nay)? (?:cung |van |luon )?(?:dung|co gia tri) "
    r"(?:du|khi|ngay ca khi|ke ca khi) (?:cac |nhung )?(?:gia dinh|dieu kien)"
    r"(?: nay| tren)? (?:sai|khong (?:dung|thoa man|dap ung)))\b"
)


def _conditional_estate_issue(draft: str, anchor: Mapping) -> str | None:
    terms = verified_assumptions(anchor)
    generic = "Trình bày đây là phép chia có điều kiện và nêu đủ giả định đã đối chiếu trước Bước 1."
    if not terms:
        return generic
    before = _STEPS.split(draft, maxsplit=1)[0]
    supplied = set()
    for line in before.splitlines():
        if line.startswith((">", "|")):
            continue
        for sentence in re.split(r"[.!?]", line):
            text = normalize_for_search(sentence)
            prefix = _CONDITIONAL_LEAD.search(text)
            if not prefix or text[:prefix.start()] not in {"", "vi du tinh theo gia dinh"}:
                continue
            # List items and coordinator punctuation may vary. After matching
            # whole clauses, unknown words indicate a different condition.
            remainder = f" {text[prefix.end():].strip()} "
            given = set()
            for term in terms:
                key = f" {normalize_for_search(term)} "
                if key in remainder:
                    given.add(term)
                    remainder = remainder.replace(key, " ", 1)
            if all(word in {"va", "dong", "thoi"} for word in remainder.split()):
                supplied.update(given)
    if _UNCONDITIONAL.search(normalize_for_search(draft)):
        return "Kết luận phải giữ giới hạn của các giả định đã đối chiếu."
    missing = [term for term in terms if term not in supplied]
    if missing:
        return "Trước Bước 1, ghi bảng chia chỉ áp dụng nếu " + ", ".join(missing) + "."
    return None


def _conditional_scenarios_issue(draft: str, reference: str) -> str | None:
    # The ledger checks one allocation. A two-outcome answer must preserve
    # each calculation, condition and table from the solver, including prose
    # that determines who receives a reserved share.
    def normalize_layout(answer: str) -> str:
        nfc = unicodedata.normalize("NFC", answer)
        text = "\n".join(line.rstrip() for line in nfc.strip().splitlines())
        return re.sub(r"\n{3,}", "\n\n", text)

    if not reference.strip() or normalize_layout(draft) != normalize_layout(reference):
        return "Giữ nguyên cả hai trường hợp có điều kiện và bảng phân bổ tương ứng từ lời giải đã kiểm chứng."
    return None


_SHARE = r"(?:ky phan bat buoc|suat thua ke bat buoc|suat bat buoc)"
_ART_644 = r"(?:(?:quy dinh (?:tai |cua )?)?(?:khoan \d+ )?dieu 644)"
_TRIM_644 = (
    rf"(?:trich|tinh|phan bo|danh) (?:{_SHARE}|"
    rf"(?:them )?(?:hai phan ba|2 3) (?:cua )?(?:mot )?suat(?: thua ke)?(?: theo phap luat)? theo {_ART_644})"
)
_NO_NEED = r"(?P<negative>khong (?:the |phai |can |duoc )?(?:phai )?|chua )?"
_COMPULSORY_SHARE_ACTION = re.compile(
    rf"\b{_NO_NEED}(?:phat sinh {_SHARE}|{_TRIM_644}|"
    rf"(?:ap dung|van dung) (?:{_SHARE}|{_ART_644}))\b"
)
_COMPULSORY_SHARE_STATUS = re.compile(
    rf"\b(?:{_SHARE}|{_ART_644}) (?:van )?{_NO_NEED}"
    r"(?:phat sinh|duoc ap dung|ap dung|duoc trich|phai trich|can trich|co hieu luc)\b"
)


def _compulsory_share_claims(text: str) -> set[bool]:
    """True for asserted application, False for an express exclusion."""
    clauses = (
        normalize_for_search(line) for line in re.split(r"[.!?;\n]", text)
        if not line.lstrip().startswith(">")
    )
    return {
        match["negative"] is None
        for clause in clauses
        for pattern in (_COMPULSORY_SHARE_ACTION, _COMPULSORY_SHARE_STATUS)
        for match in pattern.finditer(clause)
    }


def _inheritance_issue(draft: str, reference: str, question: str, anchor: Mapping) -> str | None:
    if anchor.get("status") == "CONDITIONAL" and anchor.get("primary_table_condition"):
        return _conditional_scenarios_issue(draft, reference)
    headings = list(_STEPS.finditer(draft))
    if [heading[1] for heading in headings] != list("12345"):
        return "Trình bày đủ năm bước thừa kế theo thứ tự trong kết quả tính đã kiểm chứng."
    if anchor.get("representation_steps"):
        start, end = headings[3].end(), headings[4].start()
        step_four = canonicalize_representation_sentences(draft[start:end], anchor)
        draft = draft[:start] + step_four + draft[end:]
    if whole_estate_is_intestate(anchor):
        step_three = _STEPS.split(draft)[6]
        if False not in _compulsory_share_claims(step_three) or True in _compulsory_share_claims(draft):
            return "Tại Bước 3, nêu không phát sinh kỷ phần bắt buộc vì toàn bộ di sản chia theo pháp luật."
    if anchor.get("assumptions") or anchor.get("status") == "CONDITIONAL":
        if issue := _conditional_estate_issue(draft, anchor):
            return issue
    rows = anchor.get("structured_table")
    if not isinstance(rows, list) or any(
        not isinstance(row, Mapping) or not isinstance(row.get("heir_name"), str)
        or type(row.get("amount_vnd")) is not int for row in rows
    ):
        return "Thiếu bảng phân bổ đã kiểm chứng để đối chiếu lời giải."
    expected: dict[str, int] = {}
    for row in rows:
        name = name_key(row["heir_name"])
        if not name or name in expected:
            return "Bảng phân bổ chưa xác định riêng được từng người hưởng."
        expected[name] = row["amount_vnd"]
    state_share = anchor.get("state_escheat_622_vnd", 0)
    if type(state_share) is not int or state_share < 0:
        return "Chưa đối chiếu được phần tài sản thuộc về Nhà nước."
    total = sum(expected.values()) + state_share
    known_totals = _money_mentions(str(anchor.get("verdict", "")))
    if known_totals and known_totals != {total}:
        return "Tổng phân bổ chưa khớp với di sản ròng đã tính."
    ledger = allocation_ledger(draft)
    reported_total = ledger.rows.pop("", None)
    state_row = ledger.rows.get("nhà nước")
    state_in_table = state_share and state_row is not None and (
        state_row.rounded == state_share if state_row.rounded is not None else state_row.exact == state_share
    )
    if state_in_table and "nhà nước" not in expected:
        ledger.rows.pop("nhà nước")
    if not ledger.valid or ledger.rows.keys() != expected.keys():
        return "Giữ nguyên người hưởng và số tiền của từng người trong bảng phân bổ đã kiểm chứng."
    try:
        exact_total = Fraction(anchor.get("exact_net_estate_vnd", total))
        exact_amounts = {}
        for item in rows:
            claim = ledger.rows[name_key(item["heir_name"])]
            ratio = Fraction(item["exact_fraction"]) if item.get("exact_fraction") else None
            displayed = item["amount_vnd"]
            exact = ratio * exact_total if ratio is not None else Fraction(displayed)
            exact_amounts[name_key(item["heir_name"])] = exact
            if claim.ratio is not None:
                if ratio is None:
                    ratio = exact / exact_total if exact_total else Fraction()
                if claim.ratio != ratio:
                    return "Tỷ lệ trong bảng phải khớp phép chia đã kiểm chứng."
            if claim.exact != exact or (
                (claim.rounded is not None or exact != displayed) and claim.rounded != displayed
            ):
                return "Ghi số tiền chính xác, tách riêng số tiền làm tròn và giữ đúng từng khoản đã kiểm chứng."
    except (TypeError, ValueError, ZeroDivisionError):
        return "Chưa đối chiếu được tỷ lệ hưởng thừa kế."
    exact_state = exact_total - sum(exact_amounts.values(), Fraction())
    if state_in_table and (
        state_row.exact != exact_state or (state_row.ratio is not None and state_row.ratio != exact_state / exact_total)
        or ((state_row.rounded is not None or state_share != exact_state) and state_row.rounded != state_share)
    ):
        return "Phần thuộc về Nhà nước phải khớp số chính xác và số làm tròn đã kiểm chứng."
    if reported_total and (
        reported_total.exact is not None and reported_total.exact != exact_total
        or reported_total.rounded is not None and reported_total.rounded != total
        or reported_total.ratio is not None and reported_total.ratio != (1 if exact_total else 0)
    ):
        return "Ghi tổng phân bổ đúng với di sản ròng và số làm tròn đã kiểm chứng."
    if not total_claims_match(ledger.prose, exact_total, total):
        return f"Tổng phân bổ đã kiểm chứng là {total:,} đồng. Xóa các tổng tiền tự thêm hoặc ghi đúng số này."
    if anchor.get("representation_steps") and (issue := _representation_issue(draft, question, reference, anchor)):
        return issue
    first_step_text = _STEPS.split(draft)[2]
    known_heading = re.compile(r"di sản ròng(?:\s+E)?\s*[=:]\s*", re.IGNORECASE)
    plain_step = re.sub(r"[*_]", "", first_step_text)
    explicit = {
        parse_money_cell(cash[0])
        for match in known_heading.finditer(plain_step)
        if (cash := CASH.match(plain_step[match.end():])) and cash[2]
    }
    first_step = _money_values(first_step_text)
    if explicit and explicit != {exact_total}:
        return "Nêu di sản ròng chính xác ở Bước 1."
    if exact_total != total and not explicit:
        return "Nêu di sản ròng chính xác trước khi làm tròn tổng phân bổ."
    if not first_step or first_step[-1] != total:
        return "Nêu số tiền di sản ròng đã tính ở bước thứ nhất."
    settlement = anchor.get("estate_settlement")
    if settlement and normalize_for_search(settlement) not in normalize_for_search(first_step_text):
        return "Giữ nguyên phần đã đối chiếu về số tiền thực trả, thứ tự thanh toán và phần còn thiếu ở Bước 1."
    approved = _money_mentions(reference) | _money_mentions(question) | set(expected.values()) | {total, state_share}
    if _money_mentions(draft) - approved:
        return "Chỉ dùng các số tiền có trong dữ kiện hoặc phép tính đã kiểm chứng."
    for sentence in re.split(r"\.(?!\d)|[!?\n;]", ledger.prose):
        amounts_in_sentence = _money_mentions(sentence)
        if not amounts_in_sentence:
            continue
        norm = normalize_for_search(sentence)
        for person, amount in {**expected, "nhà nước": state_share}.items():
            name = normalize_for_search(person)
            distribution = re.search(rf"(?:^|\b){re.escape(name)} (?:se )?(?:duoc |phai )?(?:nhan|huong)(?: them)?\b", norm)
            if distribution and amounts_in_sentence != {amount}:
                return "Kết luận bằng lời phải khớp bảng phân bổ và phần thuộc về Nhà nước."
    if state_share and not state_in_table and not any(
        "nha nuoc" in normalize_for_search(sentence) and state_share in _money_mentions(sentence)
        for sentence in re.split(r"\.(?!\d)|[!?\n;]", draft)
    ):
        return "Nêu số tiền di sản thuộc về Nhà nước theo kết quả đã kiểm chứng."
    return None


def _verdict(text: str) -> bool | None:
    first = next((normalize_for_search(line) for line in text.splitlines() if line.strip() and not line.lstrip().startswith(">")), "")
    match = _TF.match(first)
    return (match[1] == "dung") if match else None


def _supplementary_penalty_issue(draft: str, proof: Mapping) -> str | None:
    article = proof["article_number"]
    clause = proof["supplemental_clause"]
    coordinates = rf"\bkhoan {clause} dieu {article}\b"
    sentences = re.split(r"\.(?!\d)|[!?\n;]", draft)
    needed_amounts = _money_mentions(proof["supplemental_text"])
    defined = separated = cites_article_32 = False
    for raw in sentences:
        norm = normalize_for_search(raw)
        cites_article_32 |= bool(re.search(r"\bkhoan 2 dieu 32\b", norm))
        if re.search(coordinates, norm):
            if _money_mentions(raw) - needed_amounts:
                return "Giữ đúng số tiền quy định tại khoản hình phạt bổ sung đã xác minh."
            if re.search(r"\b(?:la|quy dinh|thuoc)\b.*\bhinh phat bo sung\b", norm):
                if re.search(r"\b(?:khong phai|khong la|khong thuoc)\b.*\bhinh phat bo sung\b", norm):
                    return "Phân biệt hình phạt bổ sung và hình phạt chính theo khoản đã xác minh."
                defined = True
        if "hinh phat bo sung" in norm:
            changes_severity = re.search(r"\b(?:lam )?(?:thay doi|doi|nang) (?:loai toi|muc do)\b", norm)
            if changes_severity:
                prefix = norm[:changes_severity.start()]
                negative = re.search(r"\b(?:khong|khong the|khong duoc)\s*$", prefix)
                if not negative and re.search(r"\bhinh phat bo sung\b", prefix):
                    return "Hình phạt bổ sung không làm thay đổi loại tội theo Điều 9."
                separated |= bool(negative)
    if not (defined and separated and cites_article_32):
        return ("Nêu rõ khoản nào quy định hình phạt bổ sung theo khoản 2 Điều 32. "
                "Giải thích vì sao hình phạt bổ sung không làm thay đổi loại tội theo Điều 9.")
    return None


def _age_law_statement(text: str) -> tuple[bool, str | None]:
    """Recognize tightly scoped statutory statements before individual review."""
    rule = _AGE_LAW_PREFIX.sub("", text)
    if _AGE_LAW_UNDER_14.fullmatch(rule):
        return True, None
    if _AGE_LAW_UNDER_16.fullmatch(rule) or _AGE_LAW_UNDER_16_GROUP.fullmatch(text):
        # A contrary article reference is never a synonym for this catalogue.
        if re.search(r"\bkhoan 1 dieu 12\b|\bdieu 12 khoan 1\b", text):
            return True, "Dẫn đúng danh mục tại khoản 2 Điều 12 BLHS."
        return True, None
    if _AGE_LAW_16_OR_OLDER.fullmatch(rule):
        if re.search(r"\bkhoan 2 dieu 12\b|\bdieu 12 khoan 2\b", text):
            return True, "Đối chiếu đúng khoản 1 Điều 12 BLHS về mốc từ đủ 16 tuổi."
        return True, None
    if re.match(_AGE_LAW_SUBJECT_PREFIX, rule) and _GUILT.search(rule):
        if re.match(rf"^{_AGE_LAW_SUBJECT} tu du 16 tuoi\b", rule):
            return True, "Nêu mốc tuổi chung và ngoại lệ theo khoản 1 Điều 12 BLHS."
        return True, (
            "Khi dẫn khoản 2 Điều 12 BLHS, giữ đủ khoảng từ đủ 14 đến dưới 16 tuổi, "
            "hai loại tội rất nghiêm trọng hoặc đặc biệt nghiêm trọng và giới hạn danh mục."
        )
    if re.match(r"^(?:khoan 2 )?dieu 12(?: blhs(?: 2015)?)? gioi han nguoi tu", text):
        return True, "Giữ đầy đủ nhóm tuổi, hai loại tội và danh mục của khoản 2 Điều 12 BLHS."
    return False, None


def _individual_liability_issue(text: str, expected_verdict: bool | None) -> str | None:
    previous_end = 0
    for claim in _GUILT.finditer(text):
        before = text[previous_end:claim.start()]
        previous_end = claim.end()
        if _SCOPED_AGE_PREDICATE.search(before) or _PENDING_LIABILITY.match(before):
            continue
        if _NEGATION.search(before):
            scope = before + claim[0] + text[claim.end():].split(" va ", 1)[0]
            if (claim[0] != "co toi" and expected_verdict is False
                    and _EXPLICIT_AGE_QUALIFIER.search(scope)):
                continue
            return "Nêu rõ kết luận chưa đáp ứng điều kiện tuổi đối với khung đang xét."
        return "Chỉ kết luận điều kiện tuổi. Cần các căn cứ khác trước khi kết luận có tội hoặc phải chịu trách nhiệm hình sự."
    return None


def _age_severity_mentions(text: str) -> tuple[set[str], set[str]]:
    """Collect labels asserted for the case, and separate labels it excludes."""
    text = _SEVERITY_ARTICLE_CONTEXT.sub("", text)
    if (_SEVERITY_DEFINITION.fullmatch(text) or _SEVERITY_LIST.fullmatch(text)
            or re.match(r"^(?:theo )?(?:khoan 2 )?dieu 12(?: blhs)? (?:quy dinh|noi ve)\b", text)):
        return set(), set()
    text = _SEVERITY_CLASSIFICATION_TITLE.sub("", text)
    asserted: set[str] = set()
    excluded: set[str] = set()
    preceding_kind = None
    previous_end = 0
    for label in _AGE_LABEL.finditer(text):
        before = text[:label.start()]
        connector = text[previous_end:label.start()]
        case_claim = _CASE_SEVERITY.search(before)
        if not case_claim and preceding_kind == "asserted":
            case_claim = _SEVERITY_REPEATED_PREDICATE.fullmatch(connector.lstrip())
        if (case_claim and case_claim["excluded"]) or _SEVERITY_THRESHOLD.search(before) or (
                preceding_kind == "excluded" and re.fullmatch(r" (?:hoac|va) (?:toi (?:pham )?)?", connector)):
            excluded.add(label[0])
            preceding_kind = "excluded"
        elif (case_claim or _SEVERITY_APPLIED.search(before)
              or (preceding_kind == "asserted" and re.fullmatch(r" (?:hoac|va) (?:toi (?:pham )?)?", connector))
              or (before in {"", "toi ", "toi pham "} and not text[label.end():].startswith(" la "))):
            asserted.add(label[0])
            preceding_kind = "asserted"
        else:
            preceding_kind = None
        previous_end = label.end()
    return asserted, excluded


def _age_fact_text(clause: str, normalized: str) -> str:
    """Keep an accented name such as Tú distinct from the range marker từ."""
    def disambiguate(match: re.Match) -> str:
        word = match[1]
        plain = normalize_for_search(word)
        if plain in _AGE_RANGE_WORDS and word.casefold() not in _AGE_RANGE_WORDS:
            return word + " có tuổi là"
        return word

    spelling = _AGE_LEADING_WORD.sub(disambiguate, clause)
    return normalized if clause == spelling else normalize_for_search(spelling)


def _age_bound_conflicts(
    prefix: str, relation: re.Match, age: re.Match, subject: str,
    actual: tuple[int, int | None, int | None],
) -> bool:
    before = prefix[:relation.start()]
    case_subject = rf"(?:{re.escape(subject)}|chu the)" if subject else "chu the"
    directly_applied = re.search(
        rf"\b{case_subject}(?: {_AGE.pattern})?{_AGE_BOUND_LINK}$", before,
    ) or re.search(rf"\btuoi (?:la )?{_AGE.pattern}{_AGE_BOUND_LINK}$", before)
    if not directly_applied or _AGE_HYPOTHESIS.search(before):
        return False

    # Whole years can be known while exact months or days remain unknown.
    precision = next((i for i, n in enumerate(actual) if n is None), len(actual))
    cutoff = tuple(int(component or 0) for component in age.groups())
    known, cutoff_prefix = actual[:precision], cutoff[:precision]
    operator = relation["relation"]
    if operator in {"chua du", "khong du", "duoi"}:
        return known > cutoff_prefix or (known == cutoff_prefix and not any(cutoff[precision:]))
    if operator in {"khong qua", "khong tren"}:
        return known > cutoff_prefix
    if operator == "tren":
        return known < cutoff_prefix or (known == cutoff_prefix and precision == len(actual))
    return known < cutoff_prefix


def _review_age_facts(
    text: str, subject: str, years: int, month: int | None, day: int | None,
    maximum: re.Match | None, expected_verdict: bool | None,
) -> tuple[bool, bool, str | None]:
    age_found = verdict_found = False
    subject_found = bool(subject and re.search(rf"\b{re.escape(subject)}\b", text))
    fact = bool(subject_found or _AGE_FACT.search(text))
    for match in _AGE.finditer(text):
        prefix = text[:match.start()]
        if _AGE_THRESHOLD.search(prefix) or _AGE_THRESHOLD_AFTER.match(text[match.end():]):
            continue
        if relation := _AGE_PREDICATE_BOUND.search(prefix):
            if _age_bound_conflicts(prefix, relation, match, subject, (years, month, day)):
                return False, False, "Giữ nguyên tuổi đã tính tại thời điểm thực hiện hành vi."
            continue
        age_claim = int(match[1])
        months = int(match[2] or 0)
        if fact and (age_claim != years or (month is not None and months != month)):
            return False, False, "Giữ nguyên tuổi đã tính tại thời điểm thực hiện hành vi."
        is_case_age = fact or _AGE.fullmatch(text) is not None
        if is_case_age and day is not None and match[3] is not None and int(match[3]) != day:
            return False, False, "Giữ đúng số ngày lẻ của tuổi tính theo ngày sinh và ngày thực hiện hành vi."
        if is_case_age and age_claim == years and (month is None or months == month):
            age_found = True
    for conclusion in _AGE_VERDICT.finditer(text):
        before = text[:conclusion.start()]
        if re.search(r"\b(?:neu|truong hop|gia su)\b", before) and not subject_found:
            continue
        met = conclusion["no"] is None
        if type(expected_verdict) is bool and met != expected_verdict:
            return False, False, "Kết luận về điều kiện tuổi phải khớp kết quả đã kiểm chứng."
        verdict_found |= met is expected_verdict
    if maximum is not None and (stated := _MAXIMUM_ASSERTION.search(text)):
        if stated["alternative"] or stated["first"] != maximum["first"]:
            return False, False, "Phân biệt các hình phạt mà khung cho phép với mức cao nhất của chính khung đó."
    return age_found, verdict_found, None


def _age_equation_issue(draft: str, years: int, anchor: Mapping) -> str | None:
    birth_text, incident_text = anchor.get("birth_date"), anchor.get("incident_date")
    birth = date.fromisoformat(birth_text) if birth_text else None
    incident = date.fromisoformat(incident_text) if incident_text else None
    for match in _AGE_EQUATION.finditer(draft):
        event_year, birth_year, sign, adjustment, stated = match.groups()
        if ((birth and int(birth_year) != birth.year) or (incident and int(event_year) != incident.year)):
            if birth and incident:
                return (
                    f"Giữ ngày sinh {birth:%d/%m/%Y} và ngày thực hiện hành vi {incident:%d/%m/%Y} "
                    "khi tính tuổi. Có thể ghi thẳng tuổi đã tính."
                )
            checked = f"ngày sinh {birth:%d/%m/%Y}" if birth else f"ngày thực hiện hành vi {incident:%d/%m/%Y}"
            return f"Giữ {checked} khi tính tuổi. Có thể ghi thẳng tuổi đã tính."
        if int(stated) != years:
            return "Giữ nguyên tuổi đã tính tại thời điểm thực hiện hành vi."
        # For completed years the birthday can only subtract one year.
        delta = int(adjustment or 0) * (1 if sign == "+" else -1)
        if delta not in (0, -1) or int(event_year) - int(birth_year) + delta != int(stated):
            return ("Sửa phép tính tuổi tròn. Lấy năm xảy ra hành vi trừ năm sinh, "
                    "chỉ trừ thêm một nếu chưa đến sinh nhật trong năm đó.")
    return None


def _art_9_range_issue(text: str, answer_has_article_9: bool) -> str | None:
    for band in _ART_9_RANGE.finditer(text):
        prefix = text[:band.start()]
        if not (_ART_9_CITATION.search(text)
                or (answer_has_article_9 and _ART_9_RANGE_CONTEXT.search(prefix))):
            continue
        if not _ART_9_RANGE_CONTEXT.search(prefix) and re.search(
            r"\b(?:hinh phat|phat tu|khung)\s*(?:la|co muc|tu)?\s*$", prefix,
        ):
            continue
        lower, upper = int(band["lower"]), int(band["upper"])
        expected_lower = lower if lower in _ART_9_BOUNDARIES else next(
            (key for key, (high, _) in _ART_9_BOUNDARIES.items() if high == upper),
            None,
        )
        if expected_lower is None:
            continue
        expected_upper, correct_band = _ART_9_BOUNDARIES[expected_lower]
        proper_lower = lower == expected_lower and bool(band["over"] or band["lower_qualifier"] == "tren ")
        if not proper_lower or band["upper_qualifier"] is not None or upper != expected_upper:
            return f"Giữ đúng khoảng mức cao nhất theo Điều 9: {correct_band}."
    return None


def _art_12_catalogue_issue(text: str, anchor: Mapping) -> str | None:
    article = anchor.get("offense_article_number")
    expected = anchor.get("in_art_12_clause_2_catalog")
    if type(article) is not int or type(expected) is not bool or _CATALOGUE_REPORTED.search(text):
        return None
    for match in _CASE_CATALOGUE_CLAIM.finditer(text):
        subject = text[:match.start()]
        other_articles = {int(number) for number in re.findall(r"\bdieu (\d+)\b", subject)} - {9, 12}
        entry = ART_12_CLAUSE_2_CATALOG.get(article)
        names = (*entry.aliases, normalize_for_search(entry.official_name)) if entry else ()
        identifies_case = other_articles == {article} or (
            not other_articles and (
                _CATALOGUE_CASE_SUBJECT.search(subject)
                or any(re.search(rf"\b{re.escape(name)}\b", subject) for name in names)
            )
        )
        if identifies_case and (match["negative"] is None) is not expected:
            member = "thuộc" if expected else "không thuộc"
            return (
                f"Điều {article} {member} danh mục tại khoản 2 Điều 12 BLHS. "
                "Đối chiếu mức độ của khung theo Điều 9 riêng với việc có trong danh mục."
            )
    return None


def _criminal_age_issue(draft: str, reference: str, anchor: Mapping) -> str | None:
    years = anchor.get("age_years")
    if type(years) not in (int, float) or not 0 <= years < 200:
        return "Thiếu kết quả tính tuổi để đối chiếu lời giải."
    issues: list[str] = []

    def record(issue: str | None) -> None:
        if issue and issue not in issues:
            issues.append(issue)

    proof = anchor.get("penalty_classification")
    if isinstance(proof, Mapping):
        record(_supplementary_penalty_issue(draft, proof))
    # The solver stores decimal years. Months and days come from its calendar calculation.
    years = int(years)
    record(_age_equation_issue(draft, years, anchor))
    age_labeled = normalize_for_search(reference)
    calendar_age = next(
        (m for m in _AGE.finditer(age_labeled) if int(m[1]) == years),
        None,
    )
    if calendar_age and anchor.get("birth_date") and anchor.get("incident_date"):
        month = int(calendar_age[2] or 0)
        day = int(calendar_age[3] or 0)
    else:
        month = next((int(m[2]) for m in _AGE.finditer(age_labeled) if int(m[1]) == years and m[2] is not None), None)
        day = None
    expected_verdict = anchor.get("age_requirement_met")
    # Compare a declared maximum only for an identified single bracket.
    # A list of potential penalties in the legal text is a distinct fact.
    maximum = _MAXIMUM_ASSERTION.search(age_labeled) if anchor.get("status") != "CONDITIONAL" else None
    severity = _SEVERITIES.get(anchor.get("severity_resolved", ""))
    subject = normalize_for_search(anchor.get("subject_name") or "")
    age_found = verdict_found = severity_found = False
    expected_label = _SEVERITY_LABELS.get(anchor.get("severity_resolved", ""))
    severity_feedback = (
        f"Nêu rõ kết quả phân loại của khung đang xét theo Điều 9: {expected_label}."
        if expected_label else None
    )
    answer_has_article_9 = bool(_ART_9_CITATION.search(normalize_for_search(draft)))
    for sentence in re.split(r"\.(?!\d)|[!?\n;]", draft):
        for clause in _APPLIED_CLAUSE.split(sentence):
            text = normalize_for_search(clause)
            record(_art_9_range_issue(text, answer_has_article_9))
            record(_art_12_catalogue_issue(text, anchor))
            general_rule, article_issue = _age_law_statement(text)
            if general_rule:
                record(article_issue)
                continue
            asserted, excluded = _age_severity_mentions(text)
            if severity:
                if asserted - {severity} or severity in excluded:
                    record(severity_feedback)
                severity_found |= severity in asserted
            if anchor.get("criminal_liability_determined") is False:
                record(_individual_liability_issue(text, expected_verdict))
            text = _age_fact_text(clause, text)
            text_age, text_verdict, issue = _review_age_facts(
                text, subject, years, month, day, maximum, expected_verdict,
            )
            record(issue)
            age_found |= text_age
            verdict_found |= text_verdict
    if issues:
        return " ".join(issues)
    if not age_found:
        return "Nêu tuổi đã tính tại thời điểm thực hiện hành vi."
    if severity and not severity_found:
        return severity_feedback
    if type(expected_verdict) is bool and not verdict_found:
        return "Nêu kết luận rõ ràng về việc đáp ứng điều kiện tuổi."
    return None


def review_draft(*, mode: str, question: str, draft: str, reference: str,
                 anchor: dict | None) -> str | None:
    """Return a repair instruction for a bounded contradiction or missing required result."""
    if not draft.strip():
        return "Chưa có lời giải để đối chiếu."
    if conflict := delivery_conflict(question, draft):
        return conflict
    if mode == "TRUE_FALSE":
        if issue := tf_verdict_issue(draft)[0]:
            return issue
        expected = _verdict(str((anchor or {}).get("verdict", "")))
        if expected is None:
            expected = _verdict(reference)
        if expected is not None and _verdict(draft) is not expected:
            return "Giữ kết luận ĐÚNG hoặc SAI đã đối chiếu với căn cứ."
        if (anchor and anchor.get("status") == "VERIFIED"
                and "BLDS2015_D149" in anchor.get("source_ids", ())):
            return limitation_explanation_issue(draft)
        if (anchor and anchor.get("status") == "VERIFIED"
                and {"BLDS2015_D630", "BLDS2015_D633"} <= set(anchor.get("source_ids", ()))):
            return will_form_explanation_issue(draft)
        if anchor and anchor.get("status") == "VERIFIED" and {"BLDS2015_D21", "BLDS2015_D125"} <= set(
            anchor.get("source_ids", ())
        ):
            sources = civil_test_source_requirements(parse_legal_query(question, mode=ArchetypeMode.TRUE_FALSE))
            if len(sources) == 3 and sources[0][0] == 21 and sources[1:] == ((125, 1), (125, 2)):
                return minor_transaction_explanation_issue(draft, sources[0][1])
    if mode == "CIVIL_INHERIT" and anchor is not None:
        return _inheritance_issue(draft, reference, question, anchor)
    if mode == "CRIMINAL_AGE" and anchor is not None:
        return _criminal_age_issue(draft, reference, anchor)
    if mode == "VPPL_ELEMENTS" and _SECTION.findall(reference) == ["1", "2", "3"]:
        if _SECTION.findall(draft) != ["1", "2", "3"]:
            return "Giữ đủ ba phần xác định vi phạm, phân tích cấu thành và xác định loại vi phạm."
        normalized = normalize_for_search(draft)
        reference_norm = normalize_for_search(reference)
        components = ("khach quan", "chu quan", "chu the", "khach the")
        if any(term in reference_norm and term not in normalized for term in components):
            return "Giữ đủ bốn mặt cấu thành và tách lý trí, ý chí trong mặt chủ quan khi đã có căn cứ."
        if any(normalize_for_search(item) in reference_norm for item in missing_vppl_fault_items(draft)):
            return VPPL_FAULT_REPAIR_GUIDANCE
    return None
