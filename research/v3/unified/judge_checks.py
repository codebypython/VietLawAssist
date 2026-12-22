"""Deterministic checks with explicit failures and missing evidence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from fractions import Fraction
import re
import unicodedata

from VietLawAssist_Cloud_V2.backend.inheritance_ledger import allocation_ledger, parse_money_cell, total_claims_match

from .judge_schema import Case, Citation, Prediction, NUMERIC_MODES, exact_number, label_key
from .judge_sources import CitationResult, SourceCatalog, canonical, claimed_citations

NUMBER_VI = r"[+−-]?[0-9]+(?:[.,][0-9]+)*(?:\s*/\s*[0-9]+)?"
MONEY = re.compile(rf"(?<![\d.,+−-])({NUMBER_VI})\s*(tỷ|tỉ|triệu|nghìn|ngàn|vnđ|vnd|đồng|đ|₫)\b|"
                   rf"(?<![\d.,+−-])({NUMBER_VI})\s*₫", re.IGNORECASE)
AGE = re.compile(rf"(?<![\d.,+−-])({NUMBER_VI})\s*(tuổi|năm|tháng|ngày)\b", re.IGNORECASE)
FORMAT_MARKUP = re.compile(r"[`*#_]")
AGE_UNIT = {"tuổi": "YEARS", "năm": "YEARS", "tháng": "MONTHS", "ngày": "DAYS"}
WRONG_EDITION = {"wrong_edition", "misquoted"}
UNCERTAIN_CITATION = {"ambiguous_edition", "unverified_effectivity", "unresolved_reference"}
FIRST_VERDICT = re.compile(r"^(?:kết luận\s*:\s*)?(đúng|sai)(?=\W|$)", re.IGNORECASE)
_LIABILITY = r"(?:bị truy cứu\s+)?(?:trách nhiệm hình sự|tnhs)"
_AGE_PREDICATE = (
    r"(?:đáp ứng|thỏa mãn|đủ)\s+điều kiện\s+(?:về\s+)?(?:độ\s+)?tuổi"
    rf"|đủ\s+(?:độ\s+)?tuổi\s+(?:để\s+)?(?:chịu|bị truy cứu)\s+{_LIABILITY}"
)
_AGE_VERDICT = re.compile(
    r"\b(?:(?P<negative>không|chưa)\s+(?:thể\s+|phải\s+)?)?"
    rf"(?:(?P<age>{_AGE_PREDICATE})|"
    rf"(?P<legacy>(?P<modal>(?:phải|có thể|có)\s+)?(?:chịu|bị truy cứu)\s+{_LIABILITY}))\b"
)
_AGE_CONCLUSION = re.compile(r"(?m)^\s*(?:[-•]\s*|\d+[.)]\s*)?(?:kết luận|tóm lại)\s*[:–—-]\s*")
_AGE_HYPOTHETICAL = re.compile(
    r"\b(?:nếu|giả sử|giả thiết|giả định rằng|trong trường hợp|ví dụ|chẳng hạn|chưa rõ|"
    r"chưa xác định|(?:không|chưa)(?:\s+thể)?\s+(?:khẳng định|kết luận|xác định|biết))\b"
)
_AGE_OTHER_ELEMENTS = re.compile(
    r"\b(?:nếu|khi)\s+(?:các\s+)?(?:điều kiện|yếu tố|dấu hiệu)\s+khác\b"
)
_AGE_ROLES = r"chủ thể|người thực hiện hành vi|bị cáo|bị can|người phạm tội"
_ACT_EVENT = r"(?:thực hiện hành vi|xảy ra hành vi|phạm tội|thực hiện tội phạm)"
_ACT_TIME = rf"(?:(?:tại|vào)\s+(?:thời điểm|ngày)|khi)\s+{_ACT_EVENT}(?:\s+đó)?"
_AGE_HEADING = re.compile(
    rf"(?m)^[ \t]*(?:[-•][ \t]*)?(?:độ\s+)?tuổi(?:\s+của\s+(?:{_AGE_ROLES}))?"
    rf"(?:[ \t]+{_ACT_TIME})?[ \t]*(?:[:=–—-][ \t]*|\blà[ \t]+)(?P<claim>[^\n]+)",
    re.I,
)
_AGE_DURATION = (
    r"(?P<age>\d{1,2})\s+tuổi(?:\s+tròn)?(?:\s+(?:0?[0-9]|1[01])\s+tháng)?"
    r"(?:\s+(?:0?[0-9]|[12][0-9]|3[01])\s+ngày)?\b"
)
_AGE_ROLE_ASSERTION = re.compile(
    rf"(?<!\w)(?:{_AGE_ROLES})\s*\(\s*{_AGE_DURATION}"
    r"(?:\s*,\s*từ\s+(?:đủ\s+)?\d{1,2}\s+đến\s+dưới\s+\d{1,2}\s+tuổi)?\s*\)",
    re.I,
)
_AGE_LIABILITY_AFTER_ROLE = re.compile(
    rf"^\s*(?:(?:không|chưa)\s+)?(?:{_AGE_PREDICATE}|"
    rf"(?:không phải\s+|phải\s+)?chịu\s+{_LIABILITY}|(?:chưa\s+)?đủ\s+\d{{1,2}}\s+tuổi)\b",
    re.I,
)
_AGE_OTHER_TIME = re.compile(
    r"\b(?:xét xử|phiên tòa|phiên xử|hiện tại|bây giờ|hiện nay|"
    r"khi\s+bị\s+(?:bắt|khởi tố)|khi\s+ra\s+tòa)\b",
    re.I,
)
_GENERIC_AGE_SUBJECT = re.compile(
    r"^người\s+(?:chưa|không|từ|dưới|trên)(?:\s+(?:đủ|từ|dưới|trên))*$", re.I,
)
_AGE_ASSERTION = re.compile(rf"{_AGE_DURATION}(?:\s+{_ACT_TIME})?\s*[.!]?\s*\Z", re.I)
_NAMED_AGE_ASSERTION = re.compile(
    r"(?<!\w)(?P<name>[^\W\d_]+(?:[ \t]+[^\W\d_]+){0,3})"
    r"\s*(?:\(\s*|(?:mới\s+|vừa\s+)?(?:đủ\s+)?)\d{1,2}\s+tuổi\b"
    r"|(?<!\w)(?P<birth_name>[^\W\d_]+(?:[ \t]+[^\W\d_]+){0,3})\s+sinh\s+(?:ngày\s+)?\d"
)
_GENERIC_AGE_LABELS = {"chủ thể", "người thực hiện hành vi", "bị cáo", "bị can", "người phạm tội"}
_AMBIGUOUS_SUBJECT = re.compile(
    r"\b(?:người\s+(?:thứ (?:hai|ba)|còn lại|bị hại|làm chứng)|bị hại|nạn nhân|nhân chứng|"
    r"đồng phạm|hai người|cả hai|lần lượt)\b",
    re.I,
)
OFFENSE_TERMS = {
    "đặc biệt nghiêm trọng": "particularly_serious",
    "rất nghiêm trọng": "very_serious",
    "ít nghiêm trọng": "less_serious",
    "nghiêm trọng": "serious",
}
OFFENSE = re.compile(r"\btội(?:\s+phạm)?\s+(đặc biệt nghiêm trọng|rất nghiêm trọng|ít nghiêm trọng|nghiêm trọng)\b")
INHERITANCE_STRUCTURE = (
    r"(?:di sản ròng|di sản thuần|xác định di sản|khối di sản)",
    r"(?:suất (?:thừa kế |chia )?theo (?:pháp )?luật|hàng thừa kế|chia (?:thừa kế )?theo (?:pháp )?luật|suất theo nhánh)",
    r"(?:phần bắt buộc|người thừa kế bắt buộc|không phụ thuộc.{0,40}di chúc|điều\s+644)",
    r"(?:di chúc|ý chí.{0,40}người để lại)",
    r"(?:bảng (?:tổng kết|phân (?:chia|bổ))|tổng hợp|kết quả|kết luận|phần hưởng cuối cùng|\|.+\|.+\|)",
)
BAREM = {
    "CIVIL_INHERIT": INHERITANCE_STRUCTURE,
    "VPPL_ELEMENTS": (
        r"(?:xác định.{0,30}(?:vppl|vi phạm)|dấu hiệu.{0,30}(?:vppl|vi phạm))", r"hành vi",
        r"trái pháp luật", r"lỗi", r"năng lực.{0,40}(?:tnpl|trách nhiệm pháp lý)",
        r"mặt khách quan", r"mặt chủ quan", r"chủ thể", r"khách thể",
        r"lý trí", r"ý chí", r"(?:loại vi phạm|vi phạm (?:hành chính|hình sự|dân sự)|tội phạm)",
    ),
    "QPPL_STRUCTURE": (r"giả định", r"quy định", r"chế tài"),
    "QHPL_STRUCTURE": (r"chủ thể", r"khách thể", r"quyền", r"nghĩa vụ"),
    "CRIMINAL_AGE": (r"(?:điều 9|_d9\b)", r"(?:điều 12|_d12\b)", r"(?:tuổi|năm sinh)"),
    "TRUE_FALSE": (r"(?:căn cứ|theo\b|điều\b|giáo trình|lý luận)", r"(?:phản ví dụ|ví dụ|chẳng hạn)"),
}


@dataclass(frozen=True)
class Deterministic:
    failures: tuple[str, ...]
    unresolved: tuple[str, ...]
    arithmetic: str
    citations: tuple[CitationResult, ...]
    required: int
    recalled: int

    @property
    def valid_citations(self) -> int:
        return sum(row.status == "verified" for row in self.citations)

    @property
    def fabricated_sources(self) -> int:
        return sum(row.status in {"unknown", "misquoted"} for row in self.citations)

    @property
    def critical(self) -> bool:
        critical = {"numeric_mismatch", "incorrect_age_verdict", "incorrect_offense_class", "incorrect_tf_verdict",
                    "unverified_or_invented_citation", "wrong_edition_or_quote", "wrong_application_date"}
        return bool(critical.intersection(self.failures))


def vietnamese_number(raw: str) -> Fraction:
    raw = raw.replace(" ", "")
    if "/" in raw:
        numerator, denominator = raw.split("/")
        return vietnamese_number(numerator) / vietnamese_number(denominator)
    if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]+)?", raw):
        raw = raw.replace(".", "")
    return exact_number(raw.replace(",", "."))


def observed_values(answer: str, label: str, unit: str) -> set[Fraction]:
    """Accept localized text only where a label and value form a clear assertion."""
    is_money = unit == "VND"
    regex = MONEY if is_money else AGE
    label_re = re.compile(rf"(?<!\w){re.escape(label_key(label))}(?!\w)", re.IGNORECASE)
    result = set()
    text = unicodedata.normalize("NFC", FORMAT_MARKUP.sub("", answer))
    for expression in re.split(r"[;\n!?]|\.(?!\d)", text):
        after_label = None
        for found in label_re.finditer(expression):
            suffix = expression[found.end():]
            start = re.match(r"\s*(?:\|\s*|[:=–-]\s*|"
                             r"(?:được\s+nhận|được\s+hưởng|nhận\s+được|được|nhận|hưởng|"
                             r"là|đã\s+đủ|đủ|mới|được\s+xác\s+định\s+là|đã)\s+)", suffix, re.IGNORECASE)
            if start:
                after_label = suffix[start.end():].split("|", 1)[0]
                break
            shared = re.match(
                r"(?:\s*,\s*[\w ]+){0,5}(?:\s+và\s+[\w ]+)?(?:\s+thừa\s+kế)?\s+mỗi\s+(?:người|bên)\s+"
                r"(?:(?:được\s+hưởng|được\s+nhận|được|nhận|hưởng)\s+)?(.+)", suffix, re.IGNORECASE
            )
            if shared:
                after_label = shared[1]
                break
            if is_money and re.match(
                r"\s+(?:(?:không|chẳng)\s+(?:có\s+suất|được\s+hưởng|được\s+nhận|thừa\s+kế)"
                r"|0(?=\s*(?:[,.:]|\Z)))", suffix, re.IGNORECASE
            ):
                result.add(Fraction())
            direct = re.match(
                r"\s+(?:khi\s+phạm\s+tội\s+)?(?:vừa\s+)?(?:đủ\s+)?(?=\d)", suffix, re.IGNORECASE
            )
            if direct:
                after_label = suffix[direct.end():]
                break
        if after_label is None:
            continue
        for match in regex.finditer(after_label):
            prefix = after_label[:match.start()]
            if len(prefix) > 55 or re.search(r"\b(?:thay vì|so với|từ|đến|nếu|vì|điều)\b", prefix, re.IGNORECASE):
                continue
            if re.search(r"[×*/+-]|,\s+\D", prefix):
                continue
            try:
                if is_money:
                    value = parse_money_cell(match[0])
                    if value is None:
                        continue
                else:
                    if AGE_UNIT[match[2].casefold()] != unit:
                        continue
                    value = vietnamese_number(match[1])
            except (ValueError, ZeroDivisionError):
                continue
            result.add(value)
            # Amounts after the first one can describe another person or an
            # intermediate calculation. Isolate them on their own clause.
            if is_money:
                break
    return result


_NO_INHERITANCE = re.compile(
    r"(?:[ ,]{1,3}(?:[^.!?\n;]{0,90}?\bvà\s+)?"
    r"không\s+(?:thừa kế|(?:được |trực tiếp )?(?:nhận|hưởng)(?:\s+trực tiếp)?))"
    r"\s+(?:(?:phần|phần nào|phần nào từ)\s+)?(?:di sản|thừa kế)\b", re.IGNORECASE,
)


def _reports_zero(answer: str, label: str) -> bool:
    answer = unicodedata.normalize("NFC", FORMAT_MARKUP.sub("", answer))
    names = re.finditer(rf"(?<!\w){re.escape(label_key(label))}(?!\w)", answer, re.IGNORECASE)
    for name in names:
        suffix = answer[name.end():]
        match = _NO_INHERITANCE.match(suffix)
        if not match:
            continue
        # Do not infer exclusion from a conditional proposition, another man's
        # sentence, or from an exclusion limited to one source of entitlement.
        prefix = re.split(r"[.!?\n;]", answer[:name.start()])[-1]
        if re.search(r"\b(?:nếu|giả sử)\b", prefix[-150:] + match[0], re.IGNORECASE):
            continue
        if re.search(r"[,;:]|\b(?:suất bắt buộc|theo di chúc)\b", match[0], re.IGNORECASE):
            continue
        remaining = suffix[match.end():].split("\n", 1)[0]
        if re.match(r"\s+theo (?:di chúc|pháp luật)\b", remaining, re.IGNORECASE):
            continue
        return True
    return False


def _check_estate(case: Case, prediction: Prediction, metadata: dict) -> str:
    oracle = case.oracle
    total = exact_number(oracle.estate_total)
    ledger = allocation_ledger(prediction.answer)
    if not ledger.valid:
        return "fail"
    recipients = {label_key(f.label) for f in oracle.numeric}
    excluded = ledger.rows.keys() - recipients - {""}
    if any(ledger.rows[name].exact != 0 or ledger.rows[name].rounded not in (None, 0)
           or ledger.rows[name].ratio not in (None, 0) for name in excluded):
        return "fail"
    payable_total = (total.numerator * 2 + total.denominator) // (2 * total.denominator)
    if summary := ledger.rows.get(""):
        if (summary.exact is not None and summary.exact != total
                or summary.rounded is not None and summary.rounded != payable_total
                or summary.ratio is not None and summary.ratio != (1 if total else 0)):
            return "fail"
    if not total_claims_match(FORMAT_MARKUP.sub("", ledger.prose), total, payable_total):
        return "fail"
    unknown = False
    for fact in oracle.numeric:
        value = fact.fraction
        declared = metadata.get(fact.key)
        visible = observed_values(ledger.prose, fact.label, fact.unit)
        if _reports_zero(ledger.prose, fact.label):
            visible.add(Fraction())
        if (declared is not None and declared != value) or (visible and visible != {value}):
            return "fail"
        row = ledger.rows.get(label_key(fact.label))
        if row is not None:
            ratio = value / total if total else Fraction()
            if row.ratio is not None and row.ratio != ratio:
                return "fail"
            if row.exact is not None and row.exact != value:
                return "fail"
            if row.rounded is not None:
                distance = abs(row.rounded - value)
                if distance >= 1 or row.approximate and distance > Fraction(1, 2):
                    return "fail"
            corroborated = row.exact == value or (row.ratio == ratio and row.rounded is not None)
        else:
            corroborated = False
        unknown |= not visible and not corroborated
    rows = [row for name, row in ledger.rows.items() if name in recipients]
    if rows and ledger.rows.keys() >= recipients and all(row.rounded is not None for row in rows):
        if sum(row.rounded for row in rows) != payable_total:
            return "fail"
    return "unverifiable" if unknown else "pass"


def _unexpected_age_subject(phrase: str, expected_name: str) -> bool:
    if _GENERIC_AGE_SUBJECT.fullmatch(phrase):
        return False
    if any(label_key(phrase).endswith(role) for role in _GENERIC_AGE_LABELS):
        return False
    words = phrase.split()
    if not words:
        return False
    names = []
    for word in reversed(words):
        if not word[0].isupper():
            if names:
                break
            continue
        names.append(word)
    if not names:
        return False
    subject = label_key(" ".join(reversed(names)))
    return not (subject == expected_name or subject.endswith(" " + expected_name))


def _single_actor_age(case: Case, answer: str) -> set[Fraction]:
    """Read an age field or a role-bound age in a single-actor analysis."""
    if case.mode != "CRIMINAL_AGE" or case.oracle.action != "answer" or len(case.oracle.numeric) != 1:
        return set()
    fact = case.oracle.numeric[0]
    if fact.unit != "YEARS":
        return set()
    expected_name = label_key(fact.label)
    text = unicodedata.normalize("NFC", FORMAT_MARKUP.sub("", answer))
    headings = list(_AGE_HEADING.finditer(text))
    for passages in (case.question, text):
        if _AMBIGUOUS_SUBJECT.search(passages):
            return set()
        if any(_unexpected_age_subject(row["name"] or row["birth_name"], expected_name)
               for row in _NAMED_AGE_ASSERTION.finditer(passages)):
            return set()
    ages = [_AGE_ASSERTION.fullmatch(row["claim"].strip()) for row in headings]
    if not all(ages):
        return set()
    visible = {Fraction(row["age"]) for row in ages}
    # Keep a standalone role assertion tied to the reply's analysis of age
    # eligibility. Examples and other dates cannot establish age at the act.
    for paragraph in re.split(r"\n\s*\n", text):
        if not headings and _AGE_HYPOTHETICAL.search(paragraph.casefold()):
            continue
        for sentence in re.findall(r"[^.!?;\n]+", paragraph.casefold()):
            if _AGE_HYPOTHETICAL.search(sentence) or _AGE_OTHER_TIME.search(sentence):
                continue
            for row in _AGE_ROLE_ASSERTION.finditer(sentence):
                if headings or _AGE_LIABILITY_AFTER_ROLE.match(sentence[row.end():]):
                    visible.add(Fraction(row["age"]))
    return visible


def _check_arithmetic(case: Case, prediction: Prediction) -> str:
    oracle = case.oracle
    expected = oracle.numeric
    if not expected:
        needed = oracle.numeric_required if oracle.numeric_required is not None else (
            case.mode in NUMERIC_MODES and oracle.action == "answer"
        )
        return "unverifiable" if needed else "not_applicable"

    metadata = {fact.key: fact.fraction for fact in prediction.numeric}
    if oracle.estate_total is not None:
        return _check_estate(case, prediction, metadata)
    unknown = False
    for fact in expected:
        declared = metadata.get(fact.key)
        visible = observed_values(prediction.answer, fact.label, fact.unit)
        if len(expected) == 1 and fact.unit == "YEARS":
            visible |= _single_actor_age(case, prediction.answer)
        if ((declared is not None and declared != fact.fraction)
                or (visible and visible != {fact.fraction})):
            return "fail"
        if not visible:
            unknown = True
    if unknown:
        return "unverifiable"
    return "pass"


def _observed_age_verdicts(case: Case, answer: str) -> set[str]:
    observed: set[str] = set()
    body = _AGE_CONCLUSION.search(answer)
    conclusion_at = body.start() if body else len(answer)
    names = {label_key(fact.label) for fact in case.oracle.numeric if fact.unit == "YEARS"}
    names |= _GENERIC_AGE_LABELS

    # Sentence boundaries preserve a conditional cue like "Nếu ...," while
    # a claim in an example after the conclusion is handled separately.
    for sentence in re.finditer(r"[^.!?;\n]+[.!?;]?", answer):
        text = sentence.group().strip()
        if not text or text.endswith("?"):
            continue
        for assertion in _AGE_VERDICT.finditer(text):
            prefix = text[:assertion.start()]
            suffix = text[assertion.end():]
            context = _AGE_OTHER_ELEMENTS.split(suffix, maxsplit=1)[0]
            if _AGE_HYPOTHETICAL.search(prefix) or _AGE_HYPOTHETICAL.search(context):
                continue
            if assertion["legacy"] and not (assertion["negative"] or assertion["modal"]):
                continue
            if assertion["age"] and sentence.start() < conclusion_at and not any(
                re.search(rf"(?<!\w){re.escape(name)}(?!\w)", prefix) for name in names
            ):
                continue
            observed.add("not_liable" if assertion["negative"] else "liable")
    return observed


def _check_age_verdict(case: Case, answer: str, failures: list, unresolved: list) -> None:
    if case.oracle.age_verdict is not None:
        plain = unicodedata.normalize("NFC", FORMAT_MARKUP.sub("", answer)).casefold().strip()
        observed = _observed_age_verdicts(case, plain)
        if observed and observed != {case.oracle.age_verdict}:
            failures.append("incorrect_age_verdict")
        elif not observed:
            unresolved.append("age_verdict_unverifiable")
    if case.oracle.offense_class is not None:
        classes = {OFFENSE_TERMS[match] for match in OFFENSE.findall(answer)}
        if classes and classes != {case.oracle.offense_class}:
            failures.append("incorrect_offense_class")
        elif not classes:
            unresolved.append("offense_class_unverifiable")


def deterministic_check(
    case: Case, prediction: Prediction, catalog: SourceCatalog, default_as_of: date | None = None,
    *, authored: bool = False,
) -> Deterministic:
    failures = []
    unresolved = []
    answer = prediction.answer.strip()
    plain = FORMAT_MARKUP.sub("", answer).casefold().strip()
    if not answer:
        failures.append("empty_answer")
    if prediction.mode is not None and prediction.mode != case.mode:
        failures.append("wrong_mode")
    if prediction.action is not None and prediction.action != case.oracle.action:
        failures.append("wrong_action")
    if case.as_of is not None and prediction.as_of is not None and prediction.as_of != case.as_of:
        failures.append("wrong_application_date")
    as_of = case.as_of or prediction.as_of or default_as_of
    required = {canonical(source) for source in case.required_sources}
    if any(catalog.check(Citation(source_id=source), as_of).status != "verified" for source in required):
        unresolved.append("required_source_unverified")
    results = {}
    for citation in claimed_citations(answer, prediction.citations, case.required_sources, catalog):
        matched = catalog.check(citation, as_of)
        previous = results.get(matched.source_id)
        # A bad citation cannot be erased by a repeated reference without a quote.
        if previous is None or (previous.status == "verified" and matched.status != "verified"):
            results[matched.source_id] = matched

    citation_rows = tuple(results[key] for key in sorted(results))
    if any(row.status == "unknown" for row in citation_rows):
        failures.append("unverified_or_invented_citation")
    if any(row.status in WRONG_EDITION for row in citation_rows):
        failures.append("wrong_edition_or_quote")
    if any(row.status in UNCERTAIN_CITATION for row in citation_rows):
        unresolved.append("citation_applicability_unverifiable")
    matched_valid = {item.source_id for item in citation_rows if item.status == "verified"}
    if required - matched_valid:
        failures.append("missing_required_citation")

    arithmetic = _check_arithmetic(case, prediction)
    if arithmetic == "fail":
        failures.append("numeric_mismatch")
    elif arithmetic == "unverifiable":
        unresolved.append("numeric_unverifiable")

    if case.oracle.action == "answer":
        if case.mode == "TRUE_FALSE":
            conclusion = FIRST_VERDICT.match(plain)
            gold = FIRST_VERDICT.match(FORMAT_MARKUP.sub("", case.gold))
            heuristic = {"đúng": "true", "sai": "false"}
            expected = case.oracle.tf_verdict or (heuristic[gold[1].casefold()] if gold else None)
            observed = heuristic[conclusion[1].casefold()] if conclusion else None
            if not observed:
                failures.append("missing_first_line_verdict")
            elif expected is not None and observed != expected:
                failures.append("incorrect_tf_verdict")
        elif case.mode == "CRIMINAL_AGE":
            _check_age_verdict(case, plain, failures, unresolved)
        if not authored and any(not re.search(pattern, plain) for pattern in BAREM.get(case.mode, ())):
            failures.append("barem_markers_missing")

    return Deterministic(tuple(failures), tuple(unresolved), arithmetic, citation_rows,
                         len(required), len(required & matched_valid))
