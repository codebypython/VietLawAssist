"""Keep the distinction between one shared illustration and one for each concept."""
import json
from datetime import date

import pytest

from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend import v3_chat
from VietLawAssist_Cloud_V2.backend.question_understanding import understand

STEM = "Phân biệt tính quy phạm phổ biến của pháp luật với tính xác định chặt chẽ về hình thức."
SAME = "Cho một ví dụ minh họa hai dấu hiệu cùng xuất hiện."
QUESTION = f"{STEM} {SAME}"
INTRO = ("Tính quy phạm phổ biến thể hiện ở khả năng áp dụng nhiều lần. "
         "Tính xác định chặt chẽ về hình thức đòi hỏi quy tắc được diễn đạt rõ ràng.")
TWO = INTRO + " Ví dụ, mọi người xin cấp thẻ phải nộp ảnh. Ví dụ khác, trường học ghi giờ ra chơi trong nội quy."
ONE = (INTRO + " Giả sử mục 3 quy chế thư viện quy định người xin cấp lại thẻ phải nộp ảnh trước 16 giờ. "
       "Quy tắc áp dụng cho mọi người xin cấp lại thẻ qua nhiều đợt. "
       "Mục 3 xác định rõ giấy tờ và thời hạn bằng từ ngữ cụ thể.")


@pytest.mark.parametrize("tail", [
    SAME, "Dùng cùng một ví dụ.", "Hãy minh họa bằng cùng một tình huống.",
    "Dùng một ví dụ chung cho cả hai ý.",
])
def test_shared_example_is_retained_in_the_legal_question(tail):
    query = f"{STEM} {tail}"
    assert understand(query).route_query.endswith(tail)
    hint = v3_chat.study_guidance("GENERAL_THEORY", query, date(2026, 12, 15))
    assert "cùng một tình huống" in hint and "chi tiết" in hint


@pytest.mark.parametrize("mode", ["GENERAL_THEORY", "FREE_CHAT"])
def test_separate_or_repeated_illustrations_need_revision(mode):
    repeat = " Quy tắc này có thể được áp dụng nhiều lần với nhiều người khác nhau."
    for draft in (TWO, INTRO, INTRO + " Ví dụ, người xin thẻ cần nộp ảnh." + repeat + repeat):
        assert "cùng một tình huống" in v3_chat.rubric_issue(mode, draft, question=QUESTION)
    assert not v3_chat.rubric_issue(mode, ONE, question=QUESTION)
    assert not v3_chat.rubric_issue(mode, ONE.replace("Giả sử", "Hãy hình dung"), question=QUESTION)
    assert not v3_chat.rubric_issue(mode, TWO, question=STEM + " Cho hai ví dụ.")
    assert not v3_chat.rubric_issue(mode, TWO, question=STEM + " Cho ví dụ cho mỗi mặt.")
    assert not v3_chat.rubric_issue(mode, INTRO, question=STEM + " Không cần dùng cùng một ví dụ.")


def test_shared_example_does_not_force_a_second_scene_or_extra_source(server):
    client, worker = server
    worker.drafts = [TWO, ONE]
    reply = client.post("/api/v1/chat", json=body(QUESTION, as_of="2026-12-15")).json()
    assert len(worker.calls) == 2
    assert SAME in json.loads(worker.calls[0][-1]["content"])["cau_hoi"]
    assert "cùng một tình huống" in worker.calls[0][0]["content"]
    retry = json.loads(worker.calls[-1][-1]["content"])
    assert "cùng một tình huống" in retry["yeu_cau_doi_chieu"]
    assert not retry["ban_nhap_can_sua"]
    assert reply["answer"] == ONE and reply["provenance"]["answer_source"] == "llm_repaired"


def test_shared_example_does_not_treat_quantities_as_new_scenes():
    answer = ONE.replace("Giả sử", "Ví dụ, 2 người xin cấp lại thẻ. Giả sử")
    assert not v3_chat.rubric_issue("GENERAL_THEORY", answer, question=QUESTION)
    assert v3_chat.rubric_issue("GENERAL_THEORY", INTRO + " Ví dụ.", question=QUESTION)
    unrelated = "Trong luật hình sự, cùng một tình tiết có được dùng nhiều lần không?"
    assert "cùng một tình huống" not in v3_chat.study_guidance("GENERAL_THEORY", unrelated, date(2026, 12, 15))
