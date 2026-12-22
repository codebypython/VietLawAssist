"""Validate the unknown shared-property interest and its isolated hypothesis."""
from datetime import date
from fractions import Fraction
import json
import os
from pathlib import Path

import pytest

from engine.tests.test_v31_exam_succession import DatedSources
from research.v3.unified.legal_corpus import LegalCorpus
from VietLawAssist_Cloud_V2.backend.exam_ownership import solve_ownership_estate
from VietLawAssist_Cloud_V2.backend import exam_plan


REPO = Path(exam_plan.__file__).resolve().parents[2]
DEVELOPMENT = REPO / "research/v3/unified/exam_dev_data/cases.jsonl"
CASE = next(
    row["question"] for row in map(json.loads, DEVELOPMENT.read_text(encoding="utf8").splitlines())
    if row["topic_key"] == "estate-unknown-ownership"
)
PARTS = ("Ý 1", "Ý 2", "Ý 3")


def _solve(text=CASE, legal=None):
    return solve_ownership_estate(exam_plan.plan_exam(text), DatedSources() if legal is None else legal)


def test_unknown_interest_keeps_actual_estate_distinct_from_hypothesis():
    rows = _solve()
    assert list(rows) == list(PARTS)
    facts, rule, scenario = [rows[label] for label in PARTS]
    assert [row["status"] for row in (facts, rule, scenario)] == ["answer", "clarification", "answer"]

    assert facts["facts"]["deceased"] == "Đức"
    assert facts["facts"]["shared_property_value_vnd"] == 1_200_000_000
    assert facts["facts"]["separate_assets_vnd"] == 180_000_000
    assert facts["facts"]["funeral_expenses_vnd"] == 40_000_000
    assert facts["facts"]["ownership_exact"] is None
    assert "đứng tên" in facts["answer"] and "50%" not in facts["answer"]
    assert rule["facts"]["per_heir_formula_exact_vnd"] == {
        "coefficient": "600000000", "constant": "70000000", "floor": "0",
    }
    assert "600,000,000 × p + 70,000,000" in rule["answer"]
    assert rule["answer"].count("?") == 1
    assert "35%" not in rule["answer"] and "280,000,000" not in rule["answer"]
    assert "allocations_exact_vnd" not in rule["facts"]

    assert scenario["facts"]["scenario"] == "hypothetical"
    assert scenario["facts"]["ownership_exact"] == "7/20"
    assert scenario["facts"]["shared_interest_exact_vnd"] == "420000000"
    assert scenario["facts"]["net_estate_exact_vnd"] == "560000000"
    assert scenario["facts"]["allocations_exact_vnd"] == {
        "Người con thứ 1": "280000000", "Người con thứ 2": "280000000",
    }
    assert scenario["facts"]["conservation_verified"]
    assert "\n\n| Người hưởng |" in scenario["answer"]
    assert all(r"\n" not in row["answer"] for row in rows.values())
    for step in range(1, 6):
        assert any(f"Bước {step}." in row["answer"] for row in rows.values())
    assert rule["as_of"] == date(2025, 1, 1)
    assert rule["as_of_until"] == date(2025, 12, 31)
    assert scenario["source_dates"]["BLDS2015_D651"] == ["2025-01-01"]
    assert "Điều 612" in facts["answer"] and "Điều 651" in rule["answer"]


@pytest.mark.parametrize(("literal", "ratio"), [
    ("37,5%", "3/8"), ("1/3", "1/3"), ("62.25%", "249/400"), ("15,75 phần trăm", "63/400"),
])
def test_changed_names_values_and_ratio_stay_exact(literal, ratio):
    text = CASE.replace("Đức", "Thúy An").replace("1,2 tỷ đồng", "101 đồng")
    text = text.replace("180 triệu đồng", "4 đồng").replace("40 triệu đồng", "2 đồng")
    text = text.replace("hai người con đều đã trưởng thành và có quyền hưởng",
                        "ba người con là Nga, Hà và Trí, đều có quyền hưởng").replace("35%", literal)
    rows = _solve(text)
    value = Fraction(ratio)
    expected = value * 101 + 2
    scenario = rows["Ý 3"]["facts"]
    assert scenario["deceased"] == "Thúy An"
    assert scenario["ownership_exact"] == ratio
    assert Fraction(scenario["net_estate_exact_vnd"]) == expected
    shares = {name: Fraction(raw) for name, raw in scenario["allocations_exact_vnd"].items()}
    assert shares == dict.fromkeys(("Nga", "Hà", "Trí"), expected / 3)
    assert sum(shares.values()) == expected


def test_fully_supplied_actual_share_is_solved_without_collapsing_hypothetical():
    text = CASE.replace(
        "Gia đình chưa tìm được giấy tờ xác định phần quyền sở hữu của từng người trên thửa đất. "
        "Người em gái trình bày hai chị em góp không đều và hồ sơ giải quyết tranh chấp vẫn đang được thu thập.",
        "Hồ sơ xác nhận bà Đức có 25% quyền đối với thửa đất.",
    )
    facts, actual, conditional = _solve(text).values()
    assert [row["status"] for row in (facts, actual, conditional)] == ["answer"] * 3
    assert facts["facts"]["ownership_exact"] == "1/4"
    assert actual["facts"]["scenario"] == "verified_input"
    assert actual["facts"]["net_estate_exact_vnd"] == "440000000"
    assert conditional["facts"]["scenario"] == "hypothetical"
    assert conditional["facts"]["net_estate_exact_vnd"] == "560000000"


@pytest.mark.parametrize("literal", ["125%", "-35%", "1/0"])
def test_invalid_hypothesis_never_releases_a_number(literal):
    result = _solve(CASE.replace("35%", literal))
    assert [row["status"] for row in result.values()] == ["answer", "clarification", "clarification"]
    assert result["Ý 3"]["facts"] is None


def test_a_share_belonging_to_the_other_holder_is_never_applied_to_the_decedent():
    text = CASE.replace("Nếu hồ sơ xác nhận bà Đức có 35%", "Nếu hồ sơ xác nhận em gái bà có 35%")
    result = _solve(text)
    assert result["Ý 1"]["status"] == "answer"
    assert result["Ý 3"]["status"] == "clarification"
    assert result["Ý 3"]["facts"] is None


def test_receipt_requires_a_stable_edition_through_the_undated_year():
    legal = DatedSources(changed=("BLDS2015_D651", date(2025, 12, 31)))
    result = _solve(legal=legal)
    assert result["Ý 1"]["status"] == "answer"
    assert all(result[label]["status"] == "clarification" for label in PARTS[1:])
    assert all(not result[label]["source_ids"] for label in PARTS[1:])
    assert not result["Ý 3"]["facts"]


@pytest.mark.parametrize("text", [
    CASE.replace("Ông bà ngoại đã mất từ trước.", "Mẹ bà vẫn còn sống."),
    CASE.replace("đề bài giả định không còn nghĩa vụ tài sản nào khác", "còn có khoản nợ chưa thống kê"),
    CASE.replace("hai người con đều đã trưởng thành và có quyền hưởng", "ba người con là Hà và Nga, đều có quyền hưởng"),
    CASE.replace("Chồng bà đã mất trước bà.", "Chồng bà vẫn còn sống."),
    CASE.replace("Người em gái trình bày", "Bà Đức còn có căn hộ riêng. Người em gái trình bày"),
    CASE.replace("Người em gái trình bày",
                 "Hồ sơ xác nhận bà Đức có 20% quyền đối với thửa đất. Người em gái trình bày"),
])
def test_conflicting_or_unsupported_facts_do_not_release_a_numeric_share(text):
    result = _solve(text)
    assert result is None or all(row["status"] == "clarification" and not row["facts"] for row in result.values())


def test_insolvency_does_not_create_a_negative_share():
    result = _solve(CASE.replace("1,2 tỷ đồng", "101 đồng").replace("180 triệu đồng", "1 đồng"))
    assert result["Ý 2"]["facts"]["per_heir_formula_exact_vnd"]["floor"] == "0"
    facts = result["Ý 3"]["facts"]
    assert facts["net_estate_exact_vnd"] == "0"
    assert facts["settlement_outstanding_exact_vnd"] == "799999273/20"
    assert all(Fraction(value) == 0 for value in facts["allocations_exact_vnd"].values())


def test_unrelated_exam_stays_with_normal_chat():
    assert solve_ownership_estate(None, DatedSources()) is None
    assert _solve("1) Xác định vai trò của di chúc.\n2) Giải thích Điều 651 BLDS.") is None


def test_verified_candidate_cites_the_effective_civil_code():
    path = os.getenv("VLA_V31_ESTATE_LEGAL_DB")
    digest = os.getenv("VLA_V31_ESTATE_LEGAL_SHA256")
    if not (path and digest):
        pytest.skip("Requires the pinned dated legal corpus")
    legal = LegalCorpus(Path(path), expected_sha256=digest)
    result = _solve(legal=legal)
    assert [row["status"] for row in result.values()] == ["answer", "clarification", "answer"]
    assert set(result["Ý 3"]["source_ids"]) == {
        f"BLDS2015_D{article}" for article in (611, 612, 613, 615, 650, 651, 658)
    }
