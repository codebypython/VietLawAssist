"""Shared imports for symbolic_bridge package."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import calendar
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from VietLawAssist_Cloud_V2.backend.age_penalty_classification import (
    dated_offence_bracket, render_penalty_classification,
    supporting_penalty_sources, verified_penalty_brackets,
)
from VietLawAssist_Cloud_V2.backend.citation_points import cited_instrument_numbers, cited_points
from VietLawAssist_Cloud_V2.backend.inheritance_death_order import (
    DeathOrder,
    DeathOrderUnclear,
    age_at_opening,
    declares_death,
    first_estate_only,
    joint_death_pairs,
    read_death_orders,
)
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.qppl_rules import repeats_penalty_as_qppl_disposition
from VietLawAssist_Cloud_V2.backend.tf_civil_basics import basic_source, indexed_passages_match
from VietLawAssist_Cloud_V2.backend.tf_verifier import (
    civil_test_source_requirements, tf_verdict_issue, verified_civil_test,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    InheritanceSolverResult,
    PatchOperation,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.qhpl_roles import role_conflict, sale_roles
from VietLawAssist_Cloud_V2.rag.administrative import (
    ORDER_LAW, extract_points, order_at_event, point_in_scope, relevant_excerpt,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.legal_topics import injury_articles, is_oral_will_question
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query
from VietLawAssist_Cloud_V2.rag.unified_topics import asks_penalty_classification
from VietLawAssist_Cloud_V2.symbolic.age_tf import Verdict, assess_age_tf
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    StatutoryPenaltyBracket,
    completed_penalty_brackets,
    match_art_12_clause_2,
    resolve_age_art_417_bltths,
    resolve_crime_severity,
    resolve_penalty_from_corpus,
    solve_criminal_age,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import (
    apply_patches, estate_money_text, settlement_explanation, solve_inheritance,
)

from .preprocess import _expand_legal_text
from .types import IncompleteLegalFacts, _SEVERITY_VI, _AgePenaltyOptions

def _parse_vn_date(text: str) -> Optional[date]:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d)
    except ValueError:
        return None


_AGE_CLAUSE_LIST = (
    r"khoản\s+\d{1,2}"
    r"(?:(?:\s*,\s*(?:(?:và|hoặc|hay)\s+)?|\s+(?:và|hoặc|hay|với)\s+)(?:khoản\s+)?\d{1,2})*"
)
_AGE_ARTICLE_REFERENCE = re.compile(
    rf"(?:(?P<clauses>{_AGE_CLAUSE_LIST})\s+)?điều\s+(?P<article>\d{{1,3}})"
    r"\s*(?:bộ luật hình sự|blhs)\b"
)
_AGE_MAX_LABEL = (
    r"(?:mức (?:cao nhất(?:\s+của)?(?:\s+khung(?: hình phạt)?)?|tối đa)"
    r"|khung(?:\s+hình phạt)?\s+cao nhất|tối đa)"
)
_AGE_PENALTY_CEILING = re.compile(
    rf"\b(?:{_AGE_MAX_LABEL}(?:\s+là)?\s+(?P<explicit>\d{{1,2}})\s+năm(?:\s+tù)?"
    r"|(?:phạt\s+tù|khung(?:\s+hình phạt)?(?:\s+phạt)?(?:\s+tù)?)\s+"
    r"(?:(?:từ\s+)?\d{1,2}(?:\s+(?:năm|tháng)(?:\s+tù)?)?\s+)?"
    r"(?:đến|tới)\s+(?P<range>\d{1,2})\s+năm(?:\s+tù)?"
    r"|(?:đến|tới)\s+(?P<prison>\d{1,2})\s+năm\s+tù)\b"
)
_AGE_PENALTY_CEILING_LIST = re.compile(
    rf"\b{_AGE_MAX_LABEL}(?:\s+lần lượt)?(?:\s+là)?\s+"
    r"(?P<amounts>\d{1,2}(?:\s+năm(?:\s+tù)?)?"
    r"(?:(?:\s*[,;]\s*|\s+(?:và|hoặc|hay)\s+)\d{1,2}(?:\s+năm(?:\s+tù)?)?)+)"
    r"\s*năm(?:\s+tù)?\b"
)


def _is_barehanded_art134_clause1(low: str) -> bool:
    """Detect simple intentional injury (11-30%, bare-handed, no aggravating factors) -> Clause 1 Art 134."""
    pcts = [int(m.group(1)) for m in re.finditer(r"\b(\d{1,2})\s*%", low)]
    if not pcts or any(p < 11 or p > 30 for p in pcts):
        return False
    has_no_weapon = bool(
        re.search(
            r"\b(?:không\s+(?:có|dùng|sử\s+dụng)\s+hung\s+khí(?:\s+nguy\s+hiểm)?|"
            r"(?:bằng\s+)?tay\s+chân\s+không|dùng\s+tay\s+không|không\s+có\s+tình\s+tiết\s+định\s+khung)\b",
            low,
        )
    )
    if not has_no_weapon:
        return False
    aggravating = re.search(
        r"\b(?:a[\-\s]?xít|axit|hóa\s+chất|có\s+tính\s+chất\s+côn\s+đồ|côn\s+đồ|có\s+tổ\s+chức|"
        r"thuê\s+gây\s+thương\s+tích|làm\s+chết\s+người|từ\s+31%|từ\s+61%)\b",
        low,
    )
    return aggravating is None


def _build_civil_liability_anchor(low: str, age_years: float) -> Optional[Dict[str, Any]]:
    """Build BLDS 2015 Art 586 civil compensation guidance when the query asks about civil liability."""
    if not re.search(r"\b(?:trách\s+nhiệm\s+dân\s+sự|bồi\s+thường(?:\s+thiệt\s+hại)?|dân\s+sự)\b", low):
        return None
    if age_years < 15:
        clause = 2
        rule_vi = (
            "Người chưa đủ 15 tuổi gây thiệt hại thì cha, mẹ phải bồi thường toàn bộ thiệt hại; "
            "nếu tài sản của cha, mẹ không đủ mà con chưa thành niên có tài sản riêng thì lấy tài sản đó "
            "để bồi thường phần còn thiếu (Khoản 2 Điều 586 BLDS 2015)."
        )
    elif age_years < 18:
        clause = 2
        rule_vi = (
            "Người từ đủ 15 tuổi đến dưới 18 tuổi gây thiệt hại thì phải bồi thường bằng tài sản của mình; "
            "nếu không đủ tài sản để bồi thường thì cha, mẹ phải bồi thường phần còn thiếu bằng tài sản của mình "
            "(Khoản 2 Điều 586 BLDS 2015)."
        )
    else:
        clause = 1
        rule_vi = (
            "Người từ đủ 18 tuổi trở lên có năng lực hành vi dân sự đầy đủ phải tự bồi thường thiệt hại "
            "do mình gây ra (Khoản 1 Điều 586 BLDS 2015)."
        )
    return {
        "article": "BLDS2015_D586",
        "clause": clause,
        "citation": f"Khoản {clause} Điều 586 Bộ luật Dân sự 2015",
        "age_years": age_years,
        "rule_vi": rule_vi,
    }


def _extract_age_penalty_options(text: str, *, rules: Tuple[int, ...] = ()) -> _AgePenaltyOptions:
    references = [
        match for match in _AGE_ARTICLE_REFERENCE.finditer(text)
        if int(match["article"]) not in (9, 12, 14, 101, *rules)
    ]
    articles = tuple(dict.fromkeys(int(match["article"]) for match in references))
    clauses = tuple(dict.fromkeys(
        int(value) for match in references for value in re.findall(r"\d+", match["clauses"] or "")
    ))
    # Mask a list already parsed so a fully repeated unit is counted only once.
    ceilings: List[Tuple[int, int]] = []

    def capture_list(match: re.Match[str]) -> str:
        ceilings.extend((match.start(), int(value)) for value in re.findall(r"\d+", match["amounts"]))
        return " " * len(match[0])

    remaining = _AGE_PENALTY_CEILING_LIST.sub(capture_list, text)
    for match in _AGE_PENALTY_CEILING.finditer(remaining):
        value = match["explicit"] or match["range"] or match["prison"]
        ceilings.append((match.start(), int(value)))
    ceilings.sort(key=lambda entry: entry[0])
    return _AgePenaltyOptions(articles, clauses, tuple(value for _, value in ceilings))


def extract_criminal_age_from_query(
    query: str,
    *,
    _options: Optional[_AgePenaltyOptions] = None,
) -> Tuple[CriminalAgeInput, bool, Optional[str], Optional[str]]:
    """Extract the stated age facts and statutory references, without guessed defaults."""
    clean_q = _expand_legal_text(query or "")
    low = clean_q.lower()
    dob_match = re.search(r"\bsinh\s+(?:ngày\s+)?(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b", low)
    dob = _parse_vn_date(dob_match[1]) if dob_match else None
    if dob_match and dob is None:
        raise IncompleteLegalFacts("ngày sinh hợp lệ")
    crime_dates = {
        _parse_vn_date(match[0])
        for match in re.finditer(r"\d{1,2}[/-]\d{1,2}[/-]\d{4}", low)
        if dob_match is None or match.start() != dob_match.start(1)
    }
    if None in crime_dates or len(crime_dates) > 1:
        raise IncompleteLegalFacts("ngày thực hiện hành vi")
    crime_date = next(iter(crime_dates), None)

    birth: Dict[str, Any] = {}
    month = re.search(r"\bsinh\s+tháng\s+(\d{1,2})(?:\s+năm\s+|/)(\d{4})\b", low)
    quarter = re.search(r"\bsinh\s+quý\s+([1-4])\s+năm\s+(\d{4})\b", low)
    half = re.search(r"\bsinh\s+nửa\s+(đầu|cuối)\s+năm\s+(\d{4})\b", low)
    year = re.search(r"\bsinh\s+năm\s+(\d{4})\b", low)
    if dob is not None:
        birth = {"birth_year": dob.year, "birth_month": dob.month, "birth_day": dob.day}
    elif month:
        birth = {"birth_year": int(month[2]), "birth_month": int(month[1])}
    elif quarter:
        birth = {"birth_year": int(quarter[2]), "birth_quarter": int(quarter[1])}
    elif half:
        birth = {"birth_year": int(half[2]), "birth_half": 1 if half[1] == "đầu" else 2}
    elif year:
        birth = {"birth_year": int(year[1])}
    forensic = re.search(r"\bgiám định[^.]{0,50}?(\d{1,2})\s*(?:đến|[-–])\s*(\d{1,2})\s*tuổi\b", low)
    if forensic:
        if birth or int(forensic[2]) < int(forensic[1]):
            raise IncompleteLegalFacts("kết quả xác định tuổi thống nhất")
        birth = {"forensic_age_min": int(forensic[1]), "forensic_age_max": int(forensic[2])}

    # Remove citation scope and a forensic range before looking for one age of the subject.
    age_text = re.sub(r"tội hiếp dâm người dưới 16 tuổi", "", low)
    if forensic:
        age_text = age_text.replace(forensic[0], "")
    explicit_ages = []
    for match in re.finditer(r"(?<![\d.,])(\d{1,2}(?:[.,]\d+)?)\s*tuổi(?:\s+(\d{1,2})\s*tháng)?\b", age_text):
        prefix = age_text[:match.start()]
        if re.search(r"\b(?:dưới|từ|chưa|không|ít nhất|tối thiểu)(?:\s+đủ)?\s+$", prefix):
            continue
        if re.match(r"\s+(?:trở lên|trở xuống|đến dưới)\b", age_text[match.end():]):
            continue
        months = int(match[2] or "0")
        if months >= 12:
            raise IncompleteLegalFacts("số tháng tuổi")
        explicit_ages.append(float(match[1].replace(",", ".")) + months / 12)
    if len(explicit_ages) > 1:
        raise IncompleteLegalFacts("tuổi của người thực hiện hành vi, tách riêng tuổi của người khác")
    explicit_age = explicit_ages[0] if explicit_ages else None
    if not birth and explicit_age is None:
        raise IncompleteLegalFacts("tuổi tại thời điểm thực hiện hành vi hoặc ngày sinh và ngày thực hiện hành vi")
    if "birth_year" in birth and crime_date is None:
        raise IncompleteLegalFacts("ngày thực hiện hành vi để tính tuổi từ ngày sinh")

    art_417_applied = False
    if birth:
        if forensic:
            resolved_age = float(birth["forensic_age_min"])
            art_417_applied = True
        else:
            try:
                age_result = resolve_age_art_417_bltths(crime_date, **birth)
            except (ValueError, OverflowError) as exc:
                raise IncompleteLegalFacts("thông tin sinh và ngày thực hiện hành vi hợp lệ") from exc
            resolved_age = age_result.age_years
            art_417_applied = age_result.art_417_applied
        if explicit_age is not None and abs(explicit_age - resolved_age) >= 1 / 12:
            raise IncompleteLegalFacts("tuổi và ngày sinh mâu thuẫn")

    if re.search(r"\b(?:blhs|bộ luật hình sự)\s+(?:1985|1999)\b", low):
        raise IncompleteLegalFacts("phiên bản điều luật áp dụng trong phạm vi Bộ luật Hình sự 2015")
    options = _options if _options is not None else _extract_age_penalty_options(low)
    if len(options.article_numbers) > 1:
        raise IncompleteLegalFacts("một tội danh và các khoản áp dụng")
    if options.is_comparison and _options is None:
        raise IncompleteLegalFacts("một khoản áp dụng cho mỗi lượt kiểm chứng đơn")
    offense_article = next(iter(options.article_numbers), None)
    offense_clause = None if options.is_comparison else next(iter(options.clauses), None)
    competing_name = {
        123: "vô ý làm chết người",
        134: "vô ý gây thương tích",
        178: "vô ý gây thiệt hại nghiêm trọng đến tài sản",
    }.get(offense_article)
    if competing_name and re.search(
        rf"\b(?:phạm tội|thực hiện tội)\s+{competing_name}\s+theo\s+"
        rf"(?:khoản\s+\d+\s+)?điều\s+{offense_article}\b", low
    ):
        raise IncompleteLegalFacts(
            f"tội danh và điều khoản vì tên tội được nêu mâu thuẫn với Điều {offense_article} BLHS"
        )
    stated_offence = re.search(
        r"(?:hành vi|phạm tội|thực hiện tội)\s+([^.,;()]+?)(?=\s+(?:theo|thuộc|vào ngày)\b|[.,;()]|$)",
        clean_q,
        flags=re.IGNORECASE,
    )
    offense_name = stated_offence[1].strip() if stated_offence else clean_q
    _, alias_article = match_art_12_clause_2(offense_name, None, is_intentional=True)
    if (
        stated_offence and alias_article is not None
        and offense_article not in (None, alias_article)
    ):
        raise IncompleteLegalFacts("tội danh và điều luật vì tên tội mâu thuẫn với điều đã nêu")
    if offense_article is None:
        offense_article = alias_article
        if alias_article is not None:
            # Only bind an unqualified clause when the named offence independently
            # identifies the same article. Do not borrow a clause from a second law.
            parsed = parse_legal_query(clean_q, mode=ArchetypeMode.CRIMINAL_AGE)
            if (not parsed.mentioned_laws and not parsed.historical_laws
                    and not parsed.out_of_corpus_law_mentioned and len(parsed.citations) == 1):
                ref = parsed.citations[0]
                if ref.article_number == alias_article and ref.law_code is None:
                    if isinstance(ref.clause_number, str):
                        raise IncompleteLegalFacts("khoản Bộ luật Hình sự áp dụng và mức cao nhất của khung hình phạt")
                    offense_clause = ref.clause_number
    if offense_article == 134 and offense_clause is None and _is_barehanded_art134_clause1(low):
        offense_clause = 1
    if offense_article in ART_12_CLAUSE_2_CATALOG:
        offense_name = ART_12_CLAUSE_2_CATALOG[offense_article].official_name
    if offense_article is None and offense_name == clean_q:
        raise IncompleteLegalFacts("tội danh và điều khoản Bộ luật Hình sự áp dụng")

    # A reported opinion is a claim to assess, not a stipulated classification.
    classification_facts = re.sub(
        r"\b(?:cho rằng|nhận định rằng|có ý kiến|theo ý kiến|lập luận rằng)\b[^.?!;\n]*",
        "", low,
    )
    severity = next(
        (label for phrase, label in (
            ("đặc biệt nghiêm trọng", CrimeSeverity.EXTREMELY_SERIOUS),
            ("rất nghiêm trọng", CrimeSeverity.VERY_SERIOUS),
            ("ít nghiêm trọng", CrimeSeverity.LESS_SERIOUS),
            ("nghiêm trọng", CrimeSeverity.SERIOUS),
        ) if re.search(rf"\b{phrase}\b", classification_facts)),
        None,
    )
    penalty = re.search(r"(?:đến|tối đa|mức cao nhất(?: của)?(?: khung hình phạt)?)\s+(\d{1,2})\s+năm(?:\s+tù)?\b", low)
    max_years = options.ceilings[0] if options.ceilings else (int(penalty[1]) if penalty else None)
    if options.is_comparison:
        max_years = None
        severity = None
    if max_years is not None and severity is not None and resolve_crime_severity(None, max_years) != severity:
        raise IncompleteLegalFacts("mức độ tội phạm và mức cao nhất của khung hình phạt mâu thuẫn")

    inp = CriminalAgeInput(
        age_years=explicit_age if not birth else None,
        offense_date=crime_date,
        offense_name=offense_name,
        offense_article_blhs=offense_article,
        offense_clause_blhs=offense_clause,
        max_penalty_years=max_years,
        severity=severity,
        is_intentional=(
            None if ("lỗi cố ý" in low) == ("lỗi vô ý" in low) or "không" in low
            else "lỗi cố ý" in low
        ),
        **birth,
    )
    return inp, art_417_applied, dob.isoformat() if dob else None, crime_date.isoformat() if crime_date else None


# These checks cover only the 2017-amended historical text. Article 101
# belongs to Chapter XII, repealed by Article 177 of Law 59/2024/QH15.
_HISTORIC_YOUTH_CLAUSES = {
    (14, 2): "3f31729fad7f61b4fc6e96f3c37aec496b4dc892e422964695664a457632b315",
    (14, 3): "27a5cef53a573b1e351b4b68a82c7284254d9ef8628bb0386e522313dac330eb",
    (101, 1): "de2999210c41a8ba3a7372baebdb73ab8df09513492ea72a484b4e798d5ecdb4",
    (101, 2): "ecdfae21af39d1aa5a432d3864c7ef9adae8d4f5b8381c94a80b9dbf58e14adf",
}


def _historical_clause(path: Optional[Path], article: int, clause: int) -> str:
    if path and path.is_file():
        with CorpusStore(path) as store:
            source = store.get_clause_by_id(f"BLHS2015_D{article}_K{clause}")
            if source:
                text = " ".join(source.content.split())
                if sha256(text.encode()).hexdigest() == _HISTORIC_YOUTH_CLAUSES[article, clause]:
                    return text.split("]", 1)[-1]
    raise IncompleteLegalFacts(f"chính văn khoản {clause} Điều {article} BLHS tại thời điểm thực hiện hành vi")


def _calendar_age(years: float, birth: Optional[str], incident: Optional[str]) -> tuple[str, int]:
    """Use completed calendar months when both dates are known, preserving solver years."""
    if not birth or not incident:
        return _age_label(years), round(years * 12)
    start, end = date.fromisoformat(birth), date.fromisoformat(incident)
    months = (end.year - start.year) * 12 + end.month - start.month

    def anniversary(count: int) -> date:
        year, offset = divmod(start.year * 12 + start.month - 1 + count, 12)
        day = min(start.day, calendar.monthrange(year, offset + 1)[1])
        return date(year, offset + 1, day)

    if anniversary(months) > end:
        months -= 1
    days = (end - anniversary(months)).days
    whole, part = divmod(months, 12)
    label = f"{whole} tuổi" + (f" {part} tháng" if part else "") + (f" {days} ngày" if days else "")
    return label, months


def _age_label(years: float) -> str:
    months = round(years * 12)
    if abs(months - years * 12) > 1e-7:
        return f"{years:g} tuổi"
    whole, part = divmod(months, 12)
    return f"{whole} tuổi" + (f" {part} tháng" if part else "")


def _historical_youth_rule(query, inp, result, db_path):
    """Apply specific rules only for a dated, identified offence and a verified bracket."""
    low = query.lower()
    stage = re.search(r"\bchuẩn bị phạm tội\b", low) and not re.search(
        r"\b(?:không|chưa)(?: phải)?(?: là)?(?: ở giai đoạn)? chuẩn bị phạm tội\b", low,
    )
    cap = re.search(r"\bđiều 101\b", low) and re.search(r"\b(?:mức|trần|tối đa|cao nhất)\b", low)
    readable = result.reasoning_summary.replace(f"{result.age_years} tuổi", _age_label(result.age_years))
    result = result.model_copy(update={"reasoning_summary": readable})
    if not stage and not cap:
        return result, {}
    if not inp.offense_date or not 2018 <= inp.offense_date.year < 2026:
        raise IncompleteLegalFacts("mốc áp dụng BLHS sửa đổi năm 2017 và chính văn cần đối chiếu")
    # Restrict historical arithmetic to unambiguous pre-2024 exercises.
    # Art. 179(2) applies more favourable penalties from promulgation,
    # before the general effective date. Never assume the trial date.
    if cap and (inp.offense_date.year >= 2024 or re.search(
        r"\b(?:hồi tố|chuyển tiếp|xét xử|khởi tố|thi hành án|hiện nay|20(?:2[4-9]|[3-9]\d))\b", low,
    )):
        raise IncompleteLegalFacts("mốc giải quyết vụ án và quy định có lợi theo Điều 119, "
                                   "khoản 2 và khoản 3 Điều 179 Luật Tư pháp người chưa thành niên "
                                   "(quy định có lợi có thể áp dụng từ ngày công bố Luật)")
    article = result.matched_article_blhs
    if article is None or (stage and cap):
        raise IncompleteLegalFacts("tội danh, giai đoạn phạm tội và căn cứ quyết định hình phạt riêng")
    age = result.age_years
    citations = list(result.applicable_articles)
    met = result.liable_for_criminal_responsibility
    facts = {}
    if stage:
        if age < 14:
            return result, {}
        clause = 3 if age < 16 else 2
        text = _historical_clause(db_path, 14, clause)
        covered = {int(n) for n in re.findall(r"\b\d{3}\b", text)}
        if not covered:
            raise IncompleteLegalFacts("danh mục tội ở giai đoạn chuẩn bị")
        punishable = article in covered
        met = age >= 16 or punishable
        facts = {"stage": "preparation", "preparation_punishable": punishable}
        citations.append(f"khoản {clause} Điều 14 BLHS 2015 sửa đổi 2017")
        group = "từ đủ 14 tuổi đến dưới 16 tuổi" if clause == 3 else "từ đủ 16 tuổi"
        scope = " (chỉ Điều 123 và Điều 168)" if clause == 3 else ""
        summary = (
            f"Người {_age_label(age)} thuộc nhóm {group}. Phân loại trên áp dụng cho tội dự định. "
            f"Riêng giai đoạn chuẩn bị, theo {citations[-1]}, Điều {article} "
            f"{'thuộc' if punishable else 'không thuộc'} danh mục{scope}. Với giả thiết đã xác định đúng "
            f"hành vi chuẩn bị và đủ các điều kiện khác, người này {'phải' if punishable else 'không phải'} "
            "chịu trách nhiệm hình sự về việc chuẩn bị phạm tội đó."
        )
    else:
        if not met or not 14 <= age < 18 or re.search(r"\b(?:chưa đạt|nhiều tội|tổng hợp hình phạt)\b", low):
            raise IncompleteLegalFacts("điều kiện áp dụng giới hạn hình phạt tù cho một tội đã hoàn thành")
        clause = 1 if age >= 16 else 2
        _historical_clause(db_path, 101, clause)
        bracket = completed_penalty_brackets(article, db_path=db_path).get(inp.offense_clause_blhs)
        if not bracket or not bracket.resolution.max_penalty_years:
            raise IncompleteLegalFacts("khoản có mức phạt cao nhất là tù có thời hạn")
        months = 12 * bracket.resolution.max_penalty_years
        factor = Fraction(3, 4) if clause == 1 else Fraction(1, 2)
        limit = int(months * factor)
        facts = {"sentence_cap_months": limit}
        citations.append(f"khoản {clause} Điều 101 BLHS 2015 theo bản áp dụng năm {inp.offense_date.year}")
        age_conclusion = result.reasoning_summary
        # Only an express stipulation in the hypothetical can settle the other elements.
        if clause == 1 and re.search(
            r"(?:^|[.;!]\s*)(?:(?:đề )?giả định )?(?:các điều kiện (?:khác|còn lại) đều "
            r"(?:đủ|thỏa mãn|thoả mãn)|đủ các yếu tố cấu thành tội phạm)(?=\s*(?:[.;!]|$))",
            low,
        ):
            age_conclusion = (
                f"Người {_age_label(age)} đã đủ 16 tuổi theo khoản 1 Điều 12 BLHS 2015. "
                "Với giả thiết các điều kiện khác đều đủ, người này phải chịu trách nhiệm hình sự "
                "về tội đã xác định trong đề."
            )
        summary = (
            f"{age_conclusion} Mức tối đa của khung tại khoản {inp.offense_clause_blhs} "
            f"Điều {article} là {bracket.maximum_label}. Đây là mức dùng để phân loại theo Điều 9. "
            f"Nếu Tòa án chọn tù có thời hạn, {citations[-1]} giới hạn mức tù ở "
            f"{factor} × {months} tháng = {limit} tháng tù. "
            "Phép tính dùng phiên bản lịch sử của đề. Khi giải quyết vụ án thực tế cần kiểm tra "
            "quy định có lợi và điều khoản chuyển tiếp của Luật Tư pháp người chưa thành niên."
        )
    return result.model_copy(update={
        "reasoning_summary": summary, "applicable_articles": citations,
        "liable_for_criminal_responsibility": met,
    }), facts


def _supplementary_penalty_case(low, options, evidence, as_of):
    """Separate the verified supplementary clause from the offence bracket."""
    if len(options.article_numbers) != 1 or as_of is None:
        raise IncompleteLegalFacts("tội danh, khoản hình phạt chính và ngày đối chiếu văn bản")
    article = options.article_numbers[0]
    source_text = supporting_penalty_sources(evidence, as_of, article)
    principal, supplements = verified_penalty_brackets(source_text, article)
    main = [number for number in options.clauses if number in principal]
    # A second, unqualified 'khoản N' is common with an explicit first reference.
    # Ignore clauses of other named legal articles, never treat them as this offence.
    remainder = _AGE_ARTICLE_REFERENCE.sub(" ", low)
    local = re.findall(r"\bkhoản\s+(\d{1,2})\b", remainder)
    mentioned = set(options.clauses) | {int(number) for number in local}
    secondary = mentioned - set(main)
    if len(main) != 1 or len(secondary) > 1 or secondary - supplements.keys():
        raise IncompleteLegalFacts("khoản hình phạt chính và khoản bổ sung đã xác minh của cùng tội danh")
    secondary = secondary or set(supplements)
    if len(secondary) != 1:
        raise IncompleteLegalFacts("khoản hình phạt bổ sung của tội danh tại ngày áp dụng")
    supplemental_clause = next(iter(secondary))
    bracket = principal[main[0]]
    if options.ceilings and set(options.ceilings) != {bracket.resolution.max_penalty_years}:
        raise IncompleteLegalFacts("mức cao nhất của khung hình phạt chính khớp với khoản đã nêu")
    proof = {
        "article_number": article,
        "as_of": as_of.isoformat(),
        "principal_clause": main[0],
        "principal_maximum": bracket.maximum_label,
        "supplemental_clause": supplemental_clause,
        "supplemental_text": re.sub(r"^\d+\.\s+", "", " ".join(supplements[supplemental_clause].split())),
    }
    return _AgePenaltyOptions((article,), (main[0],), options.ceilings), bracket, proof


def run_criminal_age_verification(
    *,
    query: Optional[str] = None,
    structured_input: Optional[CriminalAgeInput] = None,
    db_path: Optional[Path] = None,
    evidence: Sequence[RetrievedDoc] = (),
    as_of: Optional[date] = None,
) -> Dict[str, Any]:
    """Run Criminal Age V2 solver and return V2 + V1-compatible fields."""
    clean_q = _expand_legal_text(query or "")
    dob_iso: Optional[str] = None
    crime_iso: Optional[str] = None
    art_417 = False
    penalty = None
    proof = None
    dated_bracket = None
    if structured_input is not None:
        inp = structured_input
    else:
        low = clean_q.lower()
        explain = as_of is not None and asks_penalty_classification(normalize_for_search(low))
        options = _extract_age_penalty_options(low, rules=(32,) if explain else ())
        if explain:
            options, dated_bracket, proof = _supplementary_penalty_case(low, options, evidence, as_of)
        inp, art_417, dob_iso, crime_iso = extract_criminal_age_from_query(clean_q, _options=options)
        if dated_bracket and inp.offense_date and inp.offense_date != as_of:
            raise IncompleteLegalFacts("ngày đối chiếu phù hợp với ngày thực hiện hành vi")
        if options.is_comparison:
            if "chuẩn bị" in clean_q.lower():
                raise IncompleteLegalFacts("điều luật và các khung hình phạt chính áp dụng cho tình huống")
            return _verify_age_penalty_options(inp, options, clean_q, art_417, dob_iso, crime_iso, db_path)

        if (
            inp.offense_article_blhs == 123 and inp.offense_clause_blhs == 3
            and "chuẩn bị phạm tội" not in low
        ):
            raise IncompleteLegalFacts("giai đoạn thực hiện hành vi vì khoản 3 Điều 123 quy định chuẩn bị phạm tội")
        if inp.offense_clause_blhs is None and inp.max_penalty_years is None and inp.severity is None:
            alternatives = _missing_bracket_options(
                clean_q, inp, db_path, allow_matching_legacy_article=as_of is None,
            )
            if alternatives is None:
                raise IncompleteLegalFacts("khoản hoặc mức cao nhất của khung hình phạt áp dụng")
            brackets = None
            if inp.offense_article_blhs == 123 and as_of is not None:
                # Age-at-conduct and provision validity use the same date when one was stated.
                day = inp.offense_date or as_of
                if day != as_of:
                    raise IncompleteLegalFacts("ngày đối chiếu khớp ngày thực hiện hành vi và phiên bản điều luật")
                dated = _dated_article_123_brackets(evidence, db_path, day)
                if dated is None:
                    raise IncompleteLegalFacts("các khung hình phạt chính của Điều 123 tại ngày áp dụng")
                brackets = dated
            conditional = _verify_age_penalty_options(
                inp, alternatives, clean_q, art_417, dob_iso, crime_iso, db_path, brackets=brackets,
            )
            lead = (
                "**Đề chưa đủ tình tiết để xác định khoản áp dụng.** "
                "Xét các khung hình phạt chính của tội giết người đã hoàn thành."
                if inp.offense_article_blhs == 123 else
                "**Chưa xác định khoản áp dụng.** Các trường hợp dưới đây giả định tội phạm "
                "đã hoàn thành. Cần bổ sung tình tiết định khung để chọn trường hợp phù hợp."
            )
            conditional["solution_text"] = lead + "\n\n" + conditional["solution_text"]
            return conditional
        if (
            not explain and as_of is not None and inp.offense_date in (None, as_of)
            and inp.offense_article_blhs is not None and inp.offense_clause_blhs is not None
        ):
            dated_bracket = dated_offence_bracket(
                evidence, as_of, inp.offense_article_blhs, inp.offense_clause_blhs
            )
            if dated_bracket is not None:
                ceiling = dated_bracket.resolution.max_penalty_years
                if inp.max_penalty_years is not None and inp.max_penalty_years != ceiling:
                    raise IncompleteLegalFacts("mức cao nhất của khung hình phạt khớp với khoản đã nêu")
                if inp.severity is not None and inp.severity != dated_bracket.severity:
                    raise IncompleteLegalFacts("mức độ tội phạm khớp với khoản đã nêu")
        if dated_bracket:
            # The dated principal clause establishes the classification.
            inp = inp.model_copy(update={"severity": dated_bracket.severity})
            penalty = dated_bracket.resolution
        elif inp.offense_article_blhs is not None:
            penalty = resolve_penalty_from_corpus(
                inp.model_copy(update={"severity": None, "max_penalty_years": None}), db_path=db_path
            )
            if inp.offense_clause_blhs is not None and penalty.clause_number != inp.offense_clause_blhs:
                raise IncompleteLegalFacts("khoản áp dụng có thể xác nhận trong kho căn cứ")
            if inp.offense_clause_blhs is not None and penalty.max_penalty_years is not None:
                if inp.max_penalty_years is not None and inp.max_penalty_years != penalty.max_penalty_years:
                    raise IncompleteLegalFacts("mức cao nhất của khung hình phạt khớp với khoản đã nêu")
                if inp.severity is not None and resolve_crime_severity(None, penalty.max_penalty_years) != inp.severity:
                    raise IncompleteLegalFacts("mức độ tội phạm khớp với khoản đã nêu")
    res = solve_criminal_age(inp, art_417_applied=art_417, db_penalty=penalty, db_path=db_path)
    res, special = _historical_youth_rule(clean_q, inp, res, db_path)
    # Omit a default clause chosen without an explicit basis. A cap on a
    # juvenile's sentence is not the statutory maximum of the offence.
    maximum = f"{inp.max_penalty_years} năm tù" if inp.max_penalty_years else None
    scope = ""
    maximum_provision = None
    if inp.offense_article_blhs and inp.offense_clause_blhs:
        bracket = dated_bracket or completed_penalty_brackets(
            inp.offense_article_blhs, db_path=db_path
        ).get(inp.offense_clause_blhs)
        if bracket and bracket.severity == res.severity_resolved:
            maximum = bracket.maximum_label
            if not special:
                provision = f"khoản {inp.offense_clause_blhs} Điều {inp.offense_article_blhs}"
                if bracket.custody_range:
                    scope = f"Theo {provision} BLHS 2015, hình phạt tù có thời hạn {bracket.custody_range}. "
                else:
                    maximum_provision = provision
                extra = ""
                if res.age_years < 14:
                    catalog = "thuộc" if res.in_art_12_clause_2_catalog else "không thuộc"
                    extra = (
                        f" Điều {inp.offense_article_blhs} {catalog} danh mục tại khoản 2 Điều 12, "
                        "nhưng khoản này chỉ xét người từ đủ 14 đến dưới 16 tuổi. "
                        "Người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự."
                    )
                elif res.age_years >= 16 and inp.offense_article_blhs in ART_12_CLAUSE_2_CATALOG:
                    extra = (
                        f" Với {provision} đã nêu, người này đáp ứng điều kiện tuổi. "
                        "Danh mục tại khoản 2 Điều 12 dành cho người từ đủ 14 đến dưới 16 tuổi "
                        "nên không áp dụng ở đây."
                    )
                elif res.age_years >= 16:
                    extra = (
                        f" Khi xét {provision}, người này đáp ứng điều kiện tuổi chung. "
                        "Giới hạn danh mục tại khoản 2 Điều 12 không áp dụng cho người từ đủ 16 tuổi. "
                        "Nếu điều luật yêu cầu độ tuổi riêng, phải kiểm tra thêm điều kiện đó."
                    )
                if extra:
                    res = res.model_copy(update={"reasoning_summary": res.reasoning_summary + extra})
    basis = scope + _classification_basis(res.severity_resolved.value, maximum, provision=maximum_provision)
    supplemental_note = render_penalty_classification(proof) if proof else ""
    if proof:
        art = proof["article_number"]
        clause = proof["supplemental_clause"]
        citations = [*res.applicable_articles, f"Khoản {clause} Điều {art} Bộ luật Hình sự 2015",
                     "Khoản 2 Điều 32 Bộ luật Hình sự 2015"]
        res = res.model_copy(update={"applicable_articles": list(dict.fromkeys(citations))})
    age_label, months = _calendar_age(res.age_years, dob_iso, crime_iso)
    if dob_iso and crime_iso:
        res = res.model_copy(update={
            "reasoning_summary": res.reasoning_summary.replace(_age_label(res.age_years), age_label)
        })
    catalog_labels = [
        f"Điều {art} ({entry.official_name})" for art, entry in sorted(ART_12_CLAUSE_2_CATALOG.items())
    ]
    civil_anchor = _build_civil_liability_anchor(clean_q.lower(), res.age_years)
    final_articles = list(res.applicable_articles)
    if civil_anchor and civil_anchor["citation"] not in final_articles:
        final_articles.append(civil_anchor["citation"])
    v2_dump = res.model_dump(mode="json")
    if civil_anchor:
        v2_dump["civil_liability_anchor"] = civil_anchor
        v2_dump["applicable_articles"] = final_articles
    return {
        "normalized_query": clean_q,
        "extracted_dob": dob_iso,
        "extracted_crime_date": crime_iso,
        "age_str": age_label,
        **special,
        "age_years": res.age_years,
        "age_months": months,
        "severity": res.severity_resolved.value,
        "is_liable": special.get("preparation_punishable", res.liable_for_criminal_responsibility),
        "age_requirement_met": res.liable_for_criminal_responsibility,
        "assessment_scope": "age_requirement_only",
        "criminal_liability_determined": False,
        "conclusion": res.reasoning_summary if special.get("stage") else (
            "Đạt mốc tuổi chung từ đủ 16 tuổi, cần xét riêng ngoại lệ theo BLHS"
            if res.age_years >= 16
            else "Điều kiện tuổi: đáp ứng nếu áp dụng tội danh và khung đã nêu"
            if res.liable_for_criminal_responsibility
            else "Điều kiện tuổi: không đáp ứng đối với tội danh và khung đã nêu"
        ),
        "citation": "; ".join(final_articles),
        "in_art_12_clause_2_catalog": res.in_art_12_clause_2_catalog,
        "art_417_applied": res.art_417_applied,
        "applicable_articles": final_articles,
        "clause_2_article_12_catalog": catalog_labels,
        "classification_basis": basis,
        "solution_text": " ".join(
            filter(None, (basis, res.reasoning_summary, supplemental_note, civil_anchor["rule_vi"] if civil_anchor else ""))
        ),
        **({"penalty_classification": proof, "penalty_note": supplemental_note} if proof else {}),
        **({"civil_liability_anchor": civil_anchor} if civil_anchor else {}),
        "v2_result": v2_dump,
    }



def _classification_basis(severity: str, maximum: Optional[str], *, provision: Optional[str] = None) -> str:
    point, band = {
        "LESS_SERIOUS": ("a", "phạt tiền, cải tạo không giam giữ hoặc phạt tù đến 3 năm"),
        "SERIOUS": ("b", "trên 3 năm đến 7 năm tù"),
        "VERY_SERIOUS": ("c", "trên 7 năm đến 15 năm tù"),
        "EXTREMELY_SERIOUS": ("d", "trên 15 năm đến 20 năm tù, tù chung thân hoặc tử hình"),
    }[severity]
    scope = f"điểm {point} khoản 1 Điều 9 BLHS 2015"
    if maximum:
        start = f"Theo {provision} BLHS 2015, mức" if provision else "Mức"
        return f"{start} cao nhất của khung là {maximum}, thuộc phạm vi {band} theo {scope}."
    return f"Theo {scope}, loại này có mức cao nhất của khung là {band}."


def _missing_bracket_options(
    query: str, inp: CriminalAgeInput, db_path: Optional[Path],
    *, allow_matching_legacy_article: bool = False,
) -> Optional[_AgePenaltyOptions]:
    """Show alternatives only for an identified offence and an explicitly open bracket."""
    article = inp.offense_article_blhs
    norm = normalize_for_search(query)
    explicitly_open = re.search(
        r"\b(?:thieu|chua (?:ro|biet|xac dinh)|khong (?:neu|ro|cho biet|xac dinh)) "
        r"(?:ro )?(?:khoan|khung hinh phat)\b", norm,
    )
    if not article or not db_path or (article != 123 and not explicitly_open):
        return None
    if re.search(
        r"\b(?:chuan bi|chua dat|khoan \d+|dong pham|hoac|khong phai toi|bi hai|nan nhan|"
        r"bi (?:trom cap|cuop giat)|nguoi bi thiet hai)\b", norm,
    ):
        return None
    parsed = parse_legal_query(query, mode=ArchetypeMode.CRIMINAL_AGE)
    if (parsed.out_of_corpus_law_mentioned or parsed.historical_laws
            or set(parsed.mentioned_laws) - {"BLHS2015"}
            or any(ref.article_number not in (9, 12, article) for ref in parsed.citations)):
        return None
    named = {
        n for n, entry in ART_12_CLAUSE_2_CATALOG.items()
        if any(f" {alias} " in f" {norm} " for alias in entry.aliases)
    }
    if named and named != {article}:
        return None
    if not db_path.is_file():
        return None
    with CorpusStore(db_path) as store:
        docs = store.exact_article_lookup("BLHS2015", article)
        if len(docs) != 1 or not docs[0].is_active:
            return None
        if docs[0].verification_status != "verified_official":
            # Some legacy exercise snapshots omit verification metadata. Their article
            # is usable for this comparison only when identical to the official text.
            if article != 123 or not allow_matching_legacy_article:
                return None
            if sha256(normalize_for_search(docs[0].content).encode()).hexdigest() != (
                "a73dad16bfe4e87a38163d0c3a3464fd30007ab1bace13d7726818567da50d1e"
            ):
                return None
        # Compare against the article itself. A truncated index must never turn
        # one side of the age threshold into a universal conclusion.
        expected = {
            int(number) for number, lead in re.findall(r"(?m)^\s*(\d+)\.[ \t]+([^\n]+)", docs[0].content)
            if not re.search(r"\b(?:chuẩn bị|còn (?:có thể )?bị)\b", lead, re.IGNORECASE)
        }
    brackets = completed_penalty_brackets(article, db_path=db_path)
    if len(brackets) < 2 or set(brackets) != expected:
        return None
    if article == 123 and set(brackets) != {1, 2}:
        return None
    return _AgePenaltyOptions((article,), tuple(sorted(brackets)), ())


def _dated_article_123_brackets(
    evidence: Sequence[RetrievedDoc], db_path: Optional[Path], day: date,
) -> dict[int, StatutoryPenaltyBracket] | None:
    try:
        from research.v3.unified.legal_corpus import LegalCorpus
    except ModuleNotFoundError:
        return None

    if db_path is None:
        return None
    try:
        legal = LegalCorpus(db_path)
    except ValueError:
        return None
    official = [legal.get_article(f"BLHS2015_D{number}", day) for number in (9, 12, 123)]
    if any(doc is None for doc in official):
        return None
    # The classifier and catalogue use Articles 9 and 12 as encoded in the solver.
    thresholds = (
        "045364fae30cba42dac1b2c726bc3ec99ca173886b7ac4b28878b28f277ca520",
        "fa01f44c467dcbc933560743b3f6500d673ecb6dba0ee1240237ac7254ac4930",
    )
    if any(sha256(normalize_for_search(doc.content).encode()).hexdigest() != pin
           for doc, pin in zip(official[:2], thresholds)):
        return None
    article = official[-1]
    supplied = [doc for doc in evidence if doc.doc_id == article.doc_id and doc.doc_type == "article"]
    if supplied and any(doc.content != article.content for doc in supplied):
        return None
    numbers = {
        int(number) for number, lead in re.findall(r"(?m)^\s*(\d+)\.[ \t]+([^\n]+)", article.content)
        if not re.search(r"\b(?:chuẩn bị|còn (?:có thể )?bị)\b", lead, re.IGNORECASE)
    }
    if numbers != {1, 2}:
        return None
    first = dated_offence_bracket((article,), day, 123, 1)
    second = dated_offence_bracket((article,), day, 123, 2)
    if first is None or second is None:
        return None
    if legal.lookup("BLHS2015_D123", day, clause="1") is None or legal.lookup("BLHS2015_D123", day, clause="2") is None:
        return None
    return {1: first, 2: second}


def _resolve_age_penalty_options(
    article: int, options: _AgePenaltyOptions, db_path: Optional[Path],
) -> List[StatutoryPenaltyBracket]:
    brackets = completed_penalty_brackets(article, db_path=db_path)
    if options.clauses:
        if any(clause not in brackets for clause in options.clauses):
            raise IncompleteLegalFacts("các khoản quy định khung hình phạt chính có căn cứ trong kho")
        selected = [brackets[clause] for clause in options.clauses]
        stated_maxima = tuple(bracket.resolution.max_penalty_years for bracket in selected)
        if options.ceilings and options.ceilings != stated_maxima:
            raise IncompleteLegalFacts("mức cao nhất của khung hình phạt khớp với từng khoản đã nêu")
        return selected

    selected = []
    for maximum in dict.fromkeys(options.ceilings):
        matches = [bracket for bracket in brackets.values() if bracket.resolution.max_penalty_years == maximum]
        if not matches:
            raise IncompleteLegalFacts(f"khung có mức cao nhất {maximum} năm tù theo Điều {article} BLHS")
        # A common maximum cannot identify a unique clause. Keep all matching
        # clauses since the same classification applies to each of them.
        selected.extend(matches)
    return selected


def _verify_age_penalty_options(
    inp: CriminalAgeInput,
    options: _AgePenaltyOptions,
    query: str,
    art_417: bool,
    dob_iso: Optional[str],
    crime_iso: Optional[str],
    db_path: Optional[Path],
    *,
    brackets: dict[int, StatutoryPenaltyBracket] | None = None,
) -> Dict[str, Any]:
    article = inp.offense_article_blhs
    if article is None:
        raise IncompleteLegalFacts("điều luật áp dụng")

    rows = []
    citations = []
    candidates = (
        _resolve_age_penalty_options(article, options, db_path)
        if brackets is None else [brackets[number] for number in options.clauses]
    )
    for bracket in candidates:
        penalty = bracket.resolution
        result = solve_criminal_age(
            inp.model_copy(update={"severity": bracket.severity}),
            art_417_applied=art_417,
            db_penalty=penalty,
        )
        citations.extend(result.applicable_articles)
        rows.append({
            "assessment_scope": "age_requirement_only",
            "subject_name": result.subject_name,
            "age_years": result.age_years,
            "art_417_applied": result.art_417_applied,
            "art_417_rule": result.art_417_rule,
            "article_number": article,
            "clause_number": penalty.clause_number,
            "max_penalty_years": penalty.max_penalty_years,
            "maximum_label": bracket.maximum_label,
            "source_clause_path": penalty.source_clause_path,
            "severity_resolved": result.severity_resolved.value,
            "age_requirement_met": result.liable_for_criminal_responsibility,
            "liable_for_criminal_responsibility": result.liable_for_criminal_responsibility,
            "in_art_12_clause_2_catalog": result.in_art_12_clause_2_catalog,
        })

    first = rows[0]
    age = first["age_years"]
    outcomes = {row["age_requirement_met"] for row in rows}
    severities = {row["severity_resolved"] for row in rows}
    meets_age = next(iter(outcomes)) if len(outcomes) == 1 else None
    severity = next(iter(severities)) if len(severities) == 1 else None
    citations = list(dict.fromkeys(citations))
    conclusion = "Điều kiện tuổi phụ thuộc vào khung hình phạt áp dụng."
    if age >= 16:
        conclusion = "Người thực hiện hành vi đạt mốc tuổi chung theo khoản 1 Điều 12 BLHS ở mỗi khung đã nêu."
    elif meets_age is True:
        conclusion = "Đáp ứng điều kiện tuổi trong tất cả các khung đã nêu."
    elif meets_age is False:
        conclusion = "Không đáp ứng điều kiện tuổi trong các khung đã nêu."
    anchor = {
        "mode": ArchetypeMode.CRIMINAL_AGE.value,
        "status": "CONDITIONAL",
        "assessment_scope": "age_requirement_only",
        "subject_name": first["subject_name"],
        "age_years": age,
        "offense_article_number": article,
        **({"birth_date": dob_iso} if dob_iso else {}),
        **({"incident_date": crime_iso} if crime_iso else {}),
        "verdict": conclusion,
        "age_requirement_met": meets_age,
        "liable_for_criminal_responsibility": meets_age,
        "criminal_liability_determined": False,
        "severity_resolved": severity,
        "in_art_12_clause_2_catalog": first["in_art_12_clause_2_catalog"],
        "art_417_applied": first["art_417_applied"],
        "applicable_articles": citations,
        "structured_table": rows,
        "citations": citations,
    }
    age_label, months = _calendar_age(age, dob_iso, crime_iso)
    age_fact = f"**Tuổi khi thực hiện hành vi:** {age_label}."
    if first["art_417_rule"]:
        age_fact += f" {first['art_417_rule']}."
    if age < 14:
        rule = "Theo khoản 2 Điều 12 BLHS, người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự."
    elif age < 16:
        catalog_fact = "thuộc" if first["in_art_12_clause_2_catalog"] else "không thuộc"
        rule = (
            "Với người từ đủ 14 tuổi đến dưới 16 tuổi, khoản 2 Điều 12 BLHS yêu cầu tội phạm "
            "rất nghiêm trọng hoặc đặc biệt nghiêm trọng và thuộc danh mục. "
            f"Điều {article} {catalog_fact} danh mục này."
        )
    else:
        rule = "Đạt mốc chung từ đủ 16 tuổi theo khoản 1 Điều 12 BLHS, có ngoại lệ theo Bộ luật."
    lines = [age_fact, rule, "**Phân loại từng khung theo Điều 9 BLHS.**"]
    for row in rows:
        severity_vi = _SEVERITY_VI[row["severity_resolved"]]
        assessment = "đáp ứng điều kiện tuổi" if row["age_requirement_met"] else "không đáp ứng điều kiện tuổi"
        lines.append(
            f"- Nếu áp dụng **Khoản {row['clause_number']} Điều {article} BLHS**, "
            f"đây là tội phạm {severity_vi}. "
            f"{_classification_basis(row['severity_resolved'], row['maximum_label'])} "
            f"Trong trường hợp này, người thực hiện hành vi {assessment}."
        )
    if age < 14:
        lines.append(
            "**Kết luận về tuổi** — Người trong đề chưa đến tuổi chịu trách nhiệm hình sự "
            "tại thời điểm thực hiện hành vi. Kết luận này không phụ thuộc vào việc chọn khung hình phạt."
        )
    else:
        lines.extend([
            conclusion,
            "Đây là kiểm tra điều kiện tuổi. Việc xác định khoản nào áp dụng cần dựa vào "
            "tình tiết định khung và các yếu tố cấu thành tội phạm.",
        ])
    answer = "\n\n".join(lines)
    return {
        "normalized_query": query,
        "extracted_dob": dob_iso,
        "extracted_crime_date": crime_iso,
        "age_str": age_label,
        "age_years": age,
        "age_months": months,
        "severity": severity,
        "is_liable": meets_age,
        "age_requirement_met": meets_age,
        "assessment_scope": anchor["assessment_scope"],
        "criminal_liability_determined": False,
        "conclusion": conclusion,
        "citation": "; ".join(citations),
        "applicable_articles": citations,
        "in_art_12_clause_2_catalog": first["in_art_12_clause_2_catalog"],
        "art_417_applied": first["art_417_applied"],
        "solution_text": answer,
        "penalty_options": rows,
        "symbolic_anchor": anchor,
    }


