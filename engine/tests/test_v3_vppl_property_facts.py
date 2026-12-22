"""Keep explicit taking and return facts in VPPL drafts and repairs."""
from datetime import date

import pytest

from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue
from engine.tests.test_v3_chat import body, db, server  # noqa: F401


AS_OF = date(2026, 12, 14)
JACKET = (
    "Lan cầm nhầm chiếc áo khoác giống hệt của Mai vì tưởng đó là của mình. "
    "Khi phát hiện nhầm, Lan đã trả lại nguyên vẹn."
)
REQUEST = " Có đủ cấu thành tội trộm cắp không?"
FALSE_KNOWLEDGE = "Lý trí — Khi cầm, Lan đã biết rõ chiếc áo khoác mình lấy là của Mai."
FALSE_LOSS = "Hậu quả: Chiếc áo khoác của Mai bị mất."
RESTATEMENT = (
    "Khách quan — Sau khi biết nhầm, Lan trả lại chiếc áo khoác nguyên vẹn. "
    "Chủ quan — Lý trí: lúc cầm Lan tưởng là của mình. Ý chí: không có mục đích chiếm đoạt. "
    "Chủ thể là Lan. Khách thể liên quan đến quyền sở hữu tài sản. "
    "Với dữ kiện đã nêu, chưa đủ căn cứ kết luận tội trộm cắp."
)


@pytest.mark.parametrize(("claim", "warning"), [
    (FALSE_KNOWLEDGE, "thời điểm lấy"),
    ("Lý trí: Chủ thể nhận thức được rằng chiếc áo khoác mình lấy là của người khác.", "thời điểm lấy"),
    ("Trước khi lấy, Lan biết áo khoác là của Mai.", "thời điểm lấy"),
    ("Lan biết rõ chiếc áo khoác là của Mai nhưng vẫn cầm đi.", "thời điểm lấy"),
    (FALSE_LOSS, "trả nguyên trạng"),
    ("**Mặt khách quan**\n- **Hậu quả:** Chiếc áo khoác bị thất lạc.", "trả nguyên trạng"),
])
def test_exact_property_and_conflicting_claim(claim, warning):
    issue = liability_issue(JACKET + REQUEST, claim, (), AS_OF)
    assert issue and warning in issue


def test_reports_both_issues_in_same_repair():
    issue = liability_issue(JACKET + REQUEST, FALSE_KNOWLEDGE + "\n" + FALSE_LOSS, (), AS_OF)
    assert issue and "thời điểm lấy" in issue and "trả nguyên trạng" in issue


@pytest.mark.parametrize(("question", "claim"), [
    (JACKET, "Lý trí: Trước khi lấy, Mai biết rõ chiếc áo khoác là của Mai."),
    (JACKET, "Lý trí: Người quản kho đã biết rõ chiếc áo khoác là của Mai."),
    (JACKET.replace("Lan cầm", "Lan định cầm"), FALSE_KNOWLEDGE),
    (JACKET + " Sau khi nhận lại, Mai đánh mất chiếc áo khoác.", FALSE_LOSS),
    (JACKET, RESTATEMENT),
    (JACKET, "Sau khi kiểm tra, Lan biết rõ chiếc áo khoác mình lấy là của Mai."),
    (JACKET, "Chủ thể chỉ biết rõ chiếc áo khoác mình lấy là của người khác khi mở túi."),
    (JACKET, "Sau khi được Mai gọi điện, Lan nhận thức được chiếc áo khoác mình lấy là của Mai."),
    (JACKET, "Sau đó Lan biết rõ chiếc áo khoác là của Mai nhưng vẫn giữ lại để chờ Mai đến."),
    (JACKET, "Người cầm không biết rõ chiếc áo khoác là của Mai khi lấy."),
    (JACKET, "Lý trí: Khi cầm, Lan không biết rõ chiếc áo khoác là của Mai."),
    (JACKET, "Nếu Lan biết rõ chiếc áo khoác là của Mai khi cầm thì phải đánh giá lại yếu tố lỗi."),
    (JACKET, "Khi cầm, Lan có thể đã biết rõ chiếc áo khoác là của Mai."),
    (JACKET, "Khi cầm, Lan có thể biết chiếc áo khoác là của Mai nếu đọc tên trên nhãn."),
    (JACKET, "Lý trí: Đề không cho biết Lan biết rõ chiếc áo khoác là của Mai lúc cầm."),
    (JACKET, FALSE_KNOWLEDGE + " Nhận định đó sai."),
    (JACKET, "“" + FALSE_KNOWLEDGE + "” là suy diễn."),
    (JACKET, "Ví dụ trong vụ khác, chiếc áo khoác của Mai bị mất."),
    (JACKET, "Hậu quả: Chiếc áo khoác không bị mất."),
    (JACKET, "Chưa rõ chiếc áo khoác của Mai có bị mất hay không."),
    (JACKET, "Hậu quả: Chiếc áo khoác thứ hai của Mai bị mất."),
    (JACKET, FALSE_LOSS + " Nhận định đó không đúng."),
    (JACKET, "Nếu chiếc áo khoác bị mất thì có thể phát sinh trách nhiệm."),
    (JACKET, "Chiếc áo khoác bị thất lạc một thời gian trước khi được trả lại."),
    (JACKET + " Mai phải thuê áo khác để đi làm.",
     "Mai phát sinh chi phí thuê áo thay. Cần đối chiếu quan hệ nhân quả."),
    (JACKET + " Sau khi nhận lại, Mai để quên và làm chiếc áo khoác bị mất.",
     "Hậu quả: Chiếc áo khoác của Mai bị mất."),
    (JACKET + " Người quản kho lấy chiếc áo khoác lần nữa.",
     "Khi lấy, người quản kho biết rõ chiếc áo khoác là của Mai."),
    (JACKET.replace("Lan đã trả lại nguyên vẹn.", "Lan chưa trả lại nguyên vẹn."), FALSE_LOSS),
    (JACKET.replace("Lan đã trả lại nguyên vẹn.", "Lan nói đã trả lại nguyên vẹn."), FALSE_LOSS),
    (JACKET.replace("Lan đã trả lại nguyên vẹn.", "Lan trả nguyên trạng chiếc móc."), FALSE_LOSS),
    (JACKET.replace("cầm nhầm chiếc áo khoác giống hệt của Mai vì tưởng đó là của mình",
                    "cố ý lấy chiếc áo khoác của Mai"),
     FALSE_KNOWLEDGE),
    ("Theo lời khai, " + JACKET, FALSE_KNOWLEDGE),
    ("Nếu " + JACKET, FALSE_KNOWLEDGE),
])
def test_does_not_infer_conflict_when_scope_is_other_or_facts_are_uncertain(question, claim):
    assert liability_issue(question + REQUEST, claim, (), AS_OF) is None


def test_other_object_type():
    question = (
        "Huy mang nhầm cái máy tính xách tay của Nam vì nhầm tưởng là của mình. "
        "Sau khi biết nhầm, Huy hoàn trả nguyên trạng."
    )
    assert liability_issue(question, "Hậu quả: Cái máy tính xách tay của Nam bị mất.", (), AS_OF)
    assert not liability_issue(question, "Hậu quả: Cái máy tính bảng của Nam bị mất.", (), AS_OF)


def test_explicit_missing_item_with_independent_cost():
    question = JACKET + " Mai phải thuê áo khác để đi làm."
    assert liability_issue(question, FALSE_LOSS, (), AS_OF)
    assert not liability_issue(question, "Mai phát sinh chi phí thuê áo thay.", (), AS_OF)


def test_one_repair_uses_original_scenario_facts(server):
    client, worker = server
    common = (
        "**Phần 1. Xác định vi phạm pháp luật**\n"
        "Lan có hành động cầm chiếc áo khoác và có năng lực trách nhiệm theo đề. "
        "**Phần 2. Phân tích cấu thành**\n"
        + RESTATEMENT
        + "\n**Phần 3. Xác định loại vi phạm**\n"
        "Đối chiếu Điều 173 BLHS 2015, chưa đủ căn cứ kết luận tội trộm cắp."
    )
    worker.drafts = [common + "\n" + FALSE_KNOWLEDGE + "\n" + FALSE_LOSS, common]
    question = JACKET.replace("Lan cầm nhầm", "Lan đủ năng lực, cầm nhầm") + REQUEST
    result = client.post("/api/v1/chat", json=body(question, archetype_mode="VPPL_ELEMENTS",
                                                  as_of=AS_OF.isoformat()))
    assert result.status_code == 200, result.text[:200]
    assert len(worker.calls) == 2
    repair = str(worker.calls[-1])
    assert "thời điểm lấy" in repair and "trả nguyên trạng" in repair
    assert result.json()["answer"] == common
    assert result.json()["telemetry"]["answer_source"] == "llm_repaired"
