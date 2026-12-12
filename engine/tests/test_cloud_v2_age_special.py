"""A person's stated age, stage of offence and historically scoped sentence limits."""
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    db = tmp_path_factory.mktemp("youth") / "law.db"
    build_vietlaw_db(db)
    return db


def check(db, text):
    return resolve_symbolic_reply(ArchetypeMode.CRIMINAL_AGE, text, db_path=db)


def cap_case(age="vừa đủ 16 tuổi 2 tháng", when="10/07/2022"):
    return (f"Ngày {when}, T {age}, thực hiện tội trộm cắp tài sản theo khoản 2 Điều 173 BLHS, "
            "khung hình phạt từ 2 năm đến 7 năm tù. Xác định điều kiện tuổi và mức tù có thời hạn "
            "cao nhất theo Điều 101 BLHS ở thời điểm thực hiện hành vi.")


@pytest.mark.parametrize("age", ["đủ 16 tuổi 2 tháng", "vừa đủ 16 tuổi 2 tháng", "17 tuổi"])
def test_historical_cap_keeps_bracket_for_article_9(corpus, age):
    r = check(corpus, cap_case(age))
    assert r.source == "symbolic"
    assert r.anchor["severity_resolved"] == "SERIOUS"
    assert r.anchor["age_requirement_met"] is True
    assert r.anchor["sentence_cap_months"] == 63
    assert all(s in r.answer for s in ("3/4", "84 tháng", "63 tháng", "khoản 1 Điều 101"))


@pytest.mark.parametrize("age", ["từ đủ 16 tuổi", "chưa đủ 16 tuổi", "dưới 16 tuổi",
                                 "đủ 16 tuổi trở lên", "ít nhất đủ 16 tuổi"])
def test_age_threshold_is_not_a_subject_age(corpus, age):
    assert check(corpus, cap_case(age)).source == "clarification"


def test_no_obsolete_cap_under_new_juvenile_law(corpus):
    r = check(corpus, cap_case(when="25/03/2026"))
    assert r.source == "clarification" and "63 tháng" not in r.answer


@pytest.mark.parametrize("offence,article,clause,eligible", [
    ("cướp tài sản", 168, 1, True),
    ("trộm cắp tài sản", 173, 3, False),
    ("cố ý gây thương tích", 134, 3, False),
])
def test_preparation_is_not_a_completed_offence(corpus, offence, article, clause, eligible):
    text = (f"Ngày 05/09/2022, người 15 tuổi 3 tháng chuẩn bị phạm tội {offence} "
            f"theo khoản {clause} Điều {article} BLHS. Hãy xét trách nhiệm hình sự ở giai đoạn chuẩn bị.")
    r = check(corpus, text)
    assert r.source == "symbolic"
    assert r.anchor["age_requirement_met"] is eligible
    assert r.anchor["stage"] == "preparation"
    assert "khoản 3 Điều 14" in r.answer and "15 tuổi 3 tháng" in r.answer
    assert ("không phải chịu" in r.answer) is (not eligible)
    assert "tội dự định" in r.answer.lower()


@pytest.mark.parametrize("n,k,text", [
    (101, 1, cap_case()),
    (14, 3, "Ngày 12/06/2022, người 15 tuổi chuẩn bị phạm tội cướp tài sản theo khoản 1 Điều 168 BLHS."),
])
def test_missing_source_never_certifies_special_rule(tmp_path, n, k, text):
    db = tmp_path / "missing.db"
    build_vietlaw_db(db)
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM article_clauses WHERE clause_id=?", (f"BLHS2015_D{n}_K{k}",))
    assert check(db, text).source == "clarification"


def test_negative_stage_is_not_preparation(corpus):
    r = check(corpus, "Ngày 17/05/2023, người 15 tuổi đã phạm tội trộm cắp tài sản theo khoản 3 "
              "Điều 173 BLHS. Đây không phải là chuẩn bị phạm tội.")
    assert r.anchor["age_requirement_met"] is True
    assert "khoản 3 Điều 14" not in r.answer


def test_penalty_limit_preserves_months_without_float_noise(corpus):
    r = check(corpus, cap_case())
    assert "16 tuổi 2 tháng" in r.answer and "16.166" not in r.answer
    assert "khoản 2 Điều 173" in r.answer and "7 năm" in r.answer
    assert "chuyển tiếp" in r.answer


@pytest.mark.parametrize("when", ["năm 2025", "tháng 7/2025", "năm 2026"])
def test_article_101_not_applied_to_a_retroactivity_question(corpus, when):
    r = check(corpus, cap_case() + f" Vụ việc đang xét xử {when}.")
    assert r.source == "clarification"


def test_stage_and_age_are_not_conflated_with_the_offence_catalog(corpus):
    q = ("Ngày 28/03/2023, A 17 tuổi đã chuẩn bị phạm tội trộm cắp tài sản theo khoản 2 Điều 173 BLHS. "
         "Xác định trách nhiệm hình sự trong giai đoạn chuẩn bị.")
    r = check(corpus, q)
    assert "khoản 2 Điều 14" in r.answer
    assert r.anchor["age_requirement_met"] is True
    assert r.anchor["preparation_punishable"] is False
    assert "không phải chịu" in r.answer


def test_article_101_limit_not_used_for_a_2025_offence(corpus):
    r = check(corpus, cap_case(when="12/03/2025"))
    assert r.source == "clarification" and "63 tháng" not in r.answer


@pytest.mark.parametrize("facts,settled", [
    ("Các điều kiện còn lại đều thỏa mãn.", True),
    ("Đủ các yếu tố cấu thành tội phạm.", True),
    ("Đề giả định các điều kiện khác đều đủ.", True),
    ("Chưa đủ các yếu tố cấu thành tội phạm.", False),
    ("Không thể khẳng định đủ các yếu tố cấu thành tội phạm.", False),
    ("", False),
])
def test_explicitly_stipulated_other_elements(corpus, facts, settled):
    r = check(corpus, cap_case() + " " + facts)
    assert r.source == "symbolic"
    assert ("phải chịu trách nhiệm hình sự về tội đã xác định" in r.answer) is settled
    assert ("Cần xét riêng ngoại lệ" in r.answer) is (not settled)
    assert "khoản 1 Điều 12" in r.answer
    assert r.anchor["sentence_cap_months"] == 63
