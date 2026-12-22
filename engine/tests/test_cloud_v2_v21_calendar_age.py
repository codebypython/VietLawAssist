"""Calendar display must not round a child up across a statutory age threshold."""
import pytest
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_criminal_age_verification, _render_criminal_age
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("age") / "corpus.db"
    build_vietlaw_db(path)
    return path


@pytest.mark.parametrize("day,months,age,meets", [
    ("01/03/2025", 181, "15 tuổi 1 tháng", False),
    ("31/01/2026", 191, "15 tuổi 11 tháng 30 ngày", False),
    ("01/02/2026", 192, "16 tuổi", True),
    ("02/02/2026", 192, "16 tuổi 1 ngày", True),
])
@pytest.mark.parametrize("clause", ["khoản 1", "khoản 1 hoặc khoản 2"])
def test_exact_calendar_age_not_decimal_approximation(db, day, months, age, meets, clause):
    q = f"Lâm sinh ngày 01/02/2010. Ngày {day}, Lâm bị cho là phạm tội theo {clause} Điều 173 BLHS. Xét tuổi chịu TNHS."
    result = run_criminal_age_verification(query=q, db_path=db)
    text, anchor = _render_criminal_age(result)
    assert age in text and "15.0767" not in text and "15.9966" not in text
    assert result["age_months"] == months
    assert anchor["age_requirement_met"] is meets
