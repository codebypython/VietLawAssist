"""Tests for Neuro-Symbolic V2 Criminal Age Solver (Art. 9, Art. 12(2) 28 crimes, Art. 417 BLTTHS)."""

from __future__ import annotations

from datetime import date

import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import CrimeSeverity, CriminalAgeInput
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    match_art_12_clause_2,
    resolve_age_art_417_bltths,
    resolve_crime_severity,
    solve_criminal_age,
)


def test_art_12_clause_2_has_exact_28_articles() -> None:
    expected = {
        123, 134, 141, 142, 143, 144, 150, 151,
        168, 169, 170, 171, 173, 178,
        248, 249, 250, 251, 252,
        265, 266, 286, 287, 289, 290, 299, 303, 304,
    }
    assert set(ART_12_CLAUSE_2_CATALOG.keys()) == expected
    assert len(ART_12_CLAUSE_2_CATALOG) == 28


@pytest.mark.parametrize(
    "max_years,expected",
    [
        (3, CrimeSeverity.LESS_SERIOUS),
        (4, CrimeSeverity.SERIOUS),
        (7, CrimeSeverity.SERIOUS),
        (8, CrimeSeverity.VERY_SERIOUS),
        (15, CrimeSeverity.VERY_SERIOUS),
        (16, CrimeSeverity.EXTREMELY_SERIOUS),
    ],
)
def test_art_9_severity_thresholds(max_years: int, expected: CrimeSeverity) -> None:
    assert resolve_crime_severity(None, max_years) == expected


def test_art_9_missing_both_raises() -> None:
    with pytest.raises(ValueError):
        resolve_crime_severity(None, None)


@pytest.mark.parametrize(
    "age,article,max_years,intentional,expected_liable",
    [
        (13.99, 123, 20, True, False),   # Under 14 -> never liable
        (14.0, 123, 20, True, True),     # 14 + catalog + extremely serious + intentional -> True
        (15.5, 173, 7, True, False),     # 15 + catalog (173) + SERIOUS only -> False
        (15.99, 174, 20, True, False),   # 15 + out-of-catalog (174 Fraud) + extremely serious -> False
        (15.5, 123, 10, False, True),    # age gate for a stipulated offence; fault adjudication is separate
        (16.0, 174, 3, True, True),      # 16+ -> liable for all crimes
    ],
)
def test_criminal_age_boundaries(
    age: float,
    article: int,
    max_years: int,
    intentional: bool,
    expected_liable: bool,
) -> None:
    res = solve_criminal_age(
        CriminalAgeInput(
            subject_name="Nguyễn Văn X",
            age_years=age,
            offense_name=f"Hành vi Điều {article}",
            offense_article_blhs=article,
            max_penalty_years=max_years,
            is_intentional=intentional,
        )
    )
    assert res.liable_for_criminal_responsibility is expected_liable


def test_anti_collision_offense_name_matching() -> None:
    in_cat, art = match_art_12_clause_2("Cướp giật tài sản", None, True)
    assert in_cat is True and art == 171

    in_cat_2, art_2 = match_art_12_clause_2("Vô ý làm chết người", None, True)
    assert in_cat_2 is False and art_2 is None

    in_cat_3, art_3 = match_art_12_clause_2("Lừa đảo chiếm đoạt tài sản", None, True)
    assert in_cat_3 is False and art_3 is None


def test_art_417_bltths_dob_resolution_rules() -> None:
    # Point a: Month known (Feb 2008 leap year -> 2008-02-29)
    r_month = resolve_age_art_417_bltths(date(2024, 2, 28), birth_year=2008, birth_month=2)
    assert r_month.effective_dob == date(2008, 2, 29)
    assert r_month.age_years < 16.0  # Pushes suspect under 16 on 2024-02-28!

    # Point b: Quarter known (Q2 -> June 30)
    r_q = resolve_age_art_417_bltths(date(2024, 7, 1), birth_year=2008, birth_quarter=2)
    assert r_q.effective_dob == date(2008, 6, 30)

    # Point c: Half-year known (H1 -> June 30, H2 -> Dec 31)
    r_h1 = resolve_age_art_417_bltths(date(2024, 7, 1), birth_year=2008, birth_half=1)
    assert r_h1.effective_dob == date(2008, 6, 30)

    # Point d: Year only (Dec 31) -> on 2024-06-01, person born 2010 is 13.41y (<14!)
    r_y = resolve_age_art_417_bltths(date(2024, 6, 1), birth_year=2010)
    assert r_y.effective_dob == date(2010, 12, 31)
    assert r_y.age_years < 14.0
    res = solve_criminal_age(
        CriminalAgeInput(
            subject_name="Trần Văn Y",
            age_years=r_y.age_years,
            offense_name="Giết người",
            offense_article_blhs=123,
            severity=CrimeSeverity.EXTREMELY_SERIOUS,
        ),
        art_417_applied=True,
    )
    assert res.liable_for_criminal_responsibility is False
    assert "Điều 417 Bộ luật Tố tụng hình sự 2015" in res.applicable_articles

    # Point đ: Forensic age range -> minimum age
    r_forensic = resolve_age_art_417_bltths(date(2024, 6, 1), forensic_age_range=(13, 15))
    assert r_forensic.age_years == 13.0
