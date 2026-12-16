
"""Exact arithmetic, dated evidence and conservative fallback for two estates."""
from datetime import date
import os
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.exam_plan import plan_exam
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from research.v3.unified.legal_corpus import LegalCorpus

from VietLawAssist_Cloud_V2.backend.exam_succession import solve_successive_estates as solve


CASE = (
    "Tháng 4/2024, chị Lan mất tại Huế và không để lại di chúc. Trước khi mất, chị và anh Phúc "
    "cùng đứng tên một căn hộ trị giá 1,8 tỷ đồng, mỗi người sở hữu một nửa. "
    "Lan có 270 triệu đồng được mẹ tặng cho riêng. Cha mẹ của Lan đều mất trước chị. "
    "Lan còn chồng là Phúc và hai con là Hạ và Khoa. Chi phí mai táng của Lan là 45 triệu đồng, "
    "đã thanh toán từ phần tiền riêng của Lan. Ngoài các khoản được nêu, đề giả định hai người không "
    "có tài sản và nghĩa vụ khác.\n\nTháng 9/2025, Phúc mất, không để lại di chúc và trước đó chưa "
    "nhận tiền từ việc chia di sản của Lan. Cha mẹ của Phúc đều mất trước anh. Phúc không tái hôn, "
    "ngoài Hạ và Khoa không có người con nào khác. Căn hộ được định giá theo cùng mức ở cả hai thời điểm. "
    "Không có ai từ chối, bị truất hoặc không có quyền hưởng.\n\n"
    "1) Xác định di sản và phần hưởng của từng người ở thời điểm Lan mất.\n"
    "2) Xác định di sản và phần hưởng của từng người ở thời điểm Phúc mất. Chỉ ra khoản nào "
    "đã được tính ở lần mở thừa kế thứ nhất và cách tránh tính hai lần.\n"
    "3) Lập bảng đối chiếu tổng tài sản mỗi người con nhận sau cả hai lần."
)


class DatedSources:
    checked_through = date(2026, 12, 14)

    def __init__(self, missing=None, changed=None):
        self.missing = missing
        self.changed = changed
        self.calls = []

    def lookup(self, key, day):
        self.calls.append((key, day))
        if (key, day) == self.missing:
            return None
        start = day.isoformat() if (key, day) == self.changed else "2017-01-01"
        return {"edition_id": f"{key}@{start}", "valid_from": start, "valid_until_exclusive": None}

    def get_article(self, key, day):
        return RetrievedDoc(
            doc_id=key, doc_type="article", title=key, content="Một điều luật thử nghiệm.",
            law_code="BLDS2015", article_number=int(key.split("_D")[1]), effective_date="2017-01-01",
            is_active=True, verification_status="verified_official", verification_source="https://vbpl.vn/fixture",
        )


def _states(rows):
    return [row["status"] for row in rows.values()]


def test_two_openings_preserve_value_and_dates():
    legal = DatedSources()
    rows = solve(plan_exam(CASE), legal)
    assert list(rows) == ["Ý 1", "Ý 2", "Ý 3"]
    first, second, summary = rows.values()
    assert _states(rows) == ["answer"] * 3
    assert first["as_of"] == date(2024, 4, 1)
    assert first["facts"]["opening_until"] == "2024-04-30"
    assert second["as_of"] == date(2025, 9, 1)
    assert first["facts"]["net_estate_exact_vnd"] == "1125000000"
    assert first["facts"]["allocations_exact_vnd"] == {name: "375000000" for name in ("Hạ", "Khoa", "Phúc")}
    assert second["facts"]["net_estate_exact_vnd"] == "1275000000"
    assert second["facts"]["carried_entitlement_exact_vnd"] == "375000000"
    assert second["facts"]["allocations_exact_vnd"] == {name: "637500000" for name in ("Hạ", "Khoa")}
    assert summary["facts"]["totals_exact_vnd"] == {name: "1012500000" for name in ("Hạ", "Khoa")}
    assert summary["facts"]["conservation_verified"]
    assert ("BLDS2015_D614", date(2024, 4, 30)) in legal.calls
    assert all("Điều 614" in row["answer"] for row in (first, second))
    assert all("BLDS2015_D614" in row["source_ids"] for row in (first, second))
    assert second["source_dates"]["BLDS2015_D614"] == ["2024-04-01"]
    assert second["source_dates"]["BLDS2015_D651"] == ["2025-09-01"]
    assert summary["source_dates"]["BLDS2015_D651"] == ["2024-04-01", "2025-09-01"]
    for step in range(1, 6):
        assert any(f"Bước {step}." in row["answer"] for row in rows.values())


def test_mutated_fixture_keeps_fractional_vnd_without_early_rounding():
    question = CASE.replace("1,8 tỷ đồng", "101 đồng").replace("270 triệu đồng", "4 đồng").replace("45 triệu đồng", "2 đồng")
    question = question.replace("Lan", "Mai").replace("Phúc", "Long").replace("Hạ", "Tú").replace("Khoa", "Bình")
    rows = solve(plan_exam(question), DatedSources())
    assert rows["Ý 1"]["facts"]["net_estate_exact_vnd"] == "105/2"
    assert rows["Ý 2"]["facts"]["carried_entitlement_exact_vnd"] == "35/2"
    assert rows["Ý 2"]["facts"]["net_estate_exact_vnd"] == "68"
    assert rows["Ý 3"]["facts"]["totals_exact_vnd"] == {"Tú": "103/2", "Bình": "103/2"}


@pytest.mark.parametrize("mutant, first_status", [
    (CASE.replace("Tháng 9/2025", "Tháng 4/2024"), "clarification"),
    (CASE.replace("mỗi người sở hữu một nửa", "phần của Lan là 35%"), "clarification"),
    (CASE.replace("Lan có 270 triệu đồng được mẹ tặng cho riêng.", "Lan có thêm tiền gửi 270 triệu đồng."), "clarification"),
    (CASE.replace("Ngoài các khoản được nêu, đề giả định hai người không có tài sản và nghĩa vụ khác.", ""), "clarification"),
    (CASE.replace("Phúc không tái hôn", "Phúc tái hôn với bà An"), "answer"),
    (CASE.replace("Căn hộ được định giá theo cùng mức ở cả hai thời điểm.", ""), "answer"),
    (CASE.replace("chưa nhận tiền từ việc chia di sản của Lan", "đã tiêu hết phần hưởng từ Lan"), "answer"),
    (CASE.replace("ngoài Hạ và Khoa không có người con nào khác", "ngoài Hạ và Tâm không có người con nào khác"), "answer"),
    (CASE.replace("Cha mẹ của Phúc đều mất trước anh", "Cha mẹ của Phúc đều mất trước chị"), "answer"),
    (CASE.replace("ngoài Hạ và Khoa không có người con nào khác", "chỉ có ba con là Hạ và Khoa"), "answer"),
], ids=["overlap", "unknown-ownership", "unknown-asset", "open-finances", "remarriage",
        "unverified-valuation", "disposed-share", "disputed-roster",
        "parents-relative-to-wrong-person", "inconsistent-child-count"])
def test_insufficient_or_mismatched_facts_never_release_second_estate(mutant, first_status):
    rows = solve(plan_exam(mutant), DatedSources())
    assert _states(rows) == [first_status, "clarification", "clarification"]
    assert rows["Ý 2"]["facts"] is None and rows["Ý 3"]["facts"] is None


def test_dated_evidence_is_checked_for_each_opening_and_interval():
    unavailable = DatedSources(missing=("BLDS2015_D651", date(2025, 9, 1)))
    assert _states(solve(plan_exam(CASE), unavailable)) == ["answer", "clarification", "clarification"]
    amended = DatedSources(changed=("BLDS2015_D614", date(2024, 4, 30)))
    assert _states(solve(plan_exam(CASE), amended)) == ["clarification"] * 3
    assert _states(solve(plan_exam(CASE), None)) == ["clarification"] * 3


def test_debts_are_capped_and_paid_after_reasonable_funeral_expenses():
    question = CASE.replace("1,8 tỷ đồng", "100 đồng").replace("270 triệu đồng", "100 đồng")
    question = question.replace("45 triệu đồng", "75 đồng").replace(
        "Cha mẹ của Lan", "Lan còn nợ riêng 100 đồng. Cha mẹ của Lan",
    )
    first, second, summary = solve(plan_exam(question), DatedSources()).values()
    assert first["facts"]["net_estate_exact_vnd"] == "0"
    assert first["facts"]["settlement_paid_vnd"] == {"funeral": "75", "separate_debt": "75"}
    assert first["facts"]["settlement_outstanding_vnd"] == {"funeral": "0", "separate_debt": "25"}
    assert "150 − 75 − 75 = 0 đồng" in first["answer"]
    assert second["facts"]["carried_entitlement_exact_vnd"] == "0"
    assert summary["facts"]["totals_exact_vnd"] == {"Hạ": "25", "Khoa": "25"}


def test_unmatched_context_is_left_to_normal_chat():
    exam = plan_exam(
        "Câu 1: Giải thích hàng thừa kế theo pháp luật.\n"
        "Câu 2: Tính số người được chia di sản khi có di chúc."
    )
    assert solve(exam, DatedSources()) is None
    assert solve(None, DatedSources()) is None


def test_successions_use_verified_legal_candidate():
    path = os.getenv("VLA_V31_ESTATE_LEGAL_DB")
    sha = os.getenv("VLA_V31_ESTATE_LEGAL_SHA256")
    if not (path and sha):
        pytest.skip("Requires the pinned dated corpus")
    rows = solve(plan_exam(CASE), LegalCorpus(Path(path), expected_sha256=sha))
    assert _states(rows) == ["answer"] * 3



def test_second_opening_can_cross_the_review_date_but_requires_an_active_edition():
    text = CASE.replace("Tháng 9/2025", "Tháng 1/2027")
    opening = date(2027, 1, 1)
    rows = solve(plan_exam(text), DatedSources())
    assert _states(rows) == ["answer"] * 3
    assert rows["Ý 2"]["as_of"] == opening
    assert rows["Ý 3"]["facts"]["totals_exact_vnd"] == {"Hạ": "1012500000", "Khoa": "1012500000"}

    no_active_edition = DatedSources(missing=("BLDS2015_D651", opening))
    rows = solve(plan_exam(text), no_active_edition)
    assert _states(rows) == ["answer", "clarification", "clarification"]


def test_edition_change_in_month_after_review_needs_precise_opening():
    text = CASE.replace("Tháng 9/2025", "Tháng 1/2027")
    amended = DatedSources(changed=("BLDS2015_D651", date(2027, 1, 31)))
    rows = solve(plan_exam(text), amended)
    assert _states(rows) == ["answer", "clarification", "clarification"]
    assert ("BLDS2015_D651", date(2027, 1, 31)) in amended.calls

@pytest.mark.parametrize(("name", "question_name"), [
    ("Tùng", "Tùng"),
    ("Từng", "Từng"),
    ("Từng", "từng"),
    ("Tùng", "Tu\u0300ng"),
])
def test_vietnamese_name_is_distinct_from_quantifier(name, question_name):
    question = CASE.replace("Phúc", name)
    question = question.replace(f"ở thời điểm {name} mất", f"ở thời điểm {question_name} mất")
    rows = solve(plan_exam(question), DatedSources())
    assert rows is not None
    assert _states(rows) == ["answer"] * 3
    assert rows["Ý 1"]["facts"]["allocations_exact_vnd"][name] == "375000000"
    assert rows["Ý 2"]["facts"]["carried_entitlement_exact_vnd"] == "375000000"
    assert rows["Ý 3"]["facts"]["totals_exact_vnd"] == {"Hạ": "1012500000", "Khoa": "1012500000"}
