"""Solve bounded age questions from explicit birth and act dates in a multipart exam."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
import re
import unicodedata

from ..contracts.solver_models import CrimeSeverity
from ..data.text_norm import normalize_for_search
from ..rag.fts_search import RetrievedDoc
from ..rag.query_parser import ArchetypeMode, parse_legal_query
from ..symbolic.criminal_age_v2 import meets_minor_art12_conditions
from .age_penalty_classification import dated_offence_bracket
from .exam_plan import Exam, Part
from .source_provenance import applicability


_DATE = r"(?:\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})(?![\d/-])"
_UPPERCASE = "A-ZÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬĐÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ"
_NAME_WORD = rf"[{_UPPERCASE}][^\W\d_]*"
_NAME = rf"{_NAME_WORD}(?:[ \t]+{_NAME_WORD}){{0,3}}"
_BIRTH = re.compile(
    rf"(?<!\w)(?P<name>{_NAME})\s+(?i:(?:có\s+ngày\s+sinh\s+là|sinh(?:\s+vào)?))\s+"
    rf"(?:(?i:ngày)\s+(?P<exact>{_DATE})|(?P<bare>{_DATE})|"
    r"(?:(?i:trong)\s+)?(?i:tháng)\s+(?P<month>\d{1,2})\s*(?:/|(?i:năm)\s+)(?P<year>\d{4})|"
    r"(?i:năm)\s+(?P<year_only>\d{4}))\b"
)
_BIRTH_VERB = re.compile(r"\b(?:sinh|ngày sinh)\b", re.I)
_ACT = r"(?:thực hiện\s+(?:cùng\s+)?hành vi|xảy ra|phạm tội|gây án|thực hiện\s+tội\s+phạm)"
_ACT_DATE = re.compile(
    rf"(?:\b{_ACT}\s+(?:vào\s+)?ngày\s+(?P<after>{_DATE})|"
    rf"\bngày\s+(?P<before>{_DATE})\s*,?\s*(?:(?:(?-i:{_NAME})|hai người|cả hai)\s+)?{_ACT})\b",
    re.I,
)
_ACTOR_COUNT = re.compile(r"\b(hai|ba|bon|nam|[2-9]) nguoi\b|\bca (hai|ba|bon|nam|[2-9])\b")
_COUNTS = {"hai": 2, "ba": 3, "bon": 4, "nam": 5}
_HONORIFIC = re.compile(r"^(?:ông|bà|anh|chị|em|cháu)\s+", re.I)
_DATE_CHANGE = re.compile(
    rf"^\s*(?:nếu|giả sử|giả thiết)\s+(?:chuyển|đổi|thay)\s+(?:ngày|thời điểm)"
    rf"\s+(?:thực hiện\s+)?hành vi\s+(?:sang|thành)\s+(?:ngày\s+)?(?P<day>{_DATE})\b",
    re.I,
)
_OPINION = re.compile(r"\b(?:cho rằng|có ý kiến|nhận định rằng|theo ý kiến|lập luận rằng)\b", re.I)
_NUMBERED_CLAUSES = re.compile(
    r"\bkhoản\s+(\d{1,2}(?:\s*(?:,|và|hoặc|hay)\s*(?:khoản\s+)?\d{1,2})*)"
    r"\s+điều\s+(\d{1,3})\s*(?:BLHS|Bộ luật hình sự)\b", re.I,
)
_SUPPLEMENT_DISCUSSION = re.compile(
    r"^khoan \d+ dieu \d+(?: blhs(?: \d{4})?| bo luat hinh su(?: \d{4})?)? "
    r"(?:neu|quy dinh|noi ve|giai thich) (?:ve )?hinh phat bo sung\b"
)
_INTENDED_ARTICLE = re.compile(r"\bmot trong cac dieu ((?:\d+\s*(?:,\s*|va\s+)?)+) cua bo luat nay\b")
_AGE_TASK = re.compile(r"\b(?:tuoi tron|tinh tuoi|bao nhieu tuoi)\b")
_CLASS_TASK = re.compile(r"\b(?:dieu 9|tran khung|phan loai toi|muc cao nhat cua khung hinh phat)\b")
_LIABILITY_TASK = re.compile(r"\b(?:dieu 12|trach nhiem hinh su|tnhs|moc tuoi|dieu kien tuoi)\b")
_MISSING_TASK = re.compile(r"\b(?:du kien phap ly can|du kien phap ly con thieu|"
                           r"thieu du kien phap ly|co the tiep tuc neu|cach tiep tuc neu|muc hinh phat de xuat)\b")
_FOLLOWUP_TASK = re.compile(r"\b(?:neu bo sung|can doi chieu them)\b")
_AGE_9_THRESHOLDS = ("phat tu den 03 nam", "tren 03 nam tu den 07 nam tu",
                    "tren 07 nam tu den 15 nam tu", "tren 15 nam tu den 20 nam tu")
_SEVERITY = {
    CrimeSeverity.LESS_SERIOUS: "ít nghiêm trọng",
    CrimeSeverity.SERIOUS: "nghiêm trọng",
    CrimeSeverity.VERY_SERIOUS: "rất nghiêm trọng",
    CrimeSeverity.EXTREMELY_SERIOUS: "đặc biệt nghiêm trọng",
}
_RULE_ARTICLES = {9, 12, 14, 32, 101}
_MAX_PEOPLE = 12


@dataclass(frozen=True)
class Birth:
    name: str
    earliest: date | None
    latest: date | None


@dataclass(frozen=True)
class Event:
    day: date | None
    clauses: frozenset[tuple[int, int | str | None]]


def _date(raw: str) -> date | None:
    try:
        if "-" in raw:
            return date.fromisoformat(raw)
        day, month, year = map(int, raw.split("/"))
        return date(year, month, day)
    except ValueError:
        return None


def _birth_records(context: str) -> dict[str, Birth]:
    records: dict[str, Birth] = {}
    for match in _BIRTH.finditer(context):
        name = _HONORIFIC.sub("", match["name"]).strip()
        start = end = None
        if exact := match["exact"] or match["bare"]:
            start = end = _date(exact)
        else:
            year = int(match["year"] or match["year_only"])
            if 1 <= year <= 9999:
                if match["month"] and 1 <= (month := int(match["month"])) <= 12:
                    start = date(year, month, 1)
                    end = date(year, month, monthrange(year, month)[1])
                elif match["year_only"]:
                    start, end = date(year, 1, 1), date(year, 12, 31)
        record = Birth(name, start, end)
        key = normalize_for_search(name)
        if key in records and record != records[key]:
            record = Birth(name, None, None)
        records[key] = record
    return records


def _sentences(context: str):
    # Semicolons may connect an act to its applicable clause.
    for sentence in re.split(r"(?<=[.!?])\s+|\n\s*\n", context):
        sentence = _OPINION.split(sentence, maxsplit=1)[0].strip()
        if sentence:
            segments = re.split(r";\s*|,\s+còn\s+", sentence, flags=re.I)
            if len(segments) > 1 and all(_event_dates(segment) for segment in segments):
                yield from segments
            else:
                yield sentence


def _event_dates(sentence: str):
    masked = sentence
    for birth in reversed(list(_BIRTH.finditer(sentence))):
        if birth["exact"] or birth["bare"]:
            begin, end = birth.span("exact" if birth["exact"] else "bare")
            masked = masked[:begin] + " " * (end - begin) + masked[end:]
    return list(_ACT_DATE.finditer(masked))


def _offense_references(text: str) -> frozenset[tuple[int, int | str | None]]:
    parsed = parse_legal_query(text, ArchetypeMode.CRIMINAL_AGE)
    if parsed.historical_laws or parsed.out_of_corpus_law_mentioned:
        return frozenset()
    refs = {(ref.article_number, ref.clause_number) for ref in parsed.citations
            if ref.article_number not in _RULE_ARTICLES and ref.law_code == "BLHS2015"}
    for match in _NUMBERED_CLAUSES.finditer(text):
        article = int(match[2])
        if article not in _RULE_ARTICLES and (article, None) not in refs:
            refs.update((article, int(value)) for value in re.findall(r"\d+", match[1]))
    return frozenset(refs)


def _positions(text: str, key: str):
    return re.finditer(rf"(?<!\w){re.escape(key)}(?!\w)", text)


def _events(context: str, births: dict[str, Birth]) -> dict[str, tuple[Event, ...]]:
    known: dict[str, list[Event]] = {key: [] for key in births}
    unplaced: dict[str, set[tuple[int, int | str | None]]] = {key: set() for key in births}
    shared: set[tuple[int, int | str | None]] = set()
    for sentence in _sentences(context):
        normalized = normalize_for_search(sentence)
        if _SUPPLEMENT_DISCUSSION.search(normalized):
            continue
        clauses = _offense_references(sentence)
        owners = {name for name in births if next(_positions(normalized, name), None)}
        matches = _event_dates(sentence)
        if not matches:
            if owners and re.search(_ACT, sentence, re.I):
                for name in owners:
                    unplaced[name].update(clauses)
            elif not _BIRTH_VERB.search(sentence):
                shared.update(clauses)
            continue
        before_first = normalize_for_search(sentence[:matches[0].start()])
        quantifier = _ACTOR_COUNT.search(before_first)
        if len(matches) > 1:
            # Binding two bare dates by their order can attach the wrong act to a person.
            for name in owners or births:
                known[name].append(Event(None, clauses))
            continue
        if quantifier and not owners:
            count = quantifier[1] or quantifier[2]
            if _COUNTS.get(count, int(count) if count.isnumeric() else None) == len(births):
                owners = set(births)
        if len(births) == 1 and not owners and not quantifier:
            owners = set(births)
        if not owners:
            for name in births:
                known[name].append(Event(None, clauses))
            continue
        match = matches[0]
        day = _date(match["after"] or match["before"])
        for name in owners:
            known[name].append(Event(day, clauses))

    return {
        key: tuple(dict.fromkeys(Event(event.day, event.clauses or frozenset(unplaced[key] or shared))
                                 for event in events))
        or (Event(None, frozenset(unplaced[key] or shared)),)
        for key, events in known.items()
    }


def _ages(birth: Birth, day: date | None) -> list[int] | None:
    if day is None or birth.earliest is None or birth.latest is None or day < birth.latest:
        return None

    def full_years(dob: date):
        years = day.year - dob.year - ((day.month, day.day) < (dob.month, dob.day))
        if dob.month == 2 and dob.day == 29 and day.month == 2 and day.day == 28:
            if monthrange(day.year, 2)[1] == 28:
                return years, years + 1
        return years, years

    return [full_years(birth.latest)[0], full_years(birth.earliest)[1]]


def _art_id(number: int) -> str:
    return f"BLHS2015_D{number}"


@dataclass(frozen=True)
class Rules:
    art9: RetrievedDoc | None = None
    art12: RetrievedDoc | None = None
    catalogue: frozenset[int] = frozenset()


def _local_rules(legal, day: date | None) -> Rules:
    if not legal or day is None:
        return Rules()
    d9, d12 = (legal.get_article(_art_id(number), day) for number in (9, 12))
    art9 = None
    if d9 and applicability(d9, day) == "active_in_snapshot":
        normalized = normalize_for_search(d9.content)
        if ("muc cao nhat cua khung hinh phat" in normalized
                and all(phrase in normalized for phrase in _AGE_9_THRESHOLDS)):
            art9 = d9
    if not d12 or applicability(d12, day) != "active_in_snapshot":
        return Rules(art9=art9)
    first = legal.lookup(_art_id(12), day, clause="1")
    second = legal.lookup(_art_id(12), day, clause="2")
    if not (first and second):
        return Rules(art9=art9)
    clause1, clause2 = (normalize_for_search(record["unit_content"]) for record in (first, second))
    catalogue = _INTENDED_ARTICLE.search(clause2)
    if ("tu du 16 tuoi tro len" not in clause1 or "tru nhung toi pham" not in clause1
            or "tu du 14 tuoi den duoi 16 tuoi" not in clause2
            or "rat nghiem trong toi pham dac biet nghiem trong" not in clause2 or not catalogue):
        return Rules(art9=art9)
    return Rules(art9, d12, frozenset(map(int, re.findall(r"\d+", catalogue[1]))))


def _offense_article(event: Event) -> int | None:
    articles = {article for article, _ in event.clauses}
    return next(iter(articles)) if len(articles) == 1 else None


def _minor_group(ages: list[int] | None) -> bool:
    return ages is not None and 14 <= ages[0] <= ages[1] < 16


def _edition(doc: RetrievedDoc) -> str:
    start = date.fromisoformat(doc.effective_date)
    instrument = f" theo văn bản số {doc.source_doc}" if doc.source_doc else ""
    return f" (phiên bản{instrument}, hiệu lực từ {start:%d/%m/%Y})"


def _principal_clause(event: Event, legal, article: int | None):
    if article is None or not legal or event.day is None:
        return None, None, None
    doc = legal.get_article(_art_id(article), event.day)
    if not doc or applicability(doc, event.day) != "active_in_snapshot":
        return None, None, None
    resolved = []
    unknown = False
    for number, clause in sorted(event.clauses, key=lambda ref: (ref[0], str(ref[1]))):
        if clause is None and len(event.clauses) > 1:
            continue
        unit = legal.lookup(_art_id(number), event.day, clause=str(clause)) if type(clause) is int else None
        if not unit:
            unknown = True
            continue
        lead = normalize_for_search(unit["unit_content"].splitlines()[0])
        if re.search(r"\b(?:con co the bi|chuan bi)\b", lead):
            continue
        bracket = dated_offence_bracket([doc], event.day, article, clause)
        if bracket:
            resolved.append((clause, bracket))
        else:
            unknown = True
    if unknown or len(resolved) != 1:
        return None, None, None
    clause, bracket = resolved[0]
    return clause, bracket, doc


def _provisional_answer(name: str, ages: list[int] | None, day: date | None) -> str:
    if day is None:
        return f"**{name}.** Cần ngày thực hiện hành vi để tính tuổi."
    prefix = f"**{name} · {day:%d/%m/%Y}.**"
    if ages is None:
        return f"{prefix} Cần ngày sinh hợp lệ và nhất quán với ngày thực hiện hành vi."
    if ages[0] == ages[1]:
        return f"{prefix} Đủ {ages[0]} tuổi."
    return f"{prefix} Có thể đủ {ages[0]} hoặc {ages[1]} tuổi. Cần ngày sinh chính xác để xác định tuổi tròn."


def _catalogue_condition(article: int, in_catalogue: bool, art12: RetrievedDoc) -> str:
    rule = f"khoản 2 Điều 12 BLHS{_edition(art12)}"
    if in_catalogue:
        return (f"Điều {article} thuộc danh mục {rule}. "
                "Cần xác định đúng khoản và mức cao nhất của khung để kiểm tra điều kiện về loại tội. "
                "Tội phạm phải thuộc loại rất nghiêm trọng hoặc đặc biệt nghiêm trọng.")
    return f"Điều {article} không thuộc danh mục {rule}."


def _evaluate(person: Birth, event: Event, legal, *, classification: bool, liability: bool):
    day = event.day
    ages = _ages(person, day)
    rules = _local_rules(legal, day) if classification or liability else Rules()
    article = _offense_article(event) if day is not None and (classification or liability) else None
    minor = _minor_group(ages)
    catalogue = article in rules.catalogue if liability and rules.art12 and minor and article is not None else None
    clause, bracket, offense_doc = (
        _principal_clause(event, legal, article) if rules.art9 and (classification or catalogue) else (None, None, None)
    )
    age = ages[0] if ages and ages[0] == ages[1] else None
    meets = None
    citations = set()
    lines = [_provisional_answer(person.name, ages, day)]
    if bracket and offense_doc and rules.art9:
        lines.append(f"Khoản {clause} Điều {article} BLHS{_edition(offense_doc)} có mức cao nhất của "
                     f"khung hình phạt chính là **{bracket.maximum_label}**. Theo Điều 9 BLHS{_edition(rules.art9)}, "
                     f"đây là tội phạm **{_SEVERITY[bracket.severity]}**.")
        citations.update((_art_id(9), _art_id(article)))
    elif classification:
        issue = ("cần xác định chính xác khoản quy định khung hình phạt chính đang xét" if rules.art9 else
                 "chưa có căn cứ Điều 9 áp dụng vào ngày thực hiện hành vi trong kho luật")
        lines.append(f"Chưa thể phân loại vì {issue}.")
    if liability and rules.art12:
        art12 = f"Điều 12 BLHS{_edition(rules.art12)}"
        if age is not None and age < 14:
            meets = False
            lines.append(f"Chưa đủ 14 tuổi nên chưa đạt ngưỡng tối thiểu theo {art12}.")
        elif age is not None and age >= 16:
            meets = True
            lines.append(f"Đạt ngưỡng tuổi chung theo khoản 1 {art12}, trừ trường hợp Bộ luật có quy định khác.")
            if age < 18:
                lines.append("Cần xét quy định áp dụng cho người dưới 18 tuổi nếu đề hỏi cách xử lý.")
        elif catalogue is False:
            meets = False
            lines.append(_catalogue_condition(article, catalogue, rules.art12))
        elif catalogue is True and bracket:
            meets = meets_minor_art12_conditions(bracket.severity, catalogue)
            result = "đạt" if meets else "chưa đạt"
            lines.append(f"Điều {article} thuộc danh mục khoản 2 {art12}. {person.name} {result} điều kiện "
                         f"tuổi đối với tội phạm {_SEVERITY[bracket.severity]} trong tình huống này.")
        elif catalogue is True:
            lines.append(_catalogue_condition(article, catalogue, rules.art12))
        else:
            lines.append("Cần đối chiếu đồng thời ngưỡng tuổi, danh mục khoản 2 Điều 12 BLHS và loại tội "
                         "theo mức cao nhất của khung đã áp dụng.")
        citations.add(_art_id(12))
    elif liability:
        lines.append("Kho luật chưa có căn cứ Điều 12 BLHS áp dụng vào ngày thực hiện hành vi để đối chiếu ngưỡng tuổi.")

    detail = {
        "name": person.name,
        "date": day.isoformat() if day else None,
        "birth_from": person.earliest.isoformat() if person.earliest else None,
        "birth_through": person.latest.isoformat() if person.latest else None,
        "age_years": age,
        "age_range": ages,
        "offense_article": article,
        "offense_clause": clause,
        "maximum": bracket.maximum_label if bracket else None,
        "severity": bracket.severity.value if bracket else None,
        "in_article_12_catalogue": catalogue,
        "meets_age_condition": meets,
    }
    complete = age is not None and (not classification or bracket is not None) and (not liability or meets is not None)
    return "\n".join(lines), detail, citations, complete


def _contract(solved, people, text, *, complete):
    days = {day for _, day, _ in solved}
    dated = {}
    for _, day, ids in solved:
        if day and ids:
            dated.setdefault(day.isoformat(), set()).update(ids)
    return {
        "answer": "\n\n".join(text),
        "status": "answer" if complete else "clarification",
        "as_of": next(iter(days)) if len(days) == 1 else None,
        "source_ids": sorted({source for group in dated.values() for source in group}),
        "facts": {"people": people, "dated_sources": {day: sorted(ids) for day, ids in dated.items()}},
    }


def _procedural(events, births, legal, *, followup: bool):
    text = ["Cần biết khoản quy định khung hình phạt chính áp dụng cho hành vi và mức cao nhất của khung đó. "
            "Mức hình phạt đề xuất trong buổi thảo luận không thay thế mức tối đa do luật quy định."]
    rows = []
    solved = []
    complete = True
    for key, group in events.items():
        for event in group:
            day = event.day
            _, detail, _, _ = _evaluate(births[key], event, legal, classification=False, liability=False)
            detail["offense_article"] = _offense_article(event) if day is not None else None
            rows.append(detail)
            citations = set()
            if followup:
                rules = _local_rules(legal, day)
                complete &= bool(rules.art9 and rules.art12)
                if rules.art9:
                    citations.add(_art_id(9))
                if rules.art12:
                    citations.add(_art_id(12))
                    article = detail["offense_article"]
                    if article is not None and _minor_group(detail["age_range"]):
                        catalogue = article in rules.catalogue
                        detail["in_article_12_catalogue"] = catalogue
                        text.append(f"**{births[key].name} · {day:%d/%m/%Y}.** "
                                    "Thuộc nhóm từ đủ 14 đến dưới 16 tuổi. "
                                    + _catalogue_condition(article, catalogue, rules.art12))
            solved.append((key, day, citations))
    if followup and complete:
        text.append("Khi bổ sung khoản, tra phiên bản luật áp dụng theo ngày thực hiện hành vi và phân loại theo Điều 9 BLHS. "
                    "Người từ đủ 14 đến dưới 16 tuổi chỉ đạt điều kiện tuổi đối với tội rất nghiêm trọng hoặc đặc biệt "
                    "nghiêm trọng thuộc danh mục khoản 2 Điều 12 BLHS. Người từ đủ 16 tuổi áp dụng ngưỡng chung theo "
                    "khoản 1 Điều 12 BLHS và xét ngoại lệ trong Bộ luật.")
    elif followup:
        text.append("Cần phiên bản luật đã xác minh ở ngày xảy ra hành vi để đối chiếu các điều kiện tiếp theo.")
    if not followup:
        text.append("Bạn có thể bổ sung khoản cụ thể của điều luật và mức cao nhất của khung hình phạt chính không?")
    return _contract(solved, rows, text, complete=followup and complete)


def _part(part: Part, births, events, legal):
    norm = normalize_for_search(part.question)
    change = _DATE_CHANGE.match(part.question)
    classification = bool(_CLASS_TASK.search(norm))
    liability = bool(_LIABILITY_TASK.search(norm)) or change is not None
    if not (classification or liability or _AGE_TASK.search(norm) or _MISSING_TASK.search(norm)):
        return None
    has_clause = any(clause is not None for group in events.values() for event in group for _, clause in event.clauses)
    if _MISSING_TASK.search(norm):
        if has_clause:
            return None
        return _procedural(events, births, legal, followup=bool(_FOLLOWUP_TASK.search(norm)))
    if _FOLLOWUP_TASK.search(norm) and not has_clause:
        return _procedural(events, births, legal, followup=True)
    if change:
        tail = normalize_for_search(part.question[change.end():])
        updates_more = tail.startswith("va ") and not re.match(
            r"va (?:moi|cac) (?:du kien|tinh tiet) khac (?:van )?giu nguyen\b", tail,
        )
        if (updates_more or len(re.findall(_DATE, part.question)) != 1 or _offense_references(part.question)
                or any(len(group) != 1 for group in events.values())):
            return None
        classification = classification or has_clause
    if change is None and (
        _ACT_DATE.search(part.question) or re.match(r"^(?:neu|gia su|gia thiet)\b", norm)
    ):
        return None
    if not change and _offense_references(part.question):
        return None
    named = {name for name in births if next(_positions(norm, name), None)}
    text, people, solved = [], [], []
    baseline_people = []
    known = True
    changed_day = _date(change["day"]) if change else None
    for key, group in events.items():
        if named and key not in named:
            continue
        for base in group:
            event = Event(changed_day, base.clauses) if change else base
            line, detail, ids, complete = _evaluate(
                births[key], event, legal, classification=classification, liability=liability,
            )
            people.append(detail)
            text.append(line)
            solved.append((key, event.day, ids))
            known &= complete
            if change:
                _, before, before_ids, comparable = _evaluate(
                    births[key], base, legal, classification=classification, liability=True,
                )
                baseline_people.append(before)
                solved.append((key, base.day, before_ids))
                if comparable and complete:
                    whether = ("thay đổi" if before["meets_age_condition"] != detail["meets_age_condition"]
                               else "giữ nguyên")
                    text.append(f"{births[key].name} {whether} kết quả đối chiếu điều kiện tuổi so với ngày ban đầu.")
                else:
                    text.append(f"Chưa đủ căn cứ đối chiếu với thời điểm ban đầu của {births[key].name}.")
                    known = False
    if liability:
        text.append("Kết quả đối chiếu điều kiện tuổi. Mức hình phạt cụ thể cần căn cứ riêng.")
    result = _contract(solved, people, text, complete=known)
    if change:
        result["as_of"] = changed_day
        result["facts"]["baseline_people"] = baseline_people
    return result


def solve_age_parts(exam: Exam, legal) -> dict[str, dict] | None:
    """Return independently solved age parts. Omitted labels use the existing chat path.

    Numeric facts are JSON-safe. as_of is the act date when unambiguous, and
    facts.dated_sources indexes verified sources per actual date for comparison.
    """
    values = {}
    contexts = {}
    for part in exam.parts:
        if part.mode != "CRIMINAL_AGE":
            continue
        context = unicodedata.normalize("NFC", part.context)
        if context not in contexts:
            births = _birth_records(context)
            events = _events(context, births) if 0 < len(births) <= _MAX_PEOPLE else {}
            contexts[context] = births, events
        births, events = contexts[context]
        if events and (result := _part(part, births, events, legal)):
            values[part.label] = result
    return values or None
