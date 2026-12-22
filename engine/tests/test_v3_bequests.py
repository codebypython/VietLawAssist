"""Closed estate, two independent bequests, and an inline lapsed institution."""
import pytest
from engine.tests.test_cloud_v2_estate_organization import solve, distribution
from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import IncompleteLegalFacts
from VietLawAssist_Cloud_V2.backend.question_understanding import understand

SCENARIO = (
    "Bà Lam mất năm 2022 có di sản ròng 780 triệu đồng. "
    "Di chúc hợp pháp dành 240 triệu cho bạn Sen và 540 triệu cho một tổ chức đã giải thể trước khi bà mất. "
    "Hàng thừa kế thứ nhất chỉ có ba con Lý, Huân và Trúc đều đã thành niên, có khả năng lao động, "
    "đủ điều kiện hưởng. Tính phần mỗi người."
)


def test_separable_bequests_keep_unstated_conditions_visible():
    response = solve(SCENARIO)
    answer, shares = distribution(response)
    assert shares == {"Tổ chức": 0, "Sen": 240_000_000, "Lý": 180_000_000,
                      "Huân": 180_000_000, "Trúc": 180_000_000}
    assert "giả định" in answer.lower() and "thay thế" in answer and "còn sống" in answer
    assert "tài sản riêng" not in answer
    assert "Điều 643" in answer and "Điều 644" in answer
    assert response[1]["assumptions"]


@pytest.mark.parametrize(("old", "new"), [
    ("ba con", "hai con"), ("đã thành niên", "chưa thành niên"),
    ("540 triệu", "300 triệu"), ("2022", "2015"), ("trước khi", "sau khi"),
    ("Tính phần", "Người lập di chúc đã chỉ định một tổ chức thay thế. Tính phần"),
    ("Tính phần", "Sen đã từ chối nhận phần mình. Tính phần"),
    ("Huân", "Lý"), ("Sen", "Huân"),
])
def test_no_closed_form_with_extra_or_inconsistent_facts(old, new):
    with pytest.raises(IncompleteLegalFacts):
        solve(SCENARIO.replace(old, new))


def test_two_bequests_go_to_the_writer_before_verified_fallback(server):
    client, worker = server
    reply = client.post("/api/v1/chat", json=body(SCENARIO)).json()
    assert worker.calls and reply["telemetry"]["model_attempted"]
    assert reply["telemetry"]["model_fallback"] and reply["symbolic_anchor"]
    assert "giả định" in reply["answer"].lower()


def test_quoted_norm_annex_is_a_question_about_the_parts_of_a_rule():
    question = "Điều 7 giả định ghi “Người đáp ứng Phụ lục B được nộp hồ sơ.” Phụ lục thuộc bộ phận nào?"
    assert understand(question, "AUTO").mode.value == "QPPL_STRUCTURE"
