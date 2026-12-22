"""Method questions have no invented event date or binding choice of instrument."""
import json

import pytest

from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend import v3_chat

METHOD = "Hãy hướng dẫn tra hiệu lực theo thời gian của văn bản quy phạm pháp luật khi giải bài tập."
DRAFT = (
    "Ghi ngày xảy ra sự việc để tra hiệu lực của văn bản quy phạm pháp luật. "
    "Tra phạm vi áp dụng và đối chiếu sửa đổi. Ví dụ ngày 15/09/2026 áp dụng Luật số 17/2025/QH15."
)
GOOD = (
    "Ghi ngày xảy ra sự việc và phạm vi áp dụng của văn bản quy phạm pháp luật. "
    "Đối chiếu sửa đổi và ngày bắt đầu, ngày hết hiệu lực của từng điều khoản. "
    "Kiểm tra quy định chuyển tiếp và điều kiện hồi tố trước khi chọn phiên bản."
)


def check(text, question=METHOD, mode="FREE_CHAT"):
    return v3_chat.rubric_issue(mode, text, question=question)


@pytest.mark.parametrize("question", [
    METHOD,
    "Nên ghi mốc nào để chọn phiên bản văn bản áp dụng cho vụ việc?",
    "Làm sao tra hiệu lực của một thông tư ở ngày xảy ra sự kiện?",
    "Cách tra VBQPPL đã được sửa đổi để chọn bản cũ hay bản mới?",
])
@pytest.mark.parametrize("mode", ["GENERAL_THEORY", "FREE_CHAT"])
def test_how_to_read_a_version_requires_the_actual_steps(question, mode):
    assert check(DRAFT, question, mode)
    assert not check(GOOD, question, mode)


@pytest.mark.parametrize("part", ["ngày xảy ra sự việc", "phạm vi áp dụng", "sửa đổi", "ngày bắt đầu",
                                  "ngày hết hiệu lực", "từng điều khoản", "chuyển tiếp", "hồi tố"])
def test_report_missing_step_even_when_answer_sounds_relevant(part):
    assert check(GOOD.replace(part, ""))


def test_reject_ignoring_an_exception_and_unrequested_legal_conclusion():
    assert check(GOOD.replace("Kiểm tra", "Không cần kiểm tra"))
    assert check(GOOD + " Vì vậy áp dụng Luật 21/2023/QH15.")
    assert check(GOOD + " Trong mọi trường hợp, luôn áp dụng bản mới nhất.")
    assert not check(GOOD + " Không thể mặc nhiên áp dụng bản mới nhất.")
    assert not check(GOOD + " Ví dụ giả định, điều X có hai phiên bản trước và sau thời điểm sửa đổi.")


def test_legal_synonyms_work_without_specific_dates():
    assert not check(
        "Xác định thời điểm phát sinh quan hệ và đối tượng áp dụng của văn bản. "
        "Tra ngày có hiệu lực và mốc chấm dứt hiệu lực của mỗi quy định, kể cả bản thay thế. "
        "Xem điều khoản chuyển tiếp và quy định về hiệu lực trở về trước."
    )


@pytest.mark.parametrize("question,answer", [
    ("Hợp đồng này có hiệu lực khi nào?", "Hiệu lực của hợp đồng phụ thuộc điều kiện và thời điểm giao kết."),
    ("Vì sao di chúc không có hiệu lực?", "Di chúc không có hiệu lực nếu người hưởng đã chết trước người lập."),
    ("Văn bản quy phạm pháp luật là gì?", "Văn bản quy phạm pháp luật chứa các quy tắc xử sự chung."),
    ("Tra Điều 10 Luật số 19/2023/QH15 có hiệu lực ngày nào?",
     "Cần xác định ngày có hiệu lực của Điều 10 trong văn bản gốc."),
    ("Vì sao có nguyên tắc không hồi tố?", "Nguyên tắc không hồi tố góp phần bảo đảm tính dự liệu của pháp luật."),
])
def test_do_not_turn_unrelated_or_specific_questions_into_a_tutorial(question, answer):
    assert not check(answer, question)


def test_study_query_repaired_once_without_using_snapshot_as_an_event(server):
    client, worker = server
    worker.drafts = [DRAFT.split("Ví dụ")[0], GOOD]
    response = client.post("/api/v1/chat", json=body(METHOD, archetype_mode="FREE_CHAT", as_of="2026-12-14")).json()
    assert len(worker.calls) == 2
    for call in worker.calls:
        assert "chuyển tiếp" in call[0]["content"]
        assert "Đối chiếu quy định áp dụng ngày 2026-12-14" not in call[0]["content"]
    assert "hồi tố" in json.loads(worker.calls[1][-1]["content"])["yeu_cau_doi_chieu"]
    assert response["answer"] == GOOD
    assert response["provenance"]["answer_source"] == "llm_repaired"


def test_second_unsupported_choice_never_reaches_the_student(server):
    client, worker = server
    worker.drafts = [DRAFT, DRAFT]
    response = client.post("/api/v1/chat", json=body(METHOD, archetype_mode="GENERAL_THEORY")).json()
    assert len(worker.calls) == 2
    assert response["provenance"]["answer_source"] not in {"llm", "llm_repaired"}
    assert "17/2025" not in response["answer"]


def test_free_chat_example_is_not_optional_when_requested():
    question = "Giải thích đặt cọc bằng một ví dụ ngắn."
    answer = "Đặt cọc là biện pháp bảo đảm cho việc giao kết hoặc thực hiện hợp đồng."
    assert check(answer, question)
    assert not check(answer + " Chẳng hạn, Lan giao Bình một triệu để bảo đảm giao kết hợp đồng.", question)
    assert not check(answer, "Giải thích đặt cọc, không cần ví dụ.")


@pytest.mark.parametrize("choice", [
    "Văn bản có hiệu lực vào ngày đó là Luật số 01/2020/QH14.",
    "Luôn áp dụng văn bản mới nhất.",
    "Chỉ áp dụng bản gốc, dù đã có sửa đổi.",
])
def test_checklist_does_not_excuse_unfounded_final_choice(choice):
    assert check(GOOD + " " + choice)


def test_do_not_demand_legislative_steps_when_reading_a_private_agreement():
    assert not v3_chat.edition_tutorial("Cách kiểm tra hiệu lực của văn bản thỏa thuận chia tài sản?")
    assert not v3_chat.edition_tutorial("Hướng dẫn kiểm tra văn bản về hiệu lực BLTTDS.")
