"""Neuro-Symbolic V2 Criminal Age Solver (Art. 9, Art. 12(1)/(2) 28-crime catalog, Art. 417 BLTTHS 2015)."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
import sqlite3
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict

from VietLawAssist_Cloud_V2.contracts.solver_models import (
    CrimeSeverity,
    CriminalAgeInput,
    CriminalAgeResult,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

_DEFAULT_CORPUS_DB = Path(__file__).resolve().parent.parent / "runtime_data" / "vietlaw_v2.db"


@dataclass(frozen=True)
class CrimeCatalogEntry:
    article: int
    official_name: str
    aliases: Tuple[str, ...]


# Complete 28-crime catalog under Art. 12(2) Penal Code 2015 (amended 2017)
ART_12_CLAUSE_2_CATALOG: Dict[int, CrimeCatalogEntry] = {
    123: CrimeCatalogEntry(123, "Tội giết người", ("giet nguoi", "co y giet nguoi")),
    134: CrimeCatalogEntry(
        134,
        "Tội cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác",
        ("co y gay thuong tich", "gay ton hai cho suc khoe"),
    ),
    141: CrimeCatalogEntry(141, "Tội hiếp dâm", ("hiep dam",)),
    142: CrimeCatalogEntry(
        142,
        "Tội hiếp dâm người dưới 16 tuổi",
        ("hiep dam nguoi duoi 16 tuoi", "hiep dam tre em"),
    ),
    143: CrimeCatalogEntry(143, "Tội cưỡng dâm", ("cuong dam",)),
    144: CrimeCatalogEntry(
        144,
        "Tội cưỡng dâm người từ đủ 13 tuổi đến dưới 16 tuổi",
        ("cuong dam nguoi tu du 13 tuoi den duoi 16 tuoi",),
    ),
    150: CrimeCatalogEntry(150, "Tội mua bán người", ("mua ban nguoi",)),
    151: CrimeCatalogEntry(
        151,
        "Tội mua bán người dưới 16 tuổi",
        ("mua ban nguoi duoi 16 tuoi", "mua ban tre em"),
    ),
    168: CrimeCatalogEntry(168, "Tội cướp tài sản", ("cuop tai san",)),
    169: CrimeCatalogEntry(
        169,
        "Tội bắt cóc nhằm chiếm đoạt tài sản",
        ("bat coc nham chiem doat tai san", "bat coc chiem doat tai san"),
    ),
    170: CrimeCatalogEntry(170, "Tội cưỡng đoạt tài sản", ("cuong doat tai san",)),
    171: CrimeCatalogEntry(171, "Tội cướp giật tài sản", ("cuop giat tai san", "cuop giat")),
    173: CrimeCatalogEntry(173, "Tội trộm cắp tài sản", ("trom cap tai san", "trom cap")),
    178: CrimeCatalogEntry(
        178,
        "Tội hủy hoại hoặc cố ý làm hư hỏng tài sản",
        ("huy hoai tai san", "co y lam hu hong tai san", "huy hoai hoac co y lam hu hong tai san"),
    ),
    248: CrimeCatalogEntry(248, "Tội sản xuất trái phép chất ma túy", ("san xuat trai phep chat ma tuy",)),
    249: CrimeCatalogEntry(249, "Tội tàng trữ trái phép chất ma túy", ("tang tru trai phep chat ma tuy",)),
    250: CrimeCatalogEntry(250, "Tội vận chuyển trái phép chất ma túy", ("van chuyen trai phep chat ma tuy",)),
    251: CrimeCatalogEntry(251, "Tội mua bán trái phép chất ma túy", ("mua ban trai phep chat ma tuy",)),
    252: CrimeCatalogEntry(252, "Tội chiếm đoạt chất ma túy", ("chiem doat chat ma tuy",)),
    265: CrimeCatalogEntry(265, "Tội tổ chức đua xe trái phép", ("to chuc dua xe trai phep",)),
    266: CrimeCatalogEntry(266, "Tội đua xe trái phép", ("dua xe trai phep",)),
    286: CrimeCatalogEntry(
        286,
        "Tội phát tán chương trình tin học gây hại cho hoạt động của mạng máy tính, mạng viễn thông, phương tiện điện tử",
        ("phat tan chuong trinh tin hoc gay hai", "phat tan ma doc", "phat tan virus"),
    ),
    287: CrimeCatalogEntry(
        287,
        "Tội cản trở hoặc gây rối loạn hoạt động của mạng máy tính, mạng viễn thông, phương tiện điện tử",
        ("can tro hoac gay roi loan hoat dong cua mang may tinh", "gay roi loan mang may tinh"),
    ),
    289: CrimeCatalogEntry(
        289,
        "Tội xâm nhập trái phép vào mạng máy tính, mạng viễn thông hoặc phương tiện điện tử của người khác",
        ("xam nhap trai phep vao mang may tinh", "xam nhap mang may tinh"),
    ),
    290: CrimeCatalogEntry(
        290,
        "Tội sử dụng mạng máy tính, mạng viễn thông, phương tiện điện tử thực hiện hành vi chiếm đoạt tài sản",
        ("su dung mang may tinh chiem doat tai san", "su dung mang may tinh mang vien thong"),
    ),
    299: CrimeCatalogEntry(299, "Tội khủng bố", ("khung bo",)),
    303: CrimeCatalogEntry(
        303,
        "Tội phá hủy công trình, cơ sở, phương tiện quan trọng về an ninh quốc gia",
        ("pha huy cong trinh quan trong ve an ninh quoc gia", "pha huy cong trinh co so phuong tien quan trong"),
    ),
    304: CrimeCatalogEntry(
        304,
        "Tội chế tạo, tàng trữ, vận chuyển, sử dụng, mua bán trái phép hoặc chiếm đoạt vũ khí quân dụng, phương tiện kỹ thuật quân sự",
        ("vu khi quan dung", "phuong tien ky thuat quan su"),
    ),
}

_SORTED_ALIAS_INDEX: List[Tuple[str, int]] = sorted(
    [(alias, art) for art, entry in ART_12_CLAUSE_2_CATALOG.items() for alias in entry.aliases],
    key=lambda x: len(x[0]),
    reverse=True,
)

_PENALTY_MAX_YEARS_RE = re.compile(
    r"(?:đến|tới)\s+(\d{1,2})\s+năm(?:\s+tù)?|phạt\s+tù\s+(\d{1,2})\s+năm",
    flags=re.IGNORECASE,
)

# Official BLHS 2015 clause ceilings for articles whose seeded text only holds Clause 1/2.
_BLHS_STATUTORY_CLAUSE_MAX_YEARS: Dict[Tuple[int, int], int] = {
    (134, 2): 6,
    (134, 3): 10,
    (134, 4): 14,
    (134, 5): 30,
    (174, 3): 15,
    (174, 4): 30,
    (175, 2): 7,
    (175, 3): 12,
    (175, 4): 20,
}


def resolve_crime_severity(
    severity: Optional[CrimeSeverity],
    max_penalty_years: Optional[int],
) -> CrimeSeverity:
    """Resolve crime severity under Article 9 Penal Code 2015 (amended 2017)."""
    if severity is not None:
        return severity
    if max_penalty_years is None:
        raise ValueError("Either 'severity' or 'max_penalty_years' must be provided to classify Art. 9.")
    if max_penalty_years <= 3:
        return CrimeSeverity.LESS_SERIOUS
    if max_penalty_years <= 7:
        return CrimeSeverity.SERIOUS
    if max_penalty_years <= 15:
        return CrimeSeverity.VERY_SERIOUS
    return CrimeSeverity.EXTREMELY_SERIOUS


def match_art_12_clause_2(
    offense_name: str,
    offense_article_blhs: Optional[int],
    is_intentional: Optional[bool] = None,
) -> Tuple[bool, Optional[int]]:
    """Resolve catalog membership by offence, not by an independent fault gate.

    The optional fault argument is accepted for existing callers. Its value does
    not change the statutory catalog or establish the elements of an offence.
    """

    if offense_article_blhs is not None:
        return (offense_article_blhs in ART_12_CLAUSE_2_CATALOG), offense_article_blhs

    norm = f" {normalize_for_search(offense_name)} "
    # Anti-collision guard: unintentional homicide / fraud are outside Art. 12(2)
    if any(name in norm for name in ("vo y lam chet nguoi", "vo y gay thuong tich", "lua dao", "lam dung tin nhiem")):
        return False, None

    for alias, art_num in _SORTED_ALIAS_INDEX:
        if f" {alias} " in norm:
            return True, art_num
    return False, None


class Art417AgeResolution(BaseModel):
    """Result of resolving unknown DOB under Article 417(2) BLTTHS 2015."""

    model_config = ConfigDict(extra="forbid")

    effective_dob: Optional[date] = None
    age_years: float
    art_417_applied: bool = True
    rule_applied: str
    legal_basis: str = "Điều 417 Khoản 2 Bộ luật Tố tụng hình sự 2015"


class DbPenaltyResolution(BaseModel):
    """Result of resolving offense article and maximum statutory penalty from SQLite BLHS2015."""

    model_config = ConfigDict(extra="forbid")

    article_number: Optional[int] = None
    clause_number: Optional[int] = None
    max_penalty_years: Optional[int] = None
    source_clause_path: Optional[str] = None
    resolved_from_db: bool = False
    offense_title: Optional[str] = None
    offense_instrument: Optional[str] = None


@dataclass(frozen=True)
class StatutoryPenaltyBracket:
    resolution: DbPenaltyResolution
    maximum_label: str
    severity: CrimeSeverity
    custody_range: Optional[str] = None


def _exact_age_years(dob: date, on_date: date) -> float:
    if on_date < dob:
        raise ValueError("offense_date cannot be earlier than effective_dob")
    years = on_date.year - dob.year
    anniversary = date(on_date.year, dob.month, dob.day) if not (dob.month == 2 and dob.day == 29 and not calendar.isleap(on_date.year)) else date(on_date.year, 2, 28)
    if on_date < anniversary:
        years -= 1
        prev_year = on_date.year - 1
        prev_anniv = date(prev_year, dob.month, dob.day) if not (dob.month == 2 and dob.day == 29 and not calendar.isleap(prev_year)) else date(prev_year, 2, 28)
        days_since = (on_date - prev_anniv).days
        return round(years + days_since / 365.25, 4)
    days_since = (on_date - anniversary).days
    return round(years + days_since / 365.25, 4)


def resolve_age_art_417_bltths(
    offense_date: Optional[date],
    *,
    birth_year: Optional[int] = None,
    birth_month: Optional[int] = None,
    birth_day: Optional[int] = None,
    birth_quarter: Optional[int] = None,
    birth_half: Optional[int] = None,
    forensic_age_range: Optional[Tuple[int, int]] = None,
) -> Art417AgeResolution:
    """Resolve age conservatively in favor of minor under Art. 417(2) BLTTHS 2015."""
    if forensic_age_range is not None:
        min_age, max_age = forensic_age_range
        if min_age < 0 or max_age < min_age:
            raise ValueError("Invalid forensic_age_range")
        return Art417AgeResolution(
            effective_dob=None,
            age_years=float(min_age),
            art_417_applied=True,
            rule_applied=f"Điểm đ Khoản 2 Điều 417 BLTTHS 2015 (giám định tuổi [{min_age}, {max_age}] -> lấy tuổi nhỏ nhất {min_age})",
            legal_basis="Điều 417 Khoản 2 Điểm đ Bộ luật Tố tụng hình sự 2015",
        )

    if birth_year is None or offense_date is None:
        raise ValueError("Cần năm sinh và ngày thực hiện hành vi, hoặc kết quả giám định tuổi.")

    if birth_month is not None and birth_day is not None:
        dob = date(birth_year, birth_month, birth_day)
        return Art417AgeResolution(
            effective_dob=dob,
            age_years=_exact_age_years(dob, offense_date),
            art_417_applied=False,
            rule_applied=f"Khoản 1 Điều 417 BLTTHS 2015 (xác định đầy đủ ngày sinh {dob.isoformat()})",
            legal_basis="Điều 417 Khoản 1 Bộ luật Tố tụng hình sự 2015",
        )

    if birth_month is not None:
        last_day = calendar.monthrange(birth_year, birth_month)[1]
        dob = date(birth_year, birth_month, last_day)
        return Art417AgeResolution(
            effective_dob=dob,
            age_years=_exact_age_years(dob, offense_date),
            art_417_applied=True,
            rule_applied=f"Điểm a Khoản 2 Điều 417 BLTTHS 2015 (biết tháng {birth_month}/{birth_year} -> lấy ngày cuối tháng {dob.isoformat()})",
            legal_basis="Điều 417 Khoản 2 Điểm a Bộ luật Tố tụng hình sự 2015",
        )

    if birth_quarter is not None:
        if birth_quarter not in (1, 2, 3, 4):
            raise ValueError("birth_quarter must be in 1..4")
        end_month = birth_quarter * 3
        last_day = calendar.monthrange(birth_year, end_month)[1]
        dob = date(birth_year, end_month, last_day)
        return Art417AgeResolution(
            effective_dob=dob,
            age_years=_exact_age_years(dob, offense_date),
            art_417_applied=True,
            rule_applied=f"Điểm b Khoản 2 Điều 417 BLTTHS 2015 (biết quý {birth_quarter}/{birth_year} -> lấy ngày {dob.isoformat()})",
            legal_basis="Điều 417 Khoản 2 Điểm b Bộ luật Tố tụng hình sự 2015",
        )

    if birth_half is not None:
        if birth_half not in (1, 2):
            raise ValueError("birth_half must be 1 or 2")
        dob = date(birth_year, 6, 30) if birth_half == 1 else date(birth_year, 12, 31)
        return Art417AgeResolution(
            effective_dob=dob,
            age_years=_exact_age_years(dob, offense_date),
            art_417_applied=True,
            rule_applied=f"Điểm c Khoản 2 Điều 417 BLTTHS 2015 (biết nửa {'đầu' if birth_half == 1 else 'cuối'} năm {birth_year} -> lấy ngày {dob.isoformat()})",
            legal_basis="Điều 417 Khoản 2 Điểm c Bộ luật Tố tụng hình sự 2015",
        )

    dob = date(birth_year, 12, 31)
    return Art417AgeResolution(
        effective_dob=dob,
        age_years=_exact_age_years(dob, offense_date),
        art_417_applied=True,
        rule_applied=f"Điểm d Khoản 2 Điều 417 BLTTHS 2015 (chỉ biết năm {birth_year} -> lấy ngày cuối năm {dob.isoformat()})",
        legal_basis="Điều 417 Khoản 2 Điểm d Bộ luật Tố tụng hình sự 2015",
    )


def _extract_max_penalty_from_clause_text(text: str) -> Optional[int]:
    low = text.lower()
    if "tử hình" in low or "tù chung thân" in low:
        return 30
    found: List[int] = []
    for m in _PENALTY_MAX_YEARS_RE.finditer(low):
        val = m.group(1) or m.group(2)
        if val:
            found.append(int(val))
    if found:
        return max(found)
    if "cải tạo không giam giữ" in low or "phạt tiền" in low:
        return 3
    return None


def _parse_vn_number(raw: str) -> int:
    return int(re.sub(r"[.,\s]", "", raw))


def _clause_matches_vnd_amount(clause_text: str, amount_vnd: int) -> bool:
    low = clause_text.lower()
    m_range = re.search(
        r"từ\s+(\d[\d.]*)\s*đồng\s+đến\s+dưới\s+(\d[\d.]*)\s*đồng",
        low,
    )
    if m_range:
        lo = _parse_vn_number(m_range.group(1))
        hi = _parse_vn_number(m_range.group(2))
        return lo <= amount_vnd < hi
    m_above = re.search(r"(\d[\d.]*)\s*đồng\s+trở\s+lên", low)
    if m_above:
        lo = _parse_vn_number(m_above.group(1))
        return amount_vnd >= lo
    return False


_PRISON_TERM_RE = re.compile(
    r"\bphạt tù\s+(?:(?:từ\s+)?(?P<low>\d{1,2})\s+(?P<low_unit>năm|tháng)(?:\s+tù)?\s+)?"
    r"(?:(?:đến|tới)\s+)?(?P<number>\d{1,2})\s+(?P<unit>năm|tháng)\b"
)


def completed_penalty_brackets(
    article_number: int,
    *,
    db_path: Optional[Path] = None,
) -> Dict[int, StatutoryPenaltyBracket]:
    """Find completed-offence penalty clauses without a default or a whole-article fallback."""
    target_db = Path(db_path) if db_path is not None else _DEFAULT_CORPUS_DB
    if not target_db.is_file():
        return {}
    conn = sqlite3.connect(f"file:{target_db.as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT clause_number, clause_id, content
            FROM article_clauses
            WHERE law_code = 'BLHS2015' AND article_number = ?
                AND clause_id = 'BLHS2015_D' || article_number || '_K' || clause_number
            ORDER BY clause_number
            """,
            (article_number,),
        ).fetchall()
    finally:
        conn.close()

    return {
        int(number): bracket for number, source, text in rows
        if (bracket := statutory_penalty_bracket(article_number, int(number), str(source), str(text)))
    }


def statutory_penalty_bracket(
    article_number: int, number: int, source: str, text: str,
) -> Optional[StatutoryPenaltyBracket]:
    """Read a completed-offence bracket from one previously located statutory clause."""
    # The lead sentence specifies the applicable penalty. Lettered points
    # can refer to other penalties or crimes and are not the clause ceiling.
    lead = str(text).splitlines()[0].lower() if text else ""
    if "chuẩn bị" in lead or re.search(r"\bcòn (?:có thể )?bị\b", lead):
        return None
    custody_range = None
    if "tử hình" in lead:
        years, label, severity = None, "tử hình", CrimeSeverity.EXTREMELY_SERIOUS
    elif "tù chung thân" in lead:
        years, label, severity = None, "tù chung thân", CrimeSeverity.EXTREMELY_SERIOUS
    elif prison_term := _PRISON_TERM_RE.search(lead):
        number_text = int(prison_term["number"])
        unit = prison_term["unit"]
        years = number_text if unit == "năm" else None
        label = f"{number_text} {unit} tù"
        if prison_term["low"]:
            custody_range = (
                f"từ {int(prison_term['low'])} {prison_term['low_unit']} đến {number_text} {unit}"
            )
        severity = resolve_crime_severity(None, years) if years is not None else CrimeSeverity.LESS_SERIOUS
    elif "phạt tù" not in lead and ("cải tạo không giam giữ" in lead or "phạt tiền" in lead):
        years, severity = None, CrimeSeverity.LESS_SERIOUS
        label = "cải tạo không giam giữ" if "cải tạo không giam giữ" in lead else "phạt tiền"
    else:
        return None
    return StatutoryPenaltyBracket(
        DbPenaltyResolution(
            article_number=article_number,
            clause_number=int(number),
            max_penalty_years=years,
            source_clause_path=str(source),
            resolved_from_db=True,
        ),
        label,
        severity,
        custody_range,
    )


def resolve_penalty_from_corpus(
    inp: CriminalAgeInput,
    *,
    db_path: Optional[Path] = None,
) -> DbPenaltyResolution:
    """Resolve missing article number and max penalty bracket from read-only vietlaw_v2.db."""
    target_db = Path(db_path) if db_path is not None else _DEFAULT_CORPUS_DB
    art_num = inp.offense_article_blhs
    if art_num is None:
        _, matched_art = match_art_12_clause_2(inp.offense_name, None, is_intentional=True)
        if matched_art is not None:
            art_num = matched_art

    if not target_db.exists():
        return DbPenaltyResolution(article_number=art_num, max_penalty_years=inp.max_penalty_years)

    conn = sqlite3.connect(f"file:{target_db.as_posix()}?mode=ro", uri=True)
    try:
        if art_num is None:
            folded_offense = normalize_for_search(inp.offense_name)
            best_len = 0
            for db_art_num, db_title in conn.execute(
                "SELECT article_number, title FROM articles WHERE law_code = 'BLHS2015'"
            ).fetchall():
                title_clean = normalize_for_search(
                    re.sub(r"^Điều\s+\d+\.\s*", "", str(db_title))
                )
                core_title = re.sub(r"^toi\s+", "", title_clean).strip()
                if (
                    len(core_title) >= 5
                    and core_title in folded_offense
                    and len(core_title) > best_len
                ):
                    best_len = len(core_title)
                    art_num = int(db_art_num)

        if art_num is None or (inp.severity is not None and inp.max_penalty_years is not None):
            return DbPenaltyResolution(article_number=art_num, max_penalty_years=inp.max_penalty_years)

        rows = conn.execute(
            """
            SELECT clause_number, clause_id, content
            FROM article_clauses
            WHERE law_code = 'BLHS2015' AND article_number = ?
            ORDER BY clause_number ASC
            """,
            (art_num,),
        ).fetchall()
        art_row = conn.execute(
            "SELECT id, content FROM articles WHERE law_code = 'BLHS2015' AND article_number = ?",
            (art_num,),
        ).fetchone()
    finally:
        conn.close()

    by_clause: Dict[int, Tuple[str, str]] = {}
    for c_num, c_id, c_text in rows:
        if c_num is None:
            continue
        cn = int(c_num)
        prev_path, prev_txt = by_clause.get(cn, (str(c_id), ""))
        by_clause[cn] = (prev_path, f"{prev_txt}\n{c_text}".strip())

    chosen_clause = inp.offense_clause_blhs
    if chosen_clause is None and inp.asset_or_damage_vnd is not None:
        for c_num, (_, c_txt) in sorted(by_clause.items()):
            if _clause_matches_vnd_amount(c_txt, inp.asset_or_damage_vnd):
                chosen_clause = c_num
                break

    if chosen_clause is not None and chosen_clause in by_clause:
        c_path, c_txt = by_clause[chosen_clause]
        max_years = _extract_max_penalty_from_clause_text(c_txt)
        if max_years is not None:
            return DbPenaltyResolution(
                article_number=art_num,
                clause_number=chosen_clause,
                max_penalty_years=max_years,
                source_clause_path=c_path,
                resolved_from_db=True,
            )

    if chosen_clause is not None and (art_num, chosen_clause) in _BLHS_STATUTORY_CLAUSE_MAX_YEARS:
        return DbPenaltyResolution(
            article_number=art_num,
            clause_number=chosen_clause,
            max_penalty_years=_BLHS_STATUTORY_CLAUSE_MAX_YEARS[(art_num, chosen_clause)],
            source_clause_path=f"BLHS2015:D{art_num}:K{chosen_clause}",
            resolved_from_db=True,
        )

    if 1 in by_clause:
        c_path, c_txt = by_clause[1]
        max_years = _extract_max_penalty_from_clause_text(c_txt)
        if max_years is not None:
            return DbPenaltyResolution(
                article_number=art_num,
                clause_number=1,
                max_penalty_years=max_years,
                source_clause_path=c_path,
                resolved_from_db=True,
            )

    best_years = 0
    best_path: Optional[str] = None
    for _c_num, (c_path, c_txt) in sorted(by_clause.items()):
        low_txt = c_txt.lower()
        if "chuẩn bị phạm tội" in low_txt or "còn có thể bị" in low_txt:
            continue
        yrs = _extract_max_penalty_from_clause_text(c_txt)
        if yrs is not None and yrs > best_years:
            best_years = yrs
            best_path = c_path
    if best_years > 0:
        return DbPenaltyResolution(
            article_number=art_num,
            max_penalty_years=best_years,
            source_clause_path=best_path,
            resolved_from_db=True,
        )

    if art_row is not None:
        max_years = _extract_max_penalty_from_clause_text(str(art_row[1]))
        if max_years is not None:
            return DbPenaltyResolution(
                article_number=art_num,
                max_penalty_years=max_years,
                source_clause_path=str(art_row[0]),
                resolved_from_db=True,
            )

    return DbPenaltyResolution(article_number=art_num, max_penalty_years=inp.max_penalty_years)


def meets_minor_art12_conditions(severity: CrimeSeverity, in_catalog: bool) -> bool:
    """Age 14–15 gate, for an already identified offence under Article 12(2)."""
    return in_catalog and severity in (CrimeSeverity.VERY_SERIOUS, CrimeSeverity.EXTREMELY_SERIOUS)


def _hypothetical_offense(
    inp: CriminalAgeInput, article: Optional[int], penalty: Optional[DbPenaltyResolution],
) -> str:
    """Keep the hypothetical classification tied to the legally identified provision."""
    if article is None:
        return f"tội danh giả định “{inp.offense_name}”"
    clause = inp.offense_clause_blhs
    location = f"khoản {clause} Điều {article}" if clause is not None else f"Điều {article}"
    catalog_entry = ART_12_CLAUSE_2_CATALOG.get(article)
    title = penalty.offense_title if penalty else None
    if not title and catalog_entry is not None:
        title = catalog_entry.official_name
    named = f" “{title}”" if title else ""
    return f"tội danh giả định{named} theo {location}"


def solve_criminal_age(
    inp: CriminalAgeInput,
    *,
    art_417_applied: bool = False,
    db_penalty: Optional[DbPenaltyResolution] = None,
    db_path: Optional[Path] = None,
) -> CriminalAgeResult:
    """Determine criminal responsibility under Art. 9, Art. 12(1)/(2) BLHS 2015, and Art. 417 BLTTHS."""
    resolved_417 = bool(art_417_applied)
    art_417_rule: Optional[str] = None

    if inp.age_years is not None:
        age = inp.age_years
    elif inp.forensic_age_min is not None:
        max_a = inp.forensic_age_max if inp.forensic_age_max is not None else inp.forensic_age_min
        res_417 = resolve_age_art_417_bltths(
            inp.offense_date,
            forensic_age_range=(inp.forensic_age_min, max_a),
        )
        age = res_417.age_years
        resolved_417 = resolved_417 or res_417.art_417_applied
        art_417_rule = res_417.rule_applied
    elif inp.birth_year is not None:
        res_417 = resolve_age_art_417_bltths(
            inp.offense_date,
            birth_year=inp.birth_year,
            birth_month=inp.birth_month,
            birth_day=inp.birth_day,
            birth_quarter=inp.birth_quarter,
            birth_half=inp.birth_half,
        )
        age = res_417.age_years
        resolved_417 = resolved_417 or res_417.art_417_applied
        art_417_rule = res_417.rule_applied
    else:
        raise ValueError("CriminalAgeInput requires age_years, birth_year, or forensic_age_min.")

    resolved_db_penalty = db_penalty
    if resolved_db_penalty is None and (
        (inp.severity is None and inp.max_penalty_years is None) or inp.offense_article_blhs is None
    ):
        resolved_db_penalty = resolve_penalty_from_corpus(inp, db_path=db_path)

    resolved_article = (
        resolved_db_penalty.article_number
        if resolved_db_penalty and resolved_db_penalty.article_number
        else inp.offense_article_blhs
    )
    resolved_max_years = (
        inp.max_penalty_years
        if inp.max_penalty_years is not None
        else (resolved_db_penalty.max_penalty_years if resolved_db_penalty else None)
    )

    severity = resolve_crime_severity(inp.severity, resolved_max_years)
    in_catalog, matched_article = match_art_12_clause_2(
        inp.offense_name,
        resolved_article,
        inp.is_intentional,
    )

    final_art = matched_article or resolved_article
    articles: List[str] = ["Điều 9 Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)"]

    if age < 14.0:
        liable = False
        articles.append("Điều 12 Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)")
        summary = (
            f"{inp.subject_name} ({age} tuổi) chưa đủ 14 tuổi tại thời điểm được nêu. "
            "Chưa đạt ngưỡng tuổi theo Điều 12 BLHS 2015."
        )
    elif age < 16.0:
        articles.append("Điều 12 Khoản 2 Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)")
        qualifying_severity = severity in (
            CrimeSeverity.VERY_SERIOUS,
            CrimeSeverity.EXTREMELY_SERIOUS,
        )
        liable = meets_minor_art12_conditions(severity, in_catalog)
        provision = _hypothetical_offense(inp, final_art, resolved_db_penalty)
        if liable:
            summary = (
                f"{inp.subject_name} ({age} tuổi, từ đủ 14 đến dưới 16 tuổi) đáp ứng điều kiện tuổi "
                f"nếu áp dụng {provision}, thuộc danh mục khoản 2 Điều 12 BLHS "
                "và đạt mức độ luật định. Kết quả kiểm tuổi chưa kết luận tội danh, yếu tố lỗi "
                "hay trách nhiệm hình sự toàn diện."
            )
        else:
            reasons: List[str] = []
            if not in_catalog:
                offense = f"Điều {final_art}" if final_art is not None else "tội danh trong giả định"
                reasons.append(f"{offense} không nằm trong danh mục tại khoản 2 Điều 12 BLHS 2015")
            if not qualifying_severity:
                reasons.append("mức độ chưa đạt rất nghiêm trọng hoặc đặc biệt nghiêm trọng theo Điều 9")
            summary = (
                f"{inp.subject_name} ({age} tuổi, từ đủ 14 đến dưới 16 tuổi) không đáp ứng "
                f"điều kiện tuổi đối với {provision} vì {' và '.join(reasons)}."
            )
    else:
        liable = True
        articles.append("Điều 12 Khoản 1 Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)")
        minor_note = " (lưu ý chính sách người dưới 18 tuổi phạm tội nếu chưa đủ 18)" if age < 18.0 else ""
        summary = (
            f"{inp.subject_name} ({age} tuổi) đạt mốc tuổi chung từ đủ 16 tuổi theo khoản 1 Điều 12 BLHS 2015, "
            f"trừ những tội phạm mà Bộ luật có quy định khác{minor_note}. "
            "Cần xét riêng ngoại lệ, tội danh, lỗi và các dấu hiệu cấu thành."
        )

    if final_art is not None:
        citation = f"Điều {final_art} Bộ luật Hình sự 2015"
        if resolved_db_penalty and resolved_db_penalty.offense_instrument:
            citation += f" (phiên bản theo {resolved_db_penalty.offense_instrument})"
        articles.append(citation)
    if resolved_417:
        articles.append("Điều 417 Bộ luật Tố tụng hình sự 2015")

    return CriminalAgeResult(
        subject_name=inp.subject_name,
        age_years=age,
        art_417_applied=resolved_417,
        art_417_rule=art_417_rule,
        liable_for_criminal_responsibility=liable,
        severity_resolved=severity,
        in_art_12_clause_2_catalog=in_catalog,
        matched_article_blhs=final_art,
        resolved_from_db=bool(resolved_db_penalty and resolved_db_penalty.resolved_from_db),
        source_clause_path=resolved_db_penalty.source_clause_path if resolved_db_penalty else None,
        applicable_articles=list(dict.fromkeys(articles)),
        reasoning_summary=summary,
    )
