"""Regression coverage for the scope of a mistaken taking's discovery clause."""
from datetime import date

import pytest

from engine.tests.test_v3_chat import body, db, server  # noqa: F401
from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue, property_timeline_guidance


AS_OF = date(2026, 12, 14)
SCENARIO = (
    "Toàn đủ năng lực, lấy nhầm chiếc ô giống hệt của Huy vì tưởng là của mình. "
    "Khi nhận ra nhầm lẫn, Toàn đã trả lại nguyên vẹn. "
)
REQUEST = "Có đủ cấu thành tội trộm cắp không?"
FULL = (
    "Phần 1. Xác định vi phạm pháp luật\n"
    "Toàn lấy nhầm chiếc ô trong khi tưởng là của mình, có năng lực trách nhiệm theo đề.\n"
    "Phần 2. Phân tích cấu thành\n"
    "Khách quan — Toàn đã trả lại chiếc ô nguyên vẹn. "
    "Chủ quan — Lý trí: lúc lấy Toàn tưởng chiếc ô là của mình. "
    "Ý chí: dữ kiện chưa xác lập mục đích chiếm đoạt. "
    "Chủ thể là Toàn. Khách thể liên quan đến quyền sở hữu tài sản.\n"
    "Phần 3. Xác định loại vi phạm\n"
    "Đối chiếu Điều 173 BLHS 2015, chưa đủ căn cứ kết luận tội trộm cắp.\n"
)
ARCHIVED_DISCOVERY = (
    "Anh đã lấy nhầm chiếc ô nhưng không có ý định chiếm đoạt, "
    "và đã trả nguyên trạng chiếc ô sau khi nhận ra nhầm lẫn."
)
MISSING_DISCOVERY = "Ghi rõ mốc nhận ra nhầm sau khi lấy"


@pytest.mark.parametrize("sentence", [
    ARCHIVED_DISCOVERY,
    "Toàn không có ý định chiếm đoạt và đã trả chiếc ô sau khi nhận ra nhầm lẫn.",
    "Chiếc ô có thể giống đến mức khó phân biệt, nhưng Toàn đã nhận ra nhầm lẫn.",
    "Sau khi lấy ô, Toàn đã nhận ra nhầm lẫn.",
    "Đối chiếu căn cứ của đề, Toàn đã nhận ra nhầm lẫn.",
])
def test_factual_discovery_in_its_own_clause(sentence):
    assert liability_issue(SCENARIO + REQUEST, FULL + sentence, (), AS_OF) is None


@pytest.mark.parametrize("sentence", [
    "Toàn định nhận ra nhầm lẫn.",
    "Toàn không có ý định nhận ra nhầm lẫn.",
    "Toàn có ý định sớm nhận ra nhầm lẫn.",
    "Toàn có thể nhận ra nhầm lẫn.",
    "Toàn sẽ nhận ra nhầm lẫn.",
    "Toàn không nhận ra nhầm lẫn.",
    "Toàn chưa nhận ra nhầm lẫn.",
    "Nếu Toàn nhận ra nhầm lẫn, anh sẽ trả ô.",
    "Giả định có hai chiếc ô nhưng Toàn nhận ra nhầm lẫn.",
    "Toàn nhận ra nhầm lẫn nếu có người nhắc.",
    "Toàn nhận ra nhầm lẫn trước khi lấy.",
    "Huy đã nhận ra nhầm lẫn.",
    "Chủ sở hữu đã nhận ra nhầm lẫn.",
    "Huy đã nhận ra nhầm lẫn nhưng Toàn không nhận ra nhầm lẫn.",
    "Toàn không nhận ra nhầm lẫn nhưng Huy đã nhận ra nhầm lẫn.",
    "Toàn nhận ra nhầm lẫn là sai.",
])
def test_discovery_still_requires_an_established_event_for_the_actor(sentence):
    issue = liability_issue(SCENARIO + REQUEST, FULL + sentence, (), AS_OF)
    assert issue and MISSING_DISCOVERY in issue


def test_late_discovery_does_not_excuse_wrong_initial_awareness():
    answer = FULL.replace("lúc lấy Toàn tưởng chiếc ô là của mình.", "khi lấy Toàn biết rõ chiếc ô là của Huy.")
    issue = liability_issue(SCENARIO + REQUEST, answer + ARCHIVED_DISCOVERY, (), AS_OF)
    assert issue and "tại thời điểm lấy" in issue
    assert MISSING_DISCOVERY not in issue


def test_fact_guidance_also_credits_confirmed_discovery_after_a_distinct_purpose():
    question = (
        "Toàn đủ năng lực, lấy nhầm chiếc ô giống hệt của Huy vì tưởng là của mình. "
        "Anh không có ý định chiếm đoạt và đã trả nguyên trạng chiếc ô sau khi nhận ra nhầm lẫn. "
    )
    assert "thời điểm nhận ra nhầm lẫn" in property_timeline_guidance(question + REQUEST)


def test_chat_accepts_a_grounded_draft_with_scoped_discovery(server):
    client, worker = server
    answer = FULL + ARCHIVED_DISCOVERY
    worker.drafts = [answer, answer]
    response = client.post("/api/v1/chat", json=body(
        SCENARIO + REQUEST, archetype_mode="VPPL_ELEMENTS", as_of=AS_OF.isoformat()
    ))
    assert response.status_code == 200
    assert len(worker.calls) == 1
    payload = response.json()
    assert payload["telemetry"]["answer_source"] == "llm", payload["telemetry"]
    assert payload["answer"].strip() == answer


def test_realistic_awareness_and_fault_wording_still_blocks_the_repair():
    answer = FULL.replace(
        "lúc lấy Toàn tưởng chiếc ô là của mình.",
        "Anh nhận thức rõ rằng chiếc ô mình đang lấy là của Huy, nhưng tin rằng hậu quả không xảy ra.",
    )
    answer += "\nLỗi: Lỗi trong trường hợp này là vô ý vì quá tự tin.\n" + ARCHIVED_DISCOVERY
    issue = liability_issue(SCENARIO + REQUEST, answer, (), AS_OF)
    assert issue and "tại thời điểm lấy" in issue and "vô ý vì quá tự tin" in issue
    assert MISSING_DISCOVERY not in issue
