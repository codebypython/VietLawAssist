"""Answer narrowly scoped labor-law exercises from the retrieved statutory text."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
import re

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_RE, normalize_for_search
from VietLawAssist_Cloud_V2.rag.effective_text import vietnam_today
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


_LAW_CODE = "BLLD2019"
_SOURCE_DOC = "45/2019/QH14"
_EFFECTIVE = date(2021, 1, 1)
_SOURCE_STATUSES = {"curated_unverified", "verified_official"}
_CLAUSES = {
    (13, 1): (
        "Hợp đồng lao động là sự thỏa thuận giữa người lao động và người sử dụng lao động về việc làm có trả công, "
        "tiền lương, điều kiện lao động, quyền và nghĩa vụ của mỗi bên trong quan hệ lao động. "
        "Trường hợp hai bên thỏa thuận bằng tên gọi khác nhưng có nội dung thể hiện về việc làm có trả công, "
        "tiền lương và sự quản lý, điều hành, giám sát của một bên thì được coi là hợp đồng lao động."
    ),
    (20, 1): (
        "Hợp đồng lao động phải được giao kết theo một trong các loại sau đây: "
        "a) Hợp đồng lao động không xác định thời hạn là hợp đồng mà trong đó hai bên không xác định "
        "thời hạn, thời điểm chấm dứt hiệu lực của hợp đồng; "
        "b) Hợp đồng lao động xác định thời hạn là hợp đồng mà trong đó hai bên xác định thời hạn, "
        "thời điểm chấm dứt hiệu lực của hợp đồng trong thời gian không quá 36 tháng kể từ thời điểm có hiệu lực "
        "của hợp đồng."
    ),
    (98, 1): (
        "Người lao động làm thêm giờ được trả lương tính theo đơn giá tiền lương hoặc tiền lương thực trả "
        "theo công việc đang làm như sau: a) Vào ngày thường, ít nhất bằng 150%; "
        "b) Vào ngày nghỉ hằng tuần, ít nhất bằng 200%; "
        "c) Vào ngày nghỉ lễ, tết, ngày nghỉ có hưởng lương, ít nhất bằng 300% chưa kể tiền lương ngày lễ, "
        "tết, ngày nghỉ có hưởng lương đối với người lao động hưởng lương ngày."
    ),
    (105, 1): (
        "Thời giờ làm việc bình thường không quá 08 giờ trong 01 ngày và không quá 48 giờ trong 01 tuần."
    ),
    (105, 2): (
        "Người sử dụng lao động có quyền quy định thời giờ làm việc theo ngày hoặc tuần nhưng phải thông báo "
        "cho người lao động biết; trường hợp theo tuần thì thời giờ làm việc bình thường không quá "
        "10 giờ trong 01 ngày và không quá 48 giờ trong 01 tuần."
    ),
}
_PINNED_CLAUSES = {key: normalize_for_search(clause) for key, clause in _CLAUSES.items()}

_LAW_VERSION = re.compile(r"\b(?:blld|bo luat lao dong)(?: nam)? (\d{4})\b")
_OTHER_LAW = re.compile(r"\b(?:blds|blhs|bo luat dan su|bo luat hinh su|luat nuoc ngoai|bo luat cu)\b")
_CALENDAR_DATE = re.compile(r"\b(?:ngay|tai|vao|den) (\d{1,4}) (\d{1,2}) (\d{1,4})\b")
_CALENDAR_YEAR = re.compile(r"\bnam (\d{4})\b")
_ARTICLE = re.compile(r"\bdieu (\d+)\b")

_QUOTED = re.compile(r'“([^”\n]+)”|"([^"\n]+)"|‘([^’\n]+)’')
_TF_END = re.compile(
    r"(?:la )?(?:dung hay sai|dung sai)"
    r"(?: (?:giai thich(?: vi sao| tai sao| ngan gon)?|vi sao|tai sao|neu can cu(?: phap ly)?)){0,2}"
)
_TF_LABEL = re.compile(r"(?:nhận định|khẳng định)\s*(?:sau(?: đây)?\s*)?:\s*", re.IGNORECASE)
_TF_INTRO = re.compile(r"\b(?:nhận định|khẳng định)\s*(?:sau(?: đây)?\s*)?:?\s*$", re.IGNORECASE)
_SENTENCE_BREAK = re.compile(r"[.!?;]\s+|\n+")

_EMPLOYER = r"(?:co so|cua hang|cong ty|doanh nghiep|xuong)"
_CASE_DATE = re.compile(
    r"(?:ap dung phap luat viet nam(?: nam \d{4})?|"
    r"(?:ap dung phap luat viet nam )?(?:(?:tai|vao) )?(?:ngay )?"
    r"\d{1,4}(?: phay)? \d{1,2}(?: phay)? \d{1,4})"
)

_WEEKDAYS = {
    "thu hai": 0, "thu 2": 0, "thu ba": 1, "thu 3": 1, "thu tu": 2, "thu 4": 2,
    "thu nam": 3, "thu 5": 3, "thu sau": 4, "thu 6": 4, "thu bay": 5, "thu 7": 5, "chu nhat": 6,
}
_WEEKDAY_PATTERN = "(?:" + "|".join(_WEEKDAYS) + ")"
_DAY_RANGE = re.compile(rf"\b(?:tu )?({_WEEKDAY_PATTERN}) (?:den|toi) ({_WEEKDAY_PATTERN})\b")
_DAY_COUNT = re.compile(r"\b([1-7]) ngay (?:moi tuan|trong (?:mot |1 |01 )?tuan|mot tuan)\b")
_HOUR_NUMBER = r"[0-9]{1,2}(?: phay [0-9]{1,2})?"
_HOURS_QUANTITY = re.compile(rf"\b({_HOUR_NUMBER}) gio\b")
_DAILY_HOURS = rf"(?:moi ngay (?:lam |co )?{_HOUR_NUMBER} gio|{_HOUR_NUMBER} gio (?:moi ngay|ngay))"
_SCHEDULE_DAYS = rf"(?:{_DAY_RANGE.pattern}|(?:lam )?{_DAY_COUNT.pattern})"
_SCHEDULE = re.compile(
    rf"(?:{_EMPLOYER} (?:ap dung|cong bo|thong bao|quy dinh) )?"
    r"(?:lich(?: lam viec)?|thoi (?:gio|gian) lam viec) binh thuong "
    r"(?:theo|che do) (?P<period>ngay|tuan) "
    rf"(?:{_SCHEDULE_DAYS} {_DAILY_HOURS}|{_DAILY_HOURS} {_SCHEDULE_DAYS})"
)
_HOURS_CLAIM = re.compile(
    r"(?:lich(?: lam viec)? (?:nay|tren)|lich lam viec) "
    r"(?:(?P<claim>dap ung|tuan thu|phu hop(?: voi)?|khong vuot|vuot|vi pham) "
    r"(?:cac )?(?P<scope>gioi han|muc tran|quy dinh ve) thoi (?:gio|gian) lam viec binh thuong|(?P<lawful>hop phap))"
    r"(?: theo (?:khoan (?P<clause>[12]) )?dieu 105(?: blld ?2019| bo luat lao dong(?: nam)? 2019)?)?"
    rf"(?: vi moi ngay (?:chi )?(?:co |lam(?: viec)? )?(?P<reason>{_HOUR_NUMBER}) gio(?: lam viec)?)?"
)

_WORKERS = r"(?:nguoi lao dong|nhan vien|cong nhan)"
_SCHEDULE_REFERENCE = r"(?:lich(?: lam viec)?|thoi gio(?: lam viec)?)(?: nay| tren)?"
_NOTICE_ABSENT = re.compile(
    rf"(?:chua (?:co )?{_WORKERS} nao duoc (?:thong )?bao (?:ve )?{_SCHEDULE_REFERENCE}|"
    rf"(?:{_EMPLOYER} )?(?:chua|khong) (?:he )?(?:thong bao|bao|cong bo) "
    rf"(?:ve )?{_SCHEDULE_REFERENCE} cho {_WORKERS})"
)
_NOTICE_CONFIRMED = re.compile(
    rf"(?:(?:{_EMPLOYER} )?da (?:thong bao|bao) (?:ve )?{_SCHEDULE_REFERENCE} cho {_WORKERS}|"
    rf"{_WORKERS} da duoc (?:thong )?bao (?:ve )?{_SCHEDULE_REFERENCE})"
)

_AGREEMENT = re.compile(
    rf"(?:mot )?(?P<employer>{_EMPLOYER}(?: [a-z]+){{0,4}}?) (?:ky|giao ket|lap) "
    r"(?:voi )?(?P<worker>[a-z]+(?: [a-z]+){0,3}?) (?:mot )?"
    r"(?:van ban|hop dong|thoa thuan|giay to) (?:mang ten|ten goi la|goi la|dat ten)"
)
_COORDINATOR = r"(?:, (?:va )?|va )"
_CONTROL = r"(?:quan ly|dieu hanh|giam sat|chi dao)"
_ASSIGNER = re.compile(r"\btheo (?:ca|lich) do (?P<party>[a-z0-9 ]{1,55}?) (?:phan cong|sap xep|an dinh)\b")
_WORK_RECIPIENT = re.compile(r"\b(?:lam viec|thuc hien cong viec) cho (?P<party>[a-z0-9 ]{1,80})$")
_PAY_SOURCE = re.compile(r"\b(?:cua|tu|do) ([a-z0-9 ]{1,80})$")
_EMPLOYMENT_FACT = re.compile(
    r"(?P<work>(?:lam viec|thuc hien cong viec)"
    rf"(?: {_ASSIGNER.pattern}| cho [a-z0-9 ]{{1,80}})?) {_COORDINATOR}"
    r"(?P<pay>(?:(?:nhan|huong|duoc tra|duoc nhan|co) (?:tien )?(?:luong|thu lao)|duoc tra cong)"
    rf"(?: (?:hang|moi) (?:ngay|tuan|thang))?(?: {_PAY_SOURCE.pattern.removesuffix('$')})?) "
    rf"{_COORDINATOR}(?:chiu|duoi|theo) (?:su )?"
    rf"{_CONTROL}(?:(?: ,(?: va)?| va) {_CONTROL}){{0,3}}(?: truc tiep)?"
    r"(?: cua (?P<supervisor>[a-z0-9 ]{1,80}))?"
)
_UNCERTAIN_FACT = re.compile(
    r"\b(?:neu|gia su|khong|chua|chang|du kien|chi hua|thu viec|hoc nghe|tap nghe|thuc tap)\b"
)
_CONTRACT_CLAIM = re.compile(
    r"(?:van ban|thoa thuan|hop dong)(?: nay| tren)? "
    r"(?P<denies>khong (?:the )?)?(?:van )?(?:(?:co the )?duoc (?:coi|xem) la|la) hop dong lao dong"
    r"(?: du mang ten khac| vi (?:ten van ban|ten goi|van ban mang ten|thoa thuan mang ten)"
    r"(?: la)?(?: (?!va |hoac |nen )[a-z]+){1,12})?"
)

_DURATION_QUESTION = re.compile(
    r"(?:hop dong (?:lao dong )?(?:co thoi han|xac dinh thoi han) |thoi han (?:cua hop dong )?)?"
    r"(?:duoc an dinh |la |co the dai )?(?:toi da )?(?:bao lau|bao nhieu thang)(?: va tinh tu moc nao)?"
    r"|(?:thoi han )?(?:duoc )?tinh tu (?:moc|thoi diem) nao"
)
_SIGNING_DATE_QUESTION = re.compile(
    r"(?:neu|khi|truong hop) ngay ky (?:hop dong )?khac(?: voi)? "
    r"(?:ngay (?:hop dong )?co hieu luc|ngay hieu luc) thoi han toi da "
    r"(?:cua )?(?:loai|hop dong(?: lao dong)?) (?:xac dinh )?thoi han "
    r"(?:la )?bao (?:nhieu(?: thang)?|lau) va (?:bat dau |duoc )?tinh tu (?:ngay|moc|thoi diem) nao"
)
_DURATION_ANGLE = (
    r"(?:cach cac ben an dinh )?(?:thoi diem|thoi han) (?:cham dut|ket thuc) hieu luc(?: cua hop dong)?"
)
_INDEFINITE = r"khong xac dinh thoi han"
_FIXED = r"xac dinh thoi han"
_CONTRACT_TYPE = r"hop dong lao dong "
_COMPARISON = re.compile(
    r"(?:hay )?(?:so sanh|phan biet) (?:(?:su khac nhau )?giua )?"
    rf"{_CONTRACT_TYPE}(?:{_INDEFINITE} (?:va|voi|so voi) (?:{_CONTRACT_TYPE})?{_FIXED}"
    rf"|{_FIXED} (?:va|voi|so voi) (?:{_CONTRACT_TYPE})?{_INDEFINITE})"
    rf"(?: (?:ve|theo) {_DURATION_ANGLE})?"
    r"(?: theo (?:quy dinh (?:tai|cua) )?(?:khoan 1 )?dieu 20"
    r"(?: blld 2019| bo luat lao dong(?: nam)? 2019)?)?"
)


def _norm(text: str) -> str:
    # Preserve decimal hours when search normalization strips punctuation.
    return normalize_for_search(re.sub(r"(?<=\d)[,.](?=\d)", " phay ", text))


_WRITTEN_DATE = re.compile(
    r"(?<!\d)(\d{1,4})\s*([./-])\s*(\d{1,2})\s*\2\s*(\d{1,4})(?!\d)"
)


def _applies_on_requested_date(raw: str) -> bool:
    query = _norm(raw)
    if _OTHER_LAW.search(query) or any(year != "2019" for year in _LAW_VERSION.findall(query)):
        return False
    dated_query = _LAW_VERSION.sub("", query)
    today = vietnam_today()
    if any(not _EFFECTIVE.year <= int(year) <= today.year for year in _CALENDAR_YEAR.findall(dated_query)):
        return False
    dates = _CALENDAR_DATE.findall(dated_query)
    for first, _, middle, last in _WRITTEN_DATE.findall(raw):
        if (len(first), len(last)) not in {(4, 1), (4, 2), (1, 4), (2, 4)}:
            return False
        dates.append((first, middle, last))
    for first, middle, last in dates:
        year, month, day = (first, middle, last) if len(first) == 4 else (last, middle, first)
        try:
            if not _EFFECTIVE <= date(int(year), int(month), int(day)) <= today:
                return False
        except ValueError:
            return False
    return True


def _supports(evidence: Sequence[RetrievedDoc], article: int, clause: int) -> bool:
    expected = _PINNED_CLAUSES[article, clause]
    for doc in evidence:
        if (
            doc.doc_type != "article" or doc.law_code != _LAW_CODE
            or doc.article_number != article or doc.doc_id != f"{_LAW_CODE}_D{article}"
            or not doc.is_active or doc.effective_date != _EFFECTIVE.isoformat()
            or doc.source_doc != _SOURCE_DOC or doc.verification_status not in _SOURCE_STATUSES
            or doc.deprecation_warning
        ):
            continue
        marks = list(CLAUSE_LINE_RE.finditer(doc.content))
        candidates = [
            doc.content[mark.end():marks[index + 1].start() if index + 1 < len(marks) else None]
            for index, mark in enumerate(marks)
            if int(mark[1]) == clause
        ]
        if len(candidates) == 1 and normalize_for_search(candidates[0]) == expected:
            return True
    return False


def _tf_parts(query: str) -> tuple[str, str] | None:
    for quoted in _QUOTED.finditer(query):
        if _TF_END.fullmatch(_norm(query[quoted.end():])):
            facts = _TF_INTRO.sub("", query[:quoted.start()])
            claim = next(group for group in quoted.groups() if group is not None)
            return facts, _norm(claim)
    labels = list(_TF_LABEL.finditer(query))
    if len(labels) == 1:
        label = labels[0]
        match = re.fullmatch(r"(.+?) (?:la )?((?:dung hay sai|dung sai).*)", _norm(query[label.end():]))
        if match and _TF_END.fullmatch(match[2]):
            return query[:label.start()], match[1]
    return None


def _case_sentences(facts: str) -> list[str]:
    sentences = [sentence.strip() for sentence in _SENTENCE_BREAK.split(facts) if _norm(sentence)]
    if sentences:
        introduction, _, remainder = sentences[0].partition(",")
        if _CASE_DATE.fullmatch(_norm(introduction)):
            sentences[:1] = [remainder.strip()] if remainder.strip() else []
    return sentences


def _day_count(schedule: str) -> int | None:
    if day_range := _DAY_RANGE.search(schedule):
        first, last = (_WEEKDAYS[day] for day in day_range.groups())
        return last - first + 1 if first <= last else None
    if days := _DAY_COUNT.search(schedule):
        return int(days[1])
    return None


def _hours_number(value: str) -> Decimal:
    return Decimal(value.replace(" phay ", "."))


def _hours_label(value: Decimal) -> str:
    return format(value.normalize(), "f").replace(".", ",")


def _tf_answer(truth: bool, article: int, clause: int, explanation: str) -> str:
    verdict = "ĐÚNG" if truth else "SAI"
    return f"**{verdict}.**\n\n**Khoản {clause} Điều {article} Bộ luật Lao động 2019.**\n\n{explanation}"


def _working_hours(facts: str, claim: str, evidence: Sequence[RetrievedDoc]) -> str | None:
    claim_match = _HOURS_CLAIM.fullmatch(claim)
    sentences = [_norm(sentence) for sentence in _case_sentences(facts)]
    if not claim_match or not sentences:
        return None
    schedule, *notices = sentences
    schedule_match = _SCHEDULE.fullmatch(schedule)
    if not schedule_match:
        return None
    notice_missing = False
    notice_given = False
    for notice in notices:
        if _NOTICE_ABSENT.fullmatch(notice):
            notice_missing = True
        elif _NOTICE_CONFIRMED.fullmatch(notice):
            notice_given = True
        else:
            return None
    if notice_missing and notice_given:
        return None
    days = _day_count(schedule)
    quantity = _HOURS_QUANTITY.search(schedule)
    if days is None or not quantity:
        return None
    hours = _hours_number(quantity[1])
    if not 0 < hours <= 24:
        return None
    weekly = schedule_match["period"] == "tuan"
    clause, daily_limit = (2, 10) if weekly else (1, 8)
    if claim_match["clause"] and int(claim_match["clause"]) != clause:
        return None
    total = days * hours
    breaches = []
    if hours > daily_limit:
        breaches.append("trần ngày")
    if total > 48:
        breaches.append("trần tuần")
    covers_notice = bool(claim_match["lawful"] or claim_match["scope"] == "quy dinh ve")
    notice_missing = covers_notice and notice_missing
    # A numeric violation already disproves compliance. If the numbers fit,
    # reserve a broad conclusion for facts that establish the notice outcome.
    if not (breaches or notice_missing):
        if claim_match["lawful"]:
            return None
        if covers_notice and not notice_given:
            return None
    violates = bool(breaches or notice_missing)
    asserts_breach = claim_match["claim"] in {"vuot", "vi pham"}
    if reason := claim_match["reason"]:
        if asserts_breach or not violates or _hours_number(reason) != hours:
            return None
    if not _supports(evidence, 105, clause):
        return None
    schedule_type = "tuần" if weekly else "ngày"
    result = "Lịch này vượt " + " và ".join(breaches) + "." if breaches else (
        "Lịch này đáp ứng cả giới hạn ngày và giới hạn tuần."
    )
    if notice_missing:
        if not _supports(evidence, 105, 2):
            return None
        result += (" Theo khoản 2 Điều 105 Bộ luật Lao động 2019, người sử dụng lao động phải thông báo "
                   "cho người lao động biết lịch làm việc. Đề cho biết người sử dụng lao động "
                   "chưa thông báo lịch nên nghĩa vụ này chưa được thực hiện.")
    elif covers_notice and not breaches:
        if not _supports(evidence, 105, 2):
            return None
        result += (" Dữ kiện đã thông báo lịch cho người lao động cũng đáp ứng yêu cầu thông báo "
                   "tại khoản 2 Điều 105 Bộ luật Lao động 2019.")
    return _tf_answer(
        violates == asserts_breach, 105, clause,
        f"Với chế độ làm việc theo {schedule_type}, thời giờ làm việc bình thường tối đa là "
        f"{daily_limit} giờ/ngày và 48 giờ/tuần. Lịch đã nêu có "
        f"{days} ngày × {_hours_label(hours)} giờ/ngày = {_hours_label(total)} giờ/tuần. {result}",
    )


_ORGANIZATION = re.compile(
    r"(?:cong ty|doanh nghiep|cua hang|co so|xuong)(?: [a-z]+){1,5}"
)


def _entity_spelling(entity: str, sentence: str) -> str | None:
    words = list(re.finditer(r"[^\W_]+", sentence))
    parts = entity.split()
    for left in range(len(words) - len(parts) + 1):
        right = left + len(parts) - 1
        label = sentence[words[left].start():words[right].end()]
        if _norm(label) == entity:
            return label
    return None


def _separate_relationship_explanation(
    employer: str, recipient: str, facts: str, job_sentence: str, worker: str,
) -> str | None:
    if (not _ORGANIZATION.fullmatch(employer) or not _ORGANIZATION.fullmatch(recipient)
            or (recipient + " ").startswith(employer + " ")
            or (employer + " ").startswith(recipient + " ")
            or re.search(r"\b(?:thay mat|dai dien|uy quyen|cho thue lai|chi nhanh|cung tap doan)\b", _norm(facts))):
        return None
    signing_party = _entity_spelling(employer, facts)
    pay_party = _entity_spelling(recipient, job_sentence)
    worker_name = _entity_spelling(worker, job_sentence)
    if not (signing_party and pay_party and worker_name):
        return None
    return (
        "Điều kiện nhận diện hợp đồng lao động gồm việc làm có trả công, tiền lương và việc quản lý, "
        "điều hành, giám sát trong quan hệ giữa các bên của thỏa thuận. "
        "Tên gọi của văn bản không quyết định loại hợp đồng.\n\n"
        f"Văn bản được hỏi do {signing_party} ký với {worker_name}. Đề nêu "
        f"{worker_name} làm việc cho {pay_party} và cũng nhận lương từ bên này. "
        f"Những dữ kiện đó không đủ để coi văn bản với {signing_party} "
        "là hợp đồng lao động. Muốn kết luận như vậy, cần chứng minh chính văn bản đang xét thể hiện "
        "các dấu hiệu của quan hệ lao động giữa các bên ký.\n\n"
        f"**Phản ví dụ.** Nếu chính văn bản đó quy định {signing_party} giao việc, trả lương, "
        f"điều hành và giám sát công việc của {worker_name} thì hai bên đã giao kết hợp đồng lao động, "
        "dù đặt tên khác cho văn bản."
    )


def _employment_relationship(
    facts: str, claim: str, evidence: Sequence[RetrievedDoc], *, explain_separate_relationship: bool,
) -> str | None:
    claim_match = _CONTRACT_CLAIM.fullmatch(claim)
    if not claim_match or _UNCERTAIN_FACT.search(_norm(facts)):
        return None
    sentences = _case_sentences(facts)
    if len(sentences) != 2:
        return None
    agreement, sentence = sentences
    titles = list(_QUOTED.finditer(agreement))
    if len(titles) != 1 or _norm(agreement[titles[0].end():]):
        return None
    parties = _AGREEMENT.fullmatch(_norm(agreement[:titles[0].start()]))
    if not parties:
        return None
    labels = " , ".join(_norm(part) for part in sentence.split(","))
    labels = labels.removeprefix("theo van ban nay , ")
    worker_prefix = parties["worker"] + " "
    if not labels.startswith(worker_prefix):
        return None
    job = _EMPLOYMENT_FACT.fullmatch(labels[len(worker_prefix):])
    if not job:
        return None
    if not re.fullmatch(r"[\w ,()/-]{1,280}", sentence):
        return None

    employer = parties["employer"]

    def matches_employer(label: str) -> bool:
        label = re.sub(r"^(?:nguoi )?quan ly ", "", label)
        # "cua hang" may mean "cửa hàng", so also keep the unsplit form.
        aliases = (label, label.removeprefix("cua "))
        return any(
            employer == alias or (re.fullmatch(_EMPLOYER, alias) and employer.startswith(alias + " "))
            for alias in aliases
        )

    assigner = _ASSIGNER.search(job["work"])
    paid_by = _PAY_SOURCE.search(job["pay"])
    recipient = _WORK_RECIPIENT.search(job["work"])
    if (explain_separate_relationship and not claim_match["denies"] and " vi " not in claim
            and not assigner and paid_by and recipient and paid_by[1] == recipient["party"]
            and not matches_employer(recipient["party"])
            and job["supervisor"] in (None, recipient["party"])
            and _supports(evidence, 13, 1)):
        if explanation := _separate_relationship_explanation(
            employer, recipient["party"], facts, sentence, parties["worker"],
        ):
            return _tf_answer(False, 13, 1, explanation)
    if ((assigner and not matches_employer(assigner["party"]))
            or (paid_by and not matches_employer(paid_by[1]))
            or (recipient and not matches_employer(recipient["party"]))
            or (job["supervisor"] and not matches_employer(job["supervisor"]))
            or (not job["supervisor"] and not assigner)):
        return None
    assignment = ""
    if assigner:
        assignment = (" Việc phân ca thể hiện quyền quản lý công việc của bên giao việc."
                      if "theo ca" in assigner[0]
                      else " Việc sắp xếp lịch thể hiện quyền quản lý công việc của bên giao việc.")
    if not _supports(evidence, 13, 1):
        return None
    return _tf_answer(
        not bool(claim_match["denies"]), 13, 1,
        "Một thỏa thuận mang tên khác vẫn được coi là hợp đồng lao động nếu nội dung thể hiện "
        "việc làm có trả công, tiền lương và sự quản lý, điều hành, giám sát của một bên. "
        f"Theo đề, {sentence}.{assignment} Việc trả lương cho thấy công việc có trả công. "
        "Các dữ kiện về điều hành hoặc giám sát cho thấy công việc chịu sự quản lý của bên giao việc. "
        "Vì vậy, văn bản được coi là hợp đồng lao động.",
    )


def _compare_contracts(query: str, evidence: Sequence[RetrievedDoc]) -> str | None:
    sentences = [_norm(sentence) for sentence in _case_sentences(query)]
    if not sentences:
        return None
    comparison, *extra = sentences
    if not _COMPARISON.fullmatch(comparison):
        return None
    signing_date = len(extra) == 1 and _SIGNING_DATE_QUESTION.fullmatch(extra[0])
    if not signing_date and any(not _DURATION_QUESTION.fullmatch(sentence) for sentence in extra):
        return None
    if not _supports(evidence, 20, 1):
        return None
    return (
        "**Khoản 1 Điều 20 Bộ luật Lao động 2019** quy định hai loại hợp đồng lao động.\n\n"
        "- **Không xác định thời hạn** (điểm a khoản 1 Điều 20). Hai bên không ấn định thời hạn và thời điểm chấm dứt hiệu lực.\n"
        "- **Xác định thời hạn** (điểm b khoản 1 Điều 20). Hai bên ấn định thời hạn và thời điểm chấm dứt hiệu lực. "
        "Thời hạn tối đa là 36 tháng kể từ thời điểm hợp đồng có hiệu lực."
        + (" Khi ngày ký khác ngày có hiệu lực, thời hạn tối đa được tính từ ngày hợp đồng có hiệu lực." if signing_date else "")
    )


_NUMBER_WORDS = (
    "khong", "mot", "hai", "ba", "bon", "nam", "sau", "bay", "tam", "chin",
    "muoi", "muoi mot", "muoi hai", "muoi ba", "muoi bon", "muoi lam",
    "muoi sau", "muoi bay", "muoi tam", "muoi chin", "hai muoi",
    "hai muoi mot", "hai muoi hai", "hai muoi ba", "hai muoi bon",
)
_OVERTIME_WORDS = {word: Decimal(index) for index, word in enumerate(_NUMBER_WORDS) if index}
_OVERTIME_NUMBER = "(?:" + "|".join((_HOUR_NUMBER, *_OVERTIME_WORDS)) + ")"
_HOURLY_PAY = (
    r"(?:can cu (?:la|tinh la) )?(?:tien )?luong (?:gio )?thuc tra(?: theo cong viec dang lam)?"
    r"(?: dung lam can cu)? (?:la )?(?P<rate>[1-9][0-9]{0,8}) dong (?:moi |mot |1 |tren )?gio"
)
_OVERTIME_SHIFTS = (
    r"(?:lam them (?:gio )?(?:vao )?ban ngay (?:nguoi lao dong|(?:anh |chi |ong |ba )?[a-z]+) co"
    r"|(?:nguoi lao dong |(?:anh |chi |ong |ba )?[a-z]+ )?lam them (?:gio )?(?:vao )?ban ngay)"
    r" (?P<shifts>.+?)"
)
_OVERTIME_TASK = (
    r"(?:hay )?(?:giai thich (?:cach tinh|tung phep tinh) va )?(?:tinh|xac dinh|cho biet) "
    r"(?:tong )?(?:so )?(?:tien luong|luong|tien) lam them (?:gio )?(?:toi thieu|it nhat)"
    rf"(?: cong chung)?(?: cho (?P<total>{_OVERTIME_NUMBER}) gio(?: nay| tren)?)?"
)
_OVERTIME_ORDERS = tuple(re.compile(order + " " + _OVERTIME_TASK) for order in (
    _HOURLY_PAY + " " + _OVERTIME_SHIFTS,
    _OVERTIME_SHIFTS + " " + _HOURLY_PAY,
))
_SHIFT = re.compile(
    rf"(?P<hours>{_OVERTIME_NUMBER}) gio (?:vao )?ngay "
    r"(?:(?P<rest>nghi hang tuan)|(?:lam viec binh )?thuong)"
)


def _overtime_hours(value: str) -> Decimal:
    return _OVERTIME_WORDS[value] if value in _OVERTIME_WORDS else _hours_number(value)


def _dong(value: Decimal) -> str:
    whole, _, fraction = format(value, ",f").partition(".")
    tail = fraction.rstrip("0")
    return whole.replace(",", ".") + ("," + tail if tail else "")


def _day_overtime(query: str, evidence: Sequence[RetrievedDoc]) -> str | None:
    """Compute the statutory floor only for an explicit, single hourly rate."""
    if len(query) > 900 or re.search(r"[-−+<>~%]", query):
        return None
    text = re.sub(r"(?<![\d.,])\d{1,3}(?:\.\d{3}){1,2}(?=\s*đồng\b)",
                  lambda m: m[0].replace(".", ""), query, flags=re.I)
    text = re.sub(r"^áp dụng pháp luật việt nam (?:tại |vào )?ngày \d\d?/\d\d?/\d{4}[.,]?\s*", "",
                  text.strip(), flags=re.I)
    norm = _norm(text)
    work = next((match for order in _OVERTIME_ORDERS if (match := order.fullmatch(norm))), None)
    if not work:
        return None
    base = Decimal(work["rate"])
    shifts: dict[bool, Decimal] = {}
    for item in work["shifts"].split(" va "):
        part = _SHIFT.fullmatch(item)
        if not part:
            return None
        rest = bool(part["rest"])
        hours = _overtime_hours(part["hours"])
        if not 0 < hours <= 24 or rest in shifts:
            return None
        shifts[rest] = hours
    if work["total"] and _overtime_hours(work["total"]) != sum(shifts.values()):
        return None
    if not _supports(evidence, 98, 1):
        return None
    lines = []
    total = Decimal(0)
    for rest, hours in shifts.items():
        point, kind, percent = ("b", "ngày nghỉ hằng tuần", 200) if rest else ("a", "ngày thường", 150)
        amount = base * hours * percent / 100
        total += amount
        lines.append(
            f"- **{kind.capitalize()}** (điểm {point} khoản 1 Điều 98 Bộ luật Lao động 2019) "
            f"áp dụng mức tối thiểu {percent}%. "
            f"{_dong(base)} đồng/giờ × {_hours_label(hours)} giờ × {percent}% = **{_dong(amount)} đồng**."
        )
    return "\n".join(lines) + f"\n\nTổng tiền lương làm thêm ban ngày tối thiểu là **{_dong(total)} đồng**."


def disciplinary_example_issue(question: str, draft: str) -> str | None:
    """Keep a wage-deduction example from prescribing unsupported sanctions."""
    topic = normalize_for_search(question)
    if not (re.search(r"\b(?:cat luong|tru luong|phat tien)\b", topic)
            and re.search(r"\b(?:ky luat|noi quy|nguoi lao dong)\b", topic)):
        return None
    for sentence in re.split(r"[.!?;\n]+", draft):
        claim = normalize_for_search(sentence)
        # Split an explicit prohibition from any proposed alternative in the same sentence.
        for part in re.split(r"\b(?:ma phai|nhung co the|thay vao do|tuy nhien)\b", claim):
            if re.search(r"\b(?:khong|chua|cam|tranh|khong duoc phep)\b", part):
                continue
            if (re.search(r"\b(?:ky luat|ap dung|hinh thuc|xu ly)\b.{0,65}\bcanh cao\b", part)
                    or (re.search(r"\b(?:den tre|di tre|di muon|di lam muon|den muon)\b", claim)
                        and re.search(r"\bsa thai\b", part)
                        and not re.search(r"\b(?:dieu 125|tai pham|tu y bo viec)\b", claim))):
                return (
                    "Sửa ví dụ theo đúng căn cứ đã cấp. Chỉ minh họa việc cấm phạt tiền hoặc "
                    "cắt lương thay xử lý kỷ luật. Không tự đề xuất hình thức kỷ luật khác."
                )
    return None


def labor_answer(
    query: str, mode: str, evidence: Sequence[RetrievedDoc], *, explain_separate_relationship: bool = False,
) -> str | None:
    """Return a scoped answer only when a matching provision is in the evidence."""
    normalized = _norm(query)
    if not _applies_on_requested_date(query):
        return None
    explicit_articles = {int(number) for number in _ARTICLE.findall(normalized)}
    if mode == ArchetypeMode.TRUE_FALSE and (parts := _tf_parts(query)):
        facts, claim = parts
        if not explicit_articles - {105} and (result := _working_hours(facts, claim, evidence)):
            return result
        if not explicit_articles - {13}:
            return _employment_relationship(
                facts, claim, evidence, explain_separate_relationship=explain_separate_relationship,
            )
    if mode in {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT}:
        if not explicit_articles - {98} and "lam them" in normalized:
            return _day_overtime(query, evidence)
        if not explicit_articles - {20}:
            return _compare_contracts(query, evidence)
    return None
