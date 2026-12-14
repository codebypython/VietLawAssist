"""Check a generated explanation against facts already established by VietLaw."""

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re

from VietLawAssist_Cloud_V2.backend.collateral import delivery_conflict
from VietLawAssist_Cloud_V2.backend.inheritance_ledger import CASH, allocation_ledger, name_key, parse_money_cell, total_claims_match
from VietLawAssist_Cloud_V2.backend.tf_minor_transactions import minor_transaction_explanation_issue
from VietLawAssist_Cloud_V2.backend.tf_verifier import civil_test_source_requirements, tf_verdict_issue
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search


VPPL_FAULT_REPAIR_GUIDANCE = (
    "Trong mục Mặt chủ quan, viết riêng hai mục: "
    "Lý trí — đối chiếu dữ kiện về khả năng nhận thức hành vi và thấy trước hậu quả. "
    "Ý chí — đối chiếu dữ kiện về việc mong muốn, chấp nhận, tin ngăn ngừa được "
    "hoặc không dự liệu hậu quả. Nếu dữ kiện xác lập không có lỗi, nêu căn cứ. "
    "Nếu thiếu dữ kiện, chỉ rõ mục nào chưa đủ dữ kiện và không suy đoán lỗi."
)


_CURRENCY = r"(?:tỷ|tỉ|triệu|nghìn|ngàn|vnd|vnđ|đồng|đ)"
_AMOUNT = r"(?<![\w.,/])([+\-−]?(?:[0-9]{1,3}(?:[.,\u00a0\u202f ][0-9]{3})+|[0-9]+)(?:[.,][0-9]+)?)(?![0-9.,/])"
_MONEY = re.compile(_AMOUNT + rf"\s*({_CURRENCY})\b", re.IGNORECASE)
_STEPS = re.compile(r"^\s{0,3}(?:#{1,6}\s+)?\**\s*Bước\s+([0-9]+)\b", re.IGNORECASE | re.MULTILINE)
_TF = re.compile(r"^(?:ket luan )?(?:(?:nhan dinh|menh de|khang dinh)(?: (?:nay|tren))? (?:la )?)?(khong dung|khong chinh xac|dung|sai)\b")
_AGE = re.compile(r"\b([0-9]+) tuoi(?: ([0-9]+) thang)?\b")
_AGE_FACT = re.compile(r"\b(?:tuoi (?:cua nguoi|khi thuc hien|tai thoi diem|la)|khi thuc hien hanh vi|tai thoi diem thuc hien hanh vi)\b")
_AGE_THRESHOLD = re.compile(r"(?:\btu (?:du )?|\bduoi |\btren |\bden (?:duoi )?)$")
_AGE_LABEL = re.compile(r"\b(?:dac biet nghiem trong|rat nghiem trong|it nghiem trong|nghiem trong)\b")
_AGE_VERDICT = re.compile(
    r"\b(?P<no>khong |chua )?(?:dap ung|du|dat)(?: (?:dieu kien|moc))? tuoi\b"
)
_GUILT = re.compile(
    r"\b(?:co toi|(?:chac chan |bat buoc )?phai chiu (?:trach nhiem hinh su|tnhs))\b"
)
_UNQUALIFIED_EXONERATION = re.compile(
    r"\b(?:khong|chua) (?:(?:phai |can )?chiu|bi truy cuu) (?:trach nhiem hinh su|tnhs)\b"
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
_CONDITIONAL_OR_NEGATIVE = re.compile(
    r"\b(?:khong|chua|neu|chi khi|tuy|co the|can xem xet|can doi chieu)\b"
)
_SEVERITIES = {
    "LESS_SERIOUS": "it nghiem trong",
    "SERIOUS": "nghiem trong",
    "VERY_SERIOUS": "rat nghiem trong",
    "EXTREMELY_SERIOUS": "dac biet nghiem trong",
}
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


def _inheritance_issue(draft: str, reference: str, question: str, anchor: Mapping) -> str | None:
    if _STEPS.findall(draft) != list("12345"):
        return "Trình bày đủ năm bước thừa kế theo thứ tự trong kết quả tính đã kiểm chứng."
    if anchor.get("representation_steps") and (issue := _representation_issue(draft, question, reference, anchor)):
        return issue
    if anchor.get("status") == "CONDITIONAL" or anchor.get("assumptions"):
        normalized = normalize_for_search(draft)
        assumptions = anchor.get("assumptions", ())
        if not assumptions or any(normalize_for_search(a) not in normalized for a in assumptions):
            return "Nêu đầy đủ giả định và điều kiện áp dụng của phép chia."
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
            if claim.ratio is not None and ratio is not None and claim.ratio != ratio:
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
        return "Kết luận tổng phân bổ phải khớp di sản ròng và số làm tròn đã kiểm chứng."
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


def _criminal_age_issue(draft: str, reference: str, anchor: Mapping) -> str | None:
    years = anchor.get("age_years")
    if type(years) not in (int, float) or not 0 <= years < 200:
        return "Thiếu kết quả tính tuổi để đối chiếu lời giải."
    proof = anchor.get("penalty_classification")
    if isinstance(proof, Mapping):
        if issue := _supplementary_penalty_issue(draft, proof):
            return issue
    # The solver stores decimal years. Calendar months come from its date calculation.
    years = int(years)
    age_labeled = normalize_for_search(reference)
    month = next((int(m[2]) for m in _AGE.finditer(age_labeled) if int(m[1]) == years and m[2] is not None), None)
    expected_verdict = anchor.get("age_requirement_met")
    # Compare a declared maximum only for an identified single bracket.
    # A list of potential penalties in the legal text is a distinct fact.
    maximum = _MAXIMUM_ASSERTION.search(age_labeled) if anchor.get("status") != "CONDITIONAL" else None
    severity = _SEVERITIES.get(anchor.get("severity_resolved", ""))
    subject = normalize_for_search(anchor.get("subject_name") or "")
    age_found = verdict_found = severity_found = False
    for sentence in re.split(r"\.(?!\d)|[!?\n;]", draft):
        text = normalize_for_search(sentence)
        subject_found = bool(subject and re.search(rf"\b{re.escape(subject)}\b", text))
        fact = subject_found or _AGE_FACT.search(text)
        for match in _AGE.finditer(text):
            if _AGE_THRESHOLD.search(text[:match.start()]):
                continue
            age_claim = int(match[1])
            months = int(match[2]) if match[2] is not None else None
            if fact and (age_claim != years or (month is not None and months != month)):
                return "Giữ nguyên tuổi đã tính tại thời điểm thực hiện hành vi."
            if age_claim == years and (month is None or months == month):
                age_found = True
        severities = _AGE_LABEL.findall(text)
        if severity and severities:
            generic = re.search(
                r"\b(?:cac loai|gom|bon loai|phan thanh|theo cac muc|dieu kien de|"
                r"chua dat|khong dat|chi ap dung|chi chiu|phai dat)\b", text,
            )
            if not generic and any(item != severity for item in severities):
                return "Phân loại mức độ theo đúng khung hình phạt đã đối chiếu."
            severity_found |= severity in severities
        for conclusion in _AGE_VERDICT.finditer(text):
            before = text[:conclusion.start()]
            if re.search(r"\b(?:neu|truong hop|gia su)\b", before) and not subject_found:
                continue
            met = conclusion["no"] is None
            if type(expected_verdict) is bool and met != expected_verdict:
                return "Kết luận về điều kiện tuổi phải khớp kết quả đã kiểm chứng."
            verdict_found |= met is expected_verdict
        if maximum is not None and (stated := _MAXIMUM_ASSERTION.search(text)):
            if stated["alternative"] or stated["first"] != maximum["first"]:
                return "Phân biệt các hình phạt mà khung cho phép với mức cao nhất của chính khung đó."
        if anchor.get("criminal_liability_determined") is False:
            exoneration = _UNQUALIFIED_EXONERATION.search(text)
            if exoneration and not _EXPLICIT_AGE_QUALIFIER.search(text):
                return "Nêu rõ kết luận chưa đáp ứng điều kiện tuổi đối với khung đang xét."
            for claim in _GUILT.finditer(text):
                before = text[:claim.start()]
                if not _CONDITIONAL_OR_NEGATIVE.search(before):
                    return "Chỉ kết luận điều kiện tuổi. Cần các căn cứ khác trước khi kết luận có tội hoặc phải chịu trách nhiệm hình sự."
    if not age_found:
        return "Nêu tuổi đã tính tại thời điểm thực hiện hành vi."
    if severity and not severity_found:
        return "Nêu loại tội phạm theo Điều 9 đã đối chiếu."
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
        components = ("khach quan", "chu quan", "chu the", "khach the", "ly tri", "y chi")
        for term in components:
            if term in normalize_for_search(reference) and term not in normalized:
                return VPPL_FAULT_REPAIR_GUIDANCE if term in {"ly tri", "y chi"} else "Giữ đủ bốn mặt cấu thành và tách lý trí, ý chí trong mặt chủ quan khi đã có căn cứ."
    return None
