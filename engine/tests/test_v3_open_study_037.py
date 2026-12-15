"""Ensure the guidance and checks also run through the actual V3 transport."""
import pytest

from engine.tests.test_v3_chat import body, db, server
from engine.tests.test_v3_theory_relations_037 import STATE_ROLE, LAW_ROLE, EXAMPLE
from VietLawAssist_Cloud_V2.backend import v3_chat

RELATION = "Trình bày quan hệ giữa Nhà nước và pháp luật. Cho ví dụ về giới hạn thẩm quyền của cơ quan nhà nước."
DRILL = "Soạn bài tự luyện về các hình thức thực hiện pháp luật. Để đáp án ở cuối."
QUIZ = (
    "Hình thức thực hiện pháp luật nào phù hợp với mỗi trường hợp giả định?\n"
    "1. An kiềm chế không làm điều bị cấm.\n2. Bình nộp thuế đến hạn theo nghĩa vụ.\n"
    "3. Mai thực hiện quyền khiếu nại.\n4. Cơ quan giải quyết hồ sơ theo thẩm quyền.\n"
    "Đáp án: 1. Tuân thủ. 2. Thi hành. 3. Sử dụng. 4. Áp dụng."
)


def test_incomplete_relation_is_not_the_final_answer(server):
    client, worker = server
    complete = " ".join((STATE_ROLE, LAW_ROLE, EXAMPLE))
    worker.drafts = [STATE_ROLE + " " + EXAMPLE, complete]
    response = client.post("/api/v1/chat", json=body(RELATION, archetype_mode="GENERAL_THEORY")).json()
    assert len(worker.calls) == 2
    assert all("hai chiều" in call[0]["content"] for call in worker.calls)
    assert response["answer"] == complete
    assert response["provenance"]["answer_source"] == "llm_repaired"


def test_quiz_answer_key_follows_the_exercise():
    assert not v3_chat.rubric_issue("FREE_CHAT", QUIZ, question=DRILL)
    for bad in [QUIZ.split("Đáp án")[0], "\n".join(reversed(QUIZ.splitlines())),
                QUIZ + " Theo Điều 20 Hiến pháp, người dân phải nộp thuế."]:
        assert v3_chat.rubric_issue("FREE_CHAT", bad, question=DRILL)


@pytest.mark.parametrize("q", [
    "Phân biệt pháp luật và đạo đức. Minh họa bằng một lời hứa.",
    "Giải thích pháp luật và đạo đức, hãy lấy ví dụ từ đời sống.",
])
def test_explicit_illustration_request_gets_an_example(q):
    answer = "Pháp luật và đạo đức khác nhau về cơ chế hình thành và bảo đảm thực hiện."
    assert v3_chat.rubric_issue("FREE_CHAT", answer, question=q)
    assert not v3_chat.rubric_issue("FREE_CHAT", answer + " Ví dụ, Minh hứa đến thăm bạn rồi quên.", question=q)


def test_negative_request_is_respected_in_both_modes():
    q = "Giải thích pháp luật và đạo đức, không cần đưa ra một ví dụ."
    answer = "Pháp luật và đạo đức khác nhau về cơ chế hình thành và bảo đảm thực hiện."
    for mode in ("FREE_CHAT", "GENERAL_THEORY"):
        assert not v3_chat.rubric_issue(mode, answer, question=q)


def test_explicit_legal_question_is_not_a_generic_tutorial():
    question = "Làm sao tra hiệu lực của Luật số 10/2024/QH15?"
    assert not v3_chat.edition_tutorial(question)
    assert not v3_chat.edition_tutorial("Hướng dẫn cách tra hiệu lực của văn bản 01/2024/TT-BTP.")
    assert not v3_chat.edition_tutorial("Phân tích cách sửa đổi một văn bản thỏa thuận giữa hai bên.")
