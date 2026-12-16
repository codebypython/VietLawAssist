"""Public development examples for isolating inheritance alternatives."""

import json
import re

import pytest

from VietLawAssist_Cloud_V2.backend.exam_estate import solve_estate_exam


FACTS = (
    "Ông A và bà B kết hôn hợp pháp năm 1995, có ba người con chung là C, D và E. "
    "C đã thành niên, có khả năng lao động và đã lập gia đình. D năm nay 16 tuổi. "
    "E kết hôn với H và có hai người con là M và N. Năm 2022, E qua đời do tai nạn giao thông.\n\n"
    "Trong thời kỳ hôn nhân, ông A và bà B tạo lập được một căn nhà trị giá 2,4 tỷ đồng. "
    "Năm 2020, ông A được cha mẹ tặng cho riêng 300 triệu đồng và không nhập khoản tiền này "
    "vào tài sản chung của vợ chồng.\n\n"
    "Tháng 3/2025, ông A qua đời. Trước khi chết, ông A lập di chúc hợp pháp để lại toàn bộ di sản "
    "của mình cho C. Biết rằng cha mẹ ông A đều đã chết trước ông A, ông A còn khoản nợ riêng "
    "240 triệu đồng và chi phí mai táng hợp lý là 60 triệu đồng. Tài sản chung được xác định mỗi "
    "người sở hữu một nửa. Không có người thừa kế nào từ chối hoặc bị tước quyền hưởng di sản."
)
QUESTION = (
    "\n\nHãy xác định và chia di sản thừa kế của ông A trong các trường hợp sau.\n\n"
    "**a)** Ông A để lại di chúc như trên.\n\n"
    "**b)** Giả sử ông A không để lại di chúc.\n\n"
    "**c)** Xác định tổng giá trị tài sản bà B có được sau khi chia thừa kế trong từng trường hợp. "
    "Giải thích và viện dẫn căn cứ pháp lý."
)


def test_side_chat_inheritance_uses_two_independent_scenarios():
    reply = solve_estate_exam(FACTS + QUESTION)
    assert reply["status"] == "solved", reply["answer"]
    json.dumps(reply, ensure_ascii=False)
    assert reply["facts"]["deceased"] == "A"
    assert reply["facts"]["opening"] == "2025-03"
    assert reply["numeric"]["net_estate_vnd"] == 1_200_000_000
    first, second = reply["numeric"]["scenarios"]
    assert (first["label"], first["kind"], second["label"], second["kind"]) == ("a", "will", "b", "intestate")
    assert first["allocations_vnd"] == {
        "B": 200_000_000, "C": 800_000_000, "D": 200_000_000, "M": 0, "N": 0, "H": 0,
    }
    assert second["allocations_vnd"] == {
        "B": 300_000_000, "C": 300_000_000, "D": 300_000_000, "M": 150_000_000,
        "N": 150_000_000, "H": 0,
    }
    assert first["property_totals_vnd"] == {"B": 1_400_000_000}
    assert second["property_totals_vnd"] == {"B": 1_500_000_000}
    for step in range(1, 6):
        assert reply["answer"].count(f"Bước {step}.") == 2
    assert all(source in reply["required_sources"] for source in (
        "BLDS2015:611", "BLDS2015:612", "BLDS2015:615", "BLDS2015:644", "BLDS2015:650",
        "BLDS2015:651", "BLDS2015:652", "BLDS2015:658", "HNGD2014:33", "HNGD2014:43", "HNGD2014:66",
    ))


def test_reordered_facts_and_scenarios_use_new_values():
    names = {"A": "Hùng", "B": "Mai", "C": "Yến", "D": "Trúc", "E": "Ninh", "H": "Nam", "M": "Tiến", "N": "Hòa"}
    first, second, third = FACTS.split("\n\n")
    query = "\n\n".join((third, first, second)) + QUESTION.replace(
        "**a)** Ông A để lại di chúc như trên.\n\n**b)** Giả sử ông A không để lại di chúc.",
        "b) Giả sử ông A không lập di chúc.\n\na) Ông A để lại di chúc như trên.",
    )
    query = re.sub(r"\b[A-Z]\b", lambda m: names[m[0]], query)
    query = query.replace("2,4 tỷ", "3,0 tỷ").replace("năm nay 16 tuổi", "đã 20 tuổi và có khả năng lao động")
    reply = solve_estate_exam(query)
    assert reply["status"] == "solved", reply["answer"]
    assert reply["numeric"]["net_estate_vnd"] == 1_500_000_000
    b, a = reply["numeric"]["scenarios"]
    assert [b["label"], a["label"]] == ["b", "a"]
    assert b["allocations_vnd"]["Tiến"] == 187_500_000
    assert a["allocations_vnd"]["Trúc"] == 0
    assert a["property_totals_vnd"] == {"Mai": 1_750_000_000}
    assert b["property_totals_vnd"] == {"Mai": 1_875_000_000}


def test_course_rubric_requires_intermediate_total_and_personal_grounds():
    reply = solve_estate_exam(FACTS + QUESTION)
    answer = reply["answer"]
    assert "1,200,000,000 + 300,000,000 = 1,500,000,000 đồng" in answer
    assert "1,500,000,000 − 60,000,000 − 240,000,000 = 1,200,000,000 đồng" in answer
    assert "Cha và mẹ của A đều đã chết trước A" in answer
    assert "B là vợ của A" in answer
    assert "D là con chưa thành niên của A (16 tuổi theo đề)" in answer
    assert "khoản 1 Điều 21 BLDS 2015" in answer
    assert "1,200,000,000 − 200,000,000 − 200,000,000 = 800,000,000 đồng" in answer
    assert "M và N không thuộc diện hưởng phần bắt buộc theo Điều 644 BLDS 2015" in answer
    assert "Không có di chúc — toàn bộ di sản" in answer
    assert "E chết trước A năm 2022" in answer
    assert "nếu đều đủ điều kiện tại thời điểm mở thừa kế" in answer
    assert "trước hoặc cùng thời điểm" not in answer


def test_dates_and_historical_law_are_not_inferred_from_the_death_date():
    reply = solve_estate_exam(FACTS + QUESTION)
    answer = reply["answer"]
    assert "tháng 3/2025" in answer and "chưa nêu ngày cụ thể" in answer
    assert "khoản 1 Điều 643 BLDS 2015" in answer
    assert "01/01/2017" in answer and "Điều 688 BLDS 2015" in answer
    assert "kết hôn năm 1995" in answer and "chuyển tiếp" in answer
    assert "không xác lập lại chế độ tài sản" in answer
    assert "Theo Điều 33 và khoản 2 Điều 66" not in answer
    assert {"BLDS2015:21", "BLDS2015:643", "BLDS2015:688", "BLDS2015:689"} <= set(reply["required_sources"])
    modern = solve_estate_exam((FACTS + QUESTION).replace("năm 1995", "năm 2016"))
    assert "kết hôn năm 1995" not in modern["answer"]
    assert "Theo Điều 33 Luật Hôn nhân và gia đình 2014" in modern["answer"]
    assert modern["numeric"]["net_estate_vnd"] == reply["numeric"]["net_estate_vnd"]


@pytest.mark.parametrize(("before", "after", "message"), [
    ("Năm 2022, E qua đời", "Năm 2025, E qua đời", "E"),
    ("Năm 2022, E qua đời", "Năm 2026, E qua đời", "E"),
    ("D năm nay 16 tuổi", "D đã thành niên", "khả năng lao động"),
    ("ông A còn khoản nợ riêng 240 triệu đồng", "ông A còn khoản nợ riêng chưa rõ số tiền", "nợ riêng"),
    ("mỗi người sở hữu một nửa", "ông A sở hữu 60%", "sở hữu"),
    ("không để lại di chúc.", "không để lại di chúc và có nợ riêng 900 triệu đồng.", "giả thiết"),
    ("Tháng 3/2025, ông A qua đời", "Tháng 3/2016, ông A qua đời", "2017"),
])
def test_incomplete_or_unsupported_evidence_gets_focused_clarification(before, after, message):
    reply = solve_estate_exam((FACTS + QUESTION).replace(before, after))
    assert reply["status"] == "clarify"
    assert reply["numeric"] == {}
    assert message.casefold() in reply["answer"].casefold()


def test_leaves_unmatched_requests_for_normal_routing():
    assert solve_estate_exam(FACTS) is None
    assert solve_estate_exam("a) Quy phạm pháp luật là gì?\nb) Không lập di chúc có bị xử phạt không?") is None
    unrelated_c = "c) Phân tích yếu tố cấu thành vi phạm pháp luật."
    assert solve_estate_exam(FACTS + QUESTION.split("**c)**")[0] + unrelated_c) is None

def test_dates_after_names_and_full_heading():
    query = (FACTS + QUESTION).replace("Năm 2022, E qua đời", "E qua đời vào năm 2022")
    query = query.replace("Tháng 3/2025, ông A qua đời", "Ông A qua đời ngày 15/03/2025")
    reply = solve_estate_exam("### Câu 3 — 3 điểm\n\n" + query)
    assert reply["status"] == "solved", reply["answer"]
    assert reply["facts"]["opening"] == "2025-03-15"
    assert reply["facts"]["timeline"]["E"] == {"date": "2022", "relative_to_opening": "before"}
    assert "Những người được bù gồm B, D." in reply["answer"]


def test_work_incapacity_for_adult_changes_compulsory_share():
    reply = solve_estate_exam((FACTS + QUESTION).replace("năm nay 16 tuổi", "đã 19 tuổi và không còn khả năng lao động"))
    assert reply["status"] == "solved", reply["answer"]
    will = reply["numeric"]["scenarios"][0]
    assert will["allocations_exact_vnd"]["D"] == "200000000"


def test_declared_asset_overrides_and_alternate_will_cannot_use_shared_facts_unverified():
    reply = solve_estate_exam((FACTS + QUESTION).replace(
        "Ông A để lại di chúc như trên.", "Ông A để lại di chúc như trên. Nhưng D không còn sống."
    ))
    assert reply["status"] == "clarify", reply
    assert not reply["numeric"]

def test_surviving_spouse_debt_cannot_reduce_the_estate():
    query = (FACTS + QUESTION).replace("ông A còn khoản nợ riêng", "bà B còn khoản nợ riêng")
    reply = solve_estate_exam(query)
    assert reply["status"] == "solved", reply["answer"]
    assert reply["facts"]["components_vnd"]["separate_debt"] == 0
    assert reply["numeric"]["net_estate_vnd"] == 1_440_000_000


def test_unclassified_asset_with_value_triggers_a_question():
    query = FACTS.replace(
        "Năm 2020,", "Ông A còn một mảnh đất đứng tên mình trị giá 200 triệu đồng. Năm 2020,"
    ) + QUESTION
    reply = solve_estate_exam(query)
    assert reply["status"] == "clarify"
    assert "trị giá 200 triệu" in reply["answer"]


def test_total_does_not_drop_survivors_personal_asset():
    query = (FACTS + QUESTION).replace("ông A được cha mẹ tặng cho riêng", "bà B được cha mẹ tặng cho riêng")
    reply = solve_estate_exam(query)
    assert reply["status"] == "solved", reply["answer"]
    assert reply["numeric"]["net_estate_vnd"] == 900_000_000
    will, no_will = reply["numeric"]["scenarios"]
    assert will["property_totals_vnd"] == {"B": 1_650_000_000}
    assert no_will["property_totals_vnd"] == {"B": 1_725_000_000}


def test_surviving_adult_child_receives_directly_and_children_do_not_represent():
    query = (FACTS + QUESTION).replace(
        "Năm 2022, E qua đời do tai nạn giao thông.",
        "Tại thời điểm mở thừa kế, E còn sống. E đã thành niên và có khả năng lao động.",
    )
    reply = solve_estate_exam(query)
    assert reply["status"] == "solved", reply["answer"]
    will, no_will = reply["numeric"]["scenarios"]
    assert will["allocations_vnd"]["E"] == 0
    assert no_will["allocations_vnd"]["E"] == 300_000_000
    assert no_will["allocations_vnd"].get("M", 0) == 0
    assert no_will["allocations_vnd"].get("N", 0) == 0


def test_whole_dong_allocations_respect_compulsory_fractional_floor():
    query = (FACTS + QUESTION).replace("2,4 tỷ", "3,6 tỷ").replace("300 triệu", "420 triệu")
    query = query.replace("240 triệu", "135 triệu").replace("60 triệu", "85 triệu")
    reply = solve_estate_exam(query)
    assert reply["status"] == "solved", reply["answer"]
    will, intestate = reply["numeric"]["scenarios"]
    awards = will["allocations_vnd"]
    assert sum(awards.values()) == 2_000_000_000
    assert awards["B"] == awards["D"] == 333_333_334
    assert awards["C"] == 1_333_333_332
    assert will["allocations_exact_vnd"]["B"] == will["allocations_exact_vnd"]["D"] == "1000000000/3"
    assert "| B | 1/6 | 1000000000/3 | 333,333,334 |" in reply["answer"]
    assert intestate["allocations_vnd"]["B"] == 500_000_000


def test_exposes_only_exact_awards_when_protected_floors_exceed_whole_dong_estate():
    from VietLawAssist_Cloud_V2.backend.exam_estate import Alternative, _case_output
    from VietLawAssist_Cloud_V2.contracts.solver_models import HeirNode, HeirRelation, InheritanceCaseState
    from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance

    state = InheritanceCaseState(
        deceased_name="A", stated_net_estate_vnd=1, has_valid_will=True,
        heirs=[
            HeirNode(id="B", name="B", relation=HeirRelation.SPOUSE),
            HeirNode(id="C", name="C", relation=HeirRelation.CHILD, will_share_fraction="1"),
            HeirNode(id="D", name="D", relation=HeirRelation.CHILD, is_minor=True),
        ],
    )
    data = {"case_state": state.model_dump(mode="json"),
            "v2_result": solve_inheritance(state).model_dump(mode="json")}
    summary, answer = _case_output(
        Alternative(label="a", kind="will", clause="Có di chúc"), data, {},
        {"parents_predeceased": False, "timeline": {}, "no_exclusions": True},
    )

    assert summary["allocations_vnd"] is None
    assert summary["allocations_exact_vnd"] == {"B": "2/9", "C": "5/9", "D": "2/9"}
    assert "Phân bổ làm tròn" not in answer
    assert "| B | 2/9 | 2/9 |" in answer
    assert "mức tối thiểu" in summary["arithmetic_steps"][-1]
