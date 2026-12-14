"""Check a generated explanation against facts already established by VietLaw."""

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re

from VietLawAssist_Cloud_V2.backend.collateral import delivery_conflict
from VietLawAssist_Cloud_V2.backend.tf_verifier import tf_verdict_issue
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search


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


def _parse_cells(line: str) -> list[str]:
    return [cell.strip(" \t*'“”\x60") for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def _allocation_table(text: str) -> tuple[dict[str, int], dict[str, Fraction], bool]:
    amounts: dict[str, int] = {}
    fractions: dict[str, Fraction] = {}
    amount_col = name_col = fraction_col = None
    for line in text.splitlines():
        if line.count("|") < 2:
            amount_col = name_col = fraction_col = None
            continue
        cells = _parse_cells(line)
        normalized = [normalize_for_search(cell) for cell in cells]
        name_headers = [i for i, cell in enumerate(normalized) if cell.startswith(("nguoi huong", "nguoi thua ke", "nguoi nhan", "ho ten", "ten nguoi"))]
        amount_headers = [i for i, cell in enumerate(normalized) if "so tien" in cell or "gia tri" in cell]
        if name_headers and amount_headers:
            name_col, amount_col = name_headers[0], amount_headers[0]
            fraction_col = next((i for i, cell in enumerate(normalized) if "ty le" in cell), None)
            continue
        if name_col is None or amount_col is None:
            continue
        if all(re.fullmatch(r"[-: ]+", cell) for cell in cells):
            continue
        if max(name_col, amount_col, fraction_col or 0) >= len(cells):
            return {}, {}, False
        name = normalized[name_col]
        match = re.fullmatch(_AMOUNT + rf"(?:\s*({_CURRENCY})(?:\s+đồng)?)?", cells[amount_col], re.IGNORECASE)
        if not match or (amount := _money(match[1], match[2] or "")) is None:
            return {}, {}, False
        # Totals are validated against the net estate and the sum of the allocation rows.
        if name in ("tong", "tong cong", "tong phan bo"):
            name = ""
        if name in amounts:
            return {}, {}, False
        amounts[name] = amount
        if fraction_col is not None and name:
            try:
                fraction = cells[fraction_col].replace(" ", "")
                fractions[name] = Fraction(fraction[:-1].replace(",", ".")) / 100 if fraction.endswith("%") else Fraction(fraction)
            except (ValueError, ZeroDivisionError):
                return {}, {}, False
    return amounts, fractions, True


def _inheritance_issue(draft: str, reference: str, question: str, anchor: Mapping) -> str | None:
    if _STEPS.findall(draft) != list("12345"):
        return "Trình bày đủ năm bước thừa kế theo thứ tự trong kết quả tính đã kiểm chứng."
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
        name = normalize_for_search(row["heir_name"])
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
    amounts, fractions, valid = _allocation_table(draft)
    reported_total = amounts.pop("", total)
    state_in_table = state_share and amounts.get("nha nuoc") == state_share
    if state_in_table and "nha nuoc" not in expected:
        amounts.pop("nha nuoc")
    if not valid or reported_total != total or amounts != expected:
        return "Giữ nguyên người hưởng và số tiền của từng người trong bảng phân bổ đã kiểm chứng."
    for row in rows:
        name, fraction = normalize_for_search(row["heir_name"]), row.get("exact_fraction")
        if name not in fractions or not fraction:
            continue
        try:
            if fractions[name] != Fraction(fraction):
                return "Tỷ lệ trong bảng phải khớp phép chia đã kiểm chứng."
        except (ValueError, ZeroDivisionError, TypeError):
            return "Chưa đối chiếu được tỷ lệ hưởng thừa kế."
    first_step = _money_values(_STEPS.split(draft)[2])
    if not first_step or first_step[-1] != total:
        return "Nêu số tiền di sản ròng đã tính ở bước thứ nhất."
    approved = _money_mentions(reference) | _money_mentions(question) | set(expected.values()) | {total, state_share}
    if _money_mentions(draft) - approved:
        return "Chỉ dùng các số tiền có trong dữ kiện hoặc phép tính đã kiểm chứng."
    for sentence in re.split(r"\.(?!\d)|[!?\n;]", draft):
        amounts_in_sentence = _money_mentions(sentence)
        if not amounts_in_sentence:
            continue
        norm = normalize_for_search(sentence)
        for name, amount in {**expected, "nha nuoc": state_share}.items():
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


def _criminal_age_issue(draft: str, reference: str, anchor: Mapping) -> str | None:
    years = anchor.get("age_years")
    if type(years) not in (int, float) or not 0 <= years < 200:
        return "Thiếu kết quả tính tuổi để đối chiếu lời giải."
    # The solver stores decimal years. Calendar months come from its date calculation.
    years = int(years)
    age_labeled = normalize_for_search(reference)
    month = next((int(m[2]) for m in _AGE.finditer(age_labeled) if int(m[1]) == years and m[2] is not None), None)
    expected_verdict = anchor.get("age_requirement_met")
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
        if anchor.get("criminal_liability_determined") is False:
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
                return "Giữ đủ bốn mặt cấu thành và tách lý trí, ý chí trong mặt chủ quan khi đã có căn cứ."
    return None
