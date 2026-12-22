"""Multipart criminal-age arithmetic and dated statute checks."""

from datetime import date, timedelta
import json
import os
from pathlib import Path

import pytest

from research.v3.unified.legal_corpus import LegalCorpus
from VietLawAssist_Cloud_V2.backend.exam_age import solve_age_parts
from VietLawAssist_Cloud_V2.backend.exam_plan import plan_exam


_COMMON = (
    "Quý và Lâm thực hiện hành vi cấu thành tội cố ý gây thương tích thuộc khoản 2 Điều 134 BLHS. "
    "Quý sinh ngày 26/02/2010 và Lâm sinh ngày 25/02/2010. "
    "Hai người cùng thực hiện hành vi vào ngày 25/02/2026. "
    "Nhóm đề xuất xử phạt bốn năm tù. Khoản 7 Điều 134 BLHS nêu hình phạt bổ sung.\n"
    "a) Tính tuổi tròn và phân loại tội theo Điều 9.\n"
    "b) Áp dụng Điều 12 cho từng người để xét điều kiện tuổi TNHS.\n"
    "c) Nếu chuyển thời điểm thực hiện hành vi sang ngày 26/02/2026 thì đối chiếu kết luận."
)


@pytest.fixture(scope="module")
def legal():
    path = os.getenv("VLA_V31_ESTATE_LEGAL_DB")
    digest = os.getenv("VLA_V31_ESTATE_LEGAL_SHA256")
    if not (path and digest):
        pytest.skip("Requires a pinned dated V3 legal corpus")
    return LegalCorpus(Path(path), expected_sha256=digest)


def _run(text, legal):
    exam = plan_exam(text)
    assert exam
    return solve_age_parts(exam, legal)


def test_calculate_each_birthday_and_dated_principal_bracket(legal):
    rows = _run(_COMMON, legal)
    first, second, moved = (rows[key] for key in ("Ý a", "Ý b", "Ý c"))
    assert [r["status"] for r in rows.values()] == ["answer"] * 3
    assert [r["as_of"] for r in rows.values()] == [date(2026, 2, 25)] * 2 + [date(2026, 2, 26)]
    assert [r["age_years"] for r in first["facts"]["people"]] == [15, 16]
    assert all(r["offense_clause"] == 2 and r["maximum"] == "6 năm tù" and r["severity"] == "SERIOUS"
               for r in first["facts"]["people"])
    assert [r["meets_age_condition"] for r in second["facts"]["people"]] == [False, True]
    assert [r["age_years"] for r in moved["facts"]["people"]] == [16, 16]
    assert [r["meets_age_condition"] for r in moved["facts"]["people"]] == [True, True]
    assert "thay đổi" in moved["answer"] and "Khoản 7" not in first["answer"]
    assert {"BLHS2015_D9", "BLHS2015_D12", "BLHS2015_D134"} <= set(second["source_ids"])
    json.dumps(moved["facts"])


def test_date_change_resolves_and_cites_both_legal_editions(legal):
    original_day = date(2025, 12, 31)
    changed_day = date(2026, 1, 1)
    first, _, moved = _run(_question_at(original_day), legal).values()
    article = "BLHS2015_D134"
    original_edition = legal.get_article(article, original_day)
    changed_edition = legal.get_article(article, changed_day)
    assert original_edition.source_doc != changed_edition.source_doc
    assert original_edition.source_doc in first["answer"]
    assert changed_edition.source_doc in moved["answer"]
    assert "01/01/2026" in moved["answer"]
    assert set(moved["facts"]["dated_sources"][original_day.isoformat()]) == {
        "BLHS2015_D9", "BLHS2015_D12", article,
    }
    assert set(moved["facts"]["dated_sources"][changed_day.isoformat()]) == {
        "BLHS2015_D9", "BLHS2015_D12", article,
    }


def test_hypothetical_date_always_cites_its_published_bracket(legal):
    moved = _run(_COMMON, legal)["Ý c"]
    changed = moved["facts"]["people"]
    assert all(person["maximum"] == "6 năm tù" and person["severity"] == "SERIOUS" for person in changed)
    assert set(moved["facts"]["dated_sources"]["2026-02-26"]) == {
        "BLHS2015_D9", "BLHS2015_D12", "BLHS2015_D134",
    }


@pytest.mark.parametrize(("birth", "status", "ages"), [
    ("ngày 14/6/2011", "answer", [14, 14]),
    ("trong tháng 6/2011", "clarification", [14, 15]),
    ("trong tháng 5/2011", "answer", [15, 15]),
])
def test_missing_clause_and_partial_birth_protect_what_can_be_calculated(legal, birth, status, ages):
    query = (
        f"Hà sinh {birth} và thực hiện hành vi ngày 13/6/2026. "
        "Bản chép mất phần xác định khoản của Điều 134 BLHS. Mức phạt tù hai năm do nhóm thảo luận đề xuất.\n"
        "1) Tính tuổi tròn của Hà tại thời điểm xảy ra hành vi.\n"
        "2) Nêu dữ kiện pháp lý còn thiếu và giải thích tại sao mức hình phạt đề xuất không thay thế được.\n"
        "3) Trình bày cách tiếp tục nếu bổ sung căn cứ xác định chính xác khoản và mức cao nhất của khung. "
        "Chỉ ra thông tin nào cần đối chiếu thêm theo Điều 12."
    )
    first, second, third = _run(query, legal).values()
    assert first["status"] == status and first["facts"]["people"][0]["age_range"] == ages
    assert first["source_ids"] == []
    assert second["status"] == "clarification"
    assert third["status"] == "answer"
    assert "mức hình phạt đề xuất" in second["answer"].casefold()
    assert "khoản 2 Điều 12" in third["answer"] and "rất nghiêm trọng" in third["answer"]
    assert set(third["source_ids"]) == {"BLHS2015_D9", "BLHS2015_D12"}
    assert "Điều 134 thuộc danh mục khoản 2 Điều 12 BLHS" in third["answer"]
    assert "rất nghiêm trọng hoặc đặc biệt nghiêm trọng" in third["answer"]
    assert third["facts"]["people"][0]["offense_article"] == 134
    assert third["facts"]["people"][0]["in_article_12_catalogue"] is True
    assert third["facts"]["people"][0]["offense_clause"] is None
    assert third["facts"]["people"][0]["meets_age_condition"] is None


@pytest.mark.parametrize(("article", "listed"), [(123, True), (156, False)])
def test_procedural_followup_uses_the_dated_catalogue_for_other_articles(legal, article, listed):
    query = (
        "An sinh trong tháng 3/2011 và thực hiện hành vi ngày 15/3/2026. "
        f"Bản chép mất phần xác định khoản của Điều {article} BLHS.\n"
        "1) Tính tuổi tròn vào ngày xảy ra hành vi.\n"
        "2) Trình bày cách tiếp tục nếu bổ sung căn cứ xác định khoản và mức cao nhất của khung. "
        "Chỉ ra thông tin nào cần đối chiếu thêm theo Điều 12."
    )
    followup = _run(query, legal)["Ý 2"]
    assert followup["status"] == "answer"
    person = followup["facts"]["people"][0]
    assert person["offense_article"] == article
    assert person["in_article_12_catalogue"] is listed
    assert person["age_range"] == [14, 15]
    assert person["offense_clause"] is None
    assert person["meets_age_condition"] is None
    membership = "thuộc" if listed else "không thuộc"
    assert f"Điều {article} {membership} danh mục khoản 2 Điều 12 BLHS" in followup["answer"]


def test_person_specific_events_and_brackets_do_not_leak(legal):
    rows = _run(
        "An sinh ngày 01/4/2010, Bình sinh ngày 01/9/2010. "
        "An thực hiện hành vi ngày 01/4/2025, thuộc khoản 3 Điều 134 BLHS; "
        "Bình thực hiện hành vi ngày 30/8/2025, thuộc khoản 2 Điều 134 BLHS. "
        "Khoản 7 Điều 134 BLHS quy định hình phạt bổ sung.\n"
        "1) Tính tuổi tròn và mức cao nhất của khung hình phạt cho từng người.\n"
        "2) Áp dụng Điều 12 để xét điều kiện tuổi TNHS.",
        legal,
    )
    row = rows["Ý 2"]
    assert row["status"] == "answer"
    holders = row["facts"]["people"]
    assert [(p["name"], p["date"], p["age_years"], p["offense_clause"], p["meets_age_condition"])
            for p in holders] == [("An", "2025-04-01", 15, 3, True), ("Bình", "2025-08-30", 14, 2, False)]
    assert row["facts"]["dated_sources"]["2025-04-01"] == row["facts"]["dated_sources"]["2025-08-30"]


def test_known_age_survives_missing_legal_corpus():
    rows = _run(_COMMON, None)
    assert rows["Ý a"]["status"] == "clarification"
    assert [p["age_years"] for p in rows["Ý a"]["facts"]["people"]] == [15, 16]
    assert not rows["Ý b"]["source_ids"]
    assert all(p["meets_age_condition"] is None for p in rows["Ý b"]["facts"]["people"])


def _question_at(day):
    return _COMMON.replace("25/02/2026", day.strftime("%d/%m/%Y")).replace(
        "26/02/2026", (day + timedelta(days=1)).strftime("%d/%m/%Y")
    )


@pytest.mark.parametrize("days_after_review", [1, 30, 365])
def test_criminal_age_uses_open_edition_after_review_date(legal, days_after_review):
    day = legal.checked_through + timedelta(days=days_after_review)
    first, second, moved = _run(_question_at(day), legal).values()
    assert [r["status"] for r in (first, second, moved)] == ["answer"] * 3
    assert [r["as_of"] for r in (first, second, moved)] == [day, day, day + timedelta(days=1)]
    assert {"BLHS2015_D9", "BLHS2015_D134"} <= set(first["source_ids"])
    assert set(second["source_ids"]) == {"BLHS2015_D12"}
    assert [p["meets_age_condition"] for p in second["facts"]["people"]] == [True, True]


def test_unavailable_offence_clause_at_later_date_keeps_age_arithmetic(legal, monkeypatch):
    day = legal.checked_through + timedelta(days=30)
    lookup = legal.lookup

    def lookup_with_repeal(key, as_of, **kwargs):
        if as_of >= day and key == "BLHS2015_D134" and kwargs.get("clause") == "2":
            return None
        return lookup(key, as_of, **kwargs)

    monkeypatch.setattr(legal, "lookup", lookup_with_repeal)
    first, second, _ = _run(_question_at(day), legal).values()
    assert first["status"] == "clarification"
    assert all(p["age_years"] is not None and p["maximum"] is None for p in first["facts"]["people"])
    assert "BLHS2015_D134" not in first["source_ids"]
    assert second["status"] == "answer"
    assert set(second["source_ids"]) == {"BLHS2015_D12"}


def test_two_principal_options_never_reduce_to_first(legal):
    query = _COMMON.replace("khoản 2 Điều 134", "khoản 2 hoặc khoản 3 Điều 134")
    rows = _run(query, legal)
    assert rows["Ý a"]["status"] == "clarification"
    assert all(p["offense_clause"] is None for p in rows["Ý a"]["facts"]["people"])
    assert all(p["meets_age_condition"] is not False for p in rows["Ý b"]["facts"]["people"])


def test_case_is_skipped_when_changing_offense_and_date_was_not_requested(legal):
    query = _COMMON.replace(
        "sang ngày 26/02/2026 thì đối chiếu kết luận.",
        "sang ngày 26/02/2026 và đổi sang khoản 3 Điều 134 BLHS thì đối chiếu kết luận."
    )
    assert "Ý c" not in _run(query, legal)


def test_generic_two_people_is_not_bound_to_three_birth_records(legal):
    query = _COMMON.replace(
        "Hai người cùng thực hiện",
        "Hoa sinh ngày 01/01/2010. Hai người cùng thực hiện",
    )
    row = _run(query, legal)["Ý a"]
    assert row["status"] == "clarification"
    assert all(p["age_years"] is None for p in row["facts"]["people"])


def test_leap_day_uncertainty_does_not_invent_legal_birthday(legal):
    query = (
        "Hiền sinh ngày 29/02/2008, thực hiện hành vi ngày 28/02/2023 thuộc khoản 2 Điều 134 BLHS.\n"
        "1) Tính tuổi tròn vào ngày thực hiện hành vi.\n"
        "2) Xác định mức cao nhất của khung hình phạt và điều kiện tuổi theo Điều 12."
    )
    rows = _run(query, legal)
    assert rows["Ý 1"]["status"] == "clarification"
    assert rows["Ý 1"]["facts"]["people"][0]["age_range"] == [14, 15]


def test_limited_support_stays_out_of_single_part_and_other_topics(legal):
    raw = (
        "Câu 1. Hà sinh ngày 14/06/2011 và thực hiện hành vi ngày 13/06/2026.\n"
        "a) Tính tuổi tròn tại ngày xảy ra hành vi.\n"
        "b) Áp dụng Điều 12 BLHS để xét điều kiện tuổi TNHS.\n"
        "Câu 2. Phân biệt hai tội danh trong giải thích theo pháp luật."
    )
    assert set(_run(raw, legal)) == {"Câu 1a", "Câu 1b"}


def test_missing_or_conflicting_date_never_borrows_a_birth_date(legal):
    query = _COMMON.replace(
        "Hai người cùng thực hiện hành vi vào ngày 25/02/2026.",
        "Hai người thực hiện hành vi vào cuối tháng 2/2026."
    )
    rows = _run(query, legal)
    assert rows["Ý a"]["status"] == "clarification" and rows["Ý a"]["as_of"] is None
    assert all(p["age_years"] is None for p in rows["Ý a"]["facts"]["people"])
    assert "ngày thực hiện hành vi" in rows["Ý a"]["answer"]


def test_subpart_without_exact_birth_falls_back_to_existing_path(legal):
    assert _run("Câu 1: A 13 tuổi có phải chịu TNHS?\nCâu 2: Thế nào là pháp luật?", legal) is None
