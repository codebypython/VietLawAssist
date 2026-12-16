"""Exact protection and conditional sources of funds in a partial will."""
from datetime import date, timedelta
from fractions import Fraction
import json
import os
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.exam_plan import plan_exam
from VietLawAssist_Cloud_V2.backend.exam_partial_will import solve_partial_will as solve
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from research.v3.unified.legal_corpus import LegalCorpus


DATA = Path(__file__).resolve().parents[2] / "research/v3/unified/exam_dev_data"
DAY = date(2025, 8, 20)
M = 1_000_000


def question(variant=False):
    folder = Path(os.environ.get("VLA_PARTIAL_WILL_DEV_PATH") or DATA)
    source = "variants.jsonl" if variant else "cases.jsonl"
    wanted = "v31-dev-estate-partial-gift" + ("-adult-daughter" if variant else "")
    return next(row["question"] for row in map(json.loads, (folder / source).read_text(encoding="utf8").splitlines())
                if row["id"] == wanted)


class DatedSources:
    checked_through = date(2026, 12, 14)

    def __init__(self, missing=None, changed=None):
        self.missing = missing
        self.changed = changed
        self.calls = []

    def lookup(self, key, day):
        self.calls.append((key, day))
        if key == self.missing:
            return None
        start = day.isoformat() if (key, day) == self.changed else "2017-01-01"
        return {"edition_id": f"{key}@{start}", "valid_from": start, "valid_until_exclusive": None}

    def get_article(self, key, day):
        return RetrievedDoc(
            doc_id=key, doc_type="article", title=key, content="Nội dung thử nghiệm.",
            law_code="BLDS2015", article_number=int(key.split("_D")[1]), effective_date="2017-01-01",
            is_active=True, verification_status="verified_official", verification_source="https://vbpl.vn/fixture",
        )


def _run(query=None, legal=None):
    return solve(plan_exam(query or question()), legal or DatedSources())


def _safe_tables(facts):
    assert facts["conservation_verified"]
    net = Fraction(facts["net_estate_exact_vnd"])
    for allocation in facts["checked_allocations_exact_vnd"].values():
        assert sum(map(Fraction, allocation.values())) == net
        assert all(Fraction(value) >= 0 for value in allocation.values())


def test_deceased_legatee_reverts_only_the_failed_gift():
    rows = _run()
    assert list(rows) == ["Ý a", "Ý b", "Ý c"]
    first, second, third = rows.values()
    assert {p["status"] for p in rows.values()} == {"answer"}
    assert {p["as_of"] for p in rows.values()} == {DAY}
    assert first["facts"]["unallocated_in_will_exact_vnd"] == str(752 * M)
    assert first["facts"]["lapsed_legacy_exact_vnd"] == str(150 * M)
    assert second["facts"]["actual_intestate_mass_exact_vnd"] == str(902 * M)
    assert Fraction(second["facts"]["full_statutory_share_exact_vnd"]) == Fraction(1352 * M, 3)
    assert Fraction(second["facts"]["actual_statutory_share_exact_vnd"]) == Fraction(902 * M, 3)
    assert Fraction(second["facts"]["protected_floor_exact_vnd"]) == Fraction(2704 * M, 9)
    assert second["facts"]["supplement_exact_vnd"] == {"Trúc": "0", "Vân": "0"}
    assert third["facts"]["lapsed_legacy_exact_vnd"] == "0"
    assert "Điều 643" in first["answer"] and "Điều 650" in first["answer"]
    assert "Điều 644" in second["answer"]
    for step in range(1, 6):
        assert f"Bước {step}." in third["answer"]
    for row in (second, third):
        _safe_tables(row["facts"])


def test_living_legatee_preserves_range_and_labels_the_proportional_example():
    *_, third = _run().values()
    facts = third["facts"]
    assert facts["actual_intestate_mass_exact_vnd"] == str(752 * M)
    assert {Fraction(v) for v in facts["supplement_exact_vnd"].values()} == {Fraction(448 * M, 9)}
    split = facts["sources_of_supplement"]
    assert split["status"] == "underdetermined"
    assert Fraction(split["first_reduction_upper_exact_vnd"]) == Fraction(896 * M, 9)
    assert split["first_reduction_lower_exact_vnd"] == "0"
    assert facts["allocations_exact_vnd"] is None
    table = facts["checked_allocations_exact_vnd"]["proportional_example"]
    assert Fraction(table["Phương"]) == 626 * M
    assert Fraction(table["Tân"]) == Fraction(1126 * M, 9)
    assert "minh họa" in third["answer"] and "x" in third["answer"]


def test_explicit_proportional_assumption_closes_the_table_only_in_that_part():
    query = question() + " Giả định các bên thống nhất phân bổ phần bù theo tỷ lệ các khoản trong di chúc."
    _, second, third = _run(query).values()
    assert second["facts"]["sources_of_supplement"]["status"] == "none_needed"
    assert third["facts"]["sources_of_supplement"]["status"] == "stipulated_proportion"
    assert third["facts"]["allocations_exact_vnd"]["Phương"] == str(626 * M)
    assert "theo giả thiết đề cho" in third["answer"].casefold()


def test_adult_child_changes_protected_heirs_and_total_but_not_statutory_roster():
    _, second, third = _run(question(variant=True)).values()
    assert second["facts"]["supplement_exact_vnd"] == {"Trúc": "0"}
    assert third["facts"]["actual_statutory_share_exact_vnd"] == str(Fraction(752 * M, 3))
    assert third["facts"]["supplement_exact_vnd"] == {"Trúc": str(Fraction(448 * M, 9))}
    assert third["facts"]["checked_allocations_exact_vnd"]["proportional_example"]["Vân"] == str(Fraction(752 * M, 3))
    _safe_tables(third["facts"])


def test_changed_names_amounts_and_life_status():
    query = question()
    for old, new in {"Bình": "Hiệp", "Trúc": "Hương", "Phương": "Tuấn", "Vân": "An",
                     "Tân": "Khoa", "1,4 tỷ": "1,8 tỷ", "680 triệu": "800 triệu",
                     "Khoa đã mất năm 2024 và không có người được chỉ định thay": "Khoa còn sống khi Hiệp qua đời",
                     "Giả sử Khoa còn sống khi Hiệp mất và nhận di sản": "Giả sử Khoa mất trước khi Hiệp qua đời"}.items():
        query = query.replace(old, new)
    _, second, third = _run(query).values()
    assert second["facts"]["net_estate_exact_vnd"] == str(1672 * M)
    assert second["facts"]["legatee_survived"]
    assert not third["facts"]["legatee_survived"]
    assert "Hiệp" in second["answer"] and "Hương" in third["facts"]["allocations_exact_vnd"]
    assert Fraction(third["facts"]["allocations_exact_vnd"]["Khoa"]) == 0
    _safe_tables(third["facts"])


@pytest.mark.parametrize("old,new", [
    ("có khả năng lao động, con gái", "con gái"),
    ("Tân đã mất năm 2024", "Tân đã mất năm 2025"),
    ("Không có nợ riêng", "Có nợ riêng 50 triệu đồng"),
    ("đúng 450 triệu đồng", "đúng 690 triệu đồng"),
])
def test_decisive_unknowns_do_not_get_a_verified_table(old, new):
    rows = _run(question().replace(old, new))
    assert rows is not None
    assert any(row["status"] == "clarification" for row in rows.values())
    assert rows["Ý b"]["facts"] is None


def test_unknown_surcharge_source_does_not_produce_a_verified_table():
    query = question() + " Trích hết phần bù từ người không thuộc di chúc."
    assert _run(query) is None


def test_reworded_demands_and_wrong_counterfactual_keep_main_calculation():
    query = question().replace("Xác định hiệu lực từng phần di chúc và phần tài sản phải chia",
                               "Phân tích hiệu lực các khoản di chúc và phần di sản được chia")
    query = query.replace("Tính suất theo pháp luật, phần bắt buộc và tổng trị giá tài sản mỗi người được nhận",
                          "Xác định suất thừa kế theo pháp luật, phần bắt buộc và phần hưởng của từng người")
    query = query.replace("Giả sử Tân còn sống khi Bình mất và nhận di sản",
                          "Giả sử Tân mất trước khi Bình qua đời")
    first, second, last = _run(query).values()
    assert [part["status"] for part in (first, second, last)] == ["answer", "answer", "clarification"]
    assert second["facts"]["allocations_exact_vnd"]["Tân"] == "0"
    assert last["facts"] is None


def test_missing_edition_is_rejected():
    missing = _run(legal=DatedSources(missing="BLDS2015_D643"))
    assert all(row["status"] == "clarification" and not row["source_ids"] for row in missing.values())


@pytest.mark.parametrize("days_after_review", [1, 30, 365])
def test_partial_will_uses_known_law_after_review_date(days_after_review):
    legal = DatedSources()
    day = legal.checked_through + timedelta(days=days_after_review)
    rows = _run(question().replace("20/8/2025", day.strftime("%d/%m/%Y")), legal)
    assert all(row["status"] == "answer" and row["as_of"] == day for row in rows.values())
    assert ("BLDS2015_D644", day) in legal.calls


def test_changed_edition_inside_uncertain_opening_rejects_calculation():
    partial_date = question().replace("ngày 20/8/2025", "tháng 8/2025")
    legal = DatedSources(changed=("BLDS2015_D644", date(2025, 8, 31)))
    rows = _run(partial_date, legal)
    assert all(row["status"] == "clarification" for row in rows.values())
    assert ("BLDS2015_D644", date(2025, 8, 31)) in legal.calls


def test_fixture_legal_corpus_has_all_rules_at_opening():
    path = os.environ.get("VLA_V31_ESTATE_LEGAL_DB")
    sha = os.environ.get("VLA_V31_ESTATE_LEGAL_SHA256")
    if not (path and sha):
        pytest.skip("requires the pinned dated corpus")
    legal = LegalCorpus(Path(path), expected_sha256=sha)
    rows = _run(legal=legal)
    assert all(row["status"] == "answer" for row in rows.values())
    for row in rows.values():
        assert row["source_dates"] == {key: [DAY.isoformat()] for key in row["source_ids"]}
    assert legal.lookup("BLDS2015_D643", DAY, clause="2", point="a")
    assert legal.lookup("BLDS2015_D650", DAY, clause="2", point="a")
    assert legal.lookup("BLDS2015_D650", DAY, clause="2", point="c")


@pytest.mark.parametrize("variant", [False, True])
def test_lapsed_gift_has_distinct_article_643_grounds(variant):
    first, second, third = _run(question(variant=variant)).values()
    for section in (first, second):
        assert "điểm a khoản 2 Điều 643" in section["answer"]
        assert "đoạn cuối khoản 2 Điều 643" in section["answer"]
        assert "khoản 4 Điều 643" not in section["answer"]
    assert "điểm c khoản 2 Điều 650" in first["answer"]
    assert first["facts"]["lapsed_legacy_exact_vnd"] == str(150 * M)
    assert second["facts"]["actual_intestate_mass_exact_vnd"] == str(902 * M)
    assert "đoạn cuối khoản 2 Điều 643" not in third["answer"]
