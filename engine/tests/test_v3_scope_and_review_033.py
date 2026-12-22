"""Check separate study requests and the boundaries of labor illustrations."""
import os
from pathlib import Path

import pytest

from engine.tests.test_v3_chat import body, server, GOOD_DRAFT, QUESTION
from engine.tests.test_v3_chat import db as sample_db
from VietLawAssist_Cloud_V2.backend.question_understanding import understand


@pytest.fixture(scope="module")
def db(sample_db):
    # The small civil fixture lacks the criminal provisions required by the age solver.
    return Path(os.environ.get("VLA_V2_CIVIL_LEGAL_DB", sample_db))


@pytest.mark.parametrize("unrelated", [
    "Còn công thức tính điện trở trong môn Vật lý thì sao?",
    "Tính nhiệt lượng để giải bài vật lý được không?",
    "Giúp mình giải phương trình bậc hai nhé.",
])
@pytest.mark.parametrize("first", [True, False])
def test_isolate_separate_science_exercise(unrelated, first):
    legal = "Chế tài gồm những loại nào?"
    got = understand(" ".join((unrelated, legal) if first else (legal, unrelated)))
    assert got.scope.kind == "mixed"
    assert got.route_query.rstrip(".?") == legal.rstrip("?")
    assert len(got.demands) == 1


@pytest.mark.parametrize("question", [
    "Vi phạm bản quyền khi sao chép sách giải bài tập Vật lý thì phải bồi thường thế nào?",
    "Hợp đồng mua sách “Công thức tính nhiệt lượng” có phải lập văn bản không?",
    "Chế tài gồm những loại nào? Cho ví dụ.",
])
def test_legal_facts_are_not_a_second_exercise(question):
    got = understand(question)
    assert got.in_scope and got.scope.kind != "mixed"


def test_web_mixed_request_has_scoped_note_and_never_sends_other_task(server):
    client, worker = server
    worker.drafts = [GOOD_DRAFT]
    query = QUESTION + " Giải giúp tôi bài tập vật lý về điện trở."
    result = client.post("/api/v1/chat", json=body(query, as_of="2026-12-14")).json()
    assert result["answer"].startswith(GOOD_DRAFT)
    assert "ngoài phạm vi" in result["answer"][len(GOOD_DRAFT):].lower()
    assert len(worker.calls) == 1
    assert "điện trở" not in str(worker.calls)


def test_disciplinary_example_must_stay_within_supported_rule():
    from VietLawAssist_Cloud_V2.backend.labor_propositions import disciplinary_example_issue
    question = "Nội quy cho phép phạt tiền thay xử lý kỷ luật lao động. Đúng hay sai?"
    for bad in (
        "Có thể áp dụng các hình thức kỷ luật như cảnh cáo hoặc khiển trách.",
        "Ví dụ người lao động đến trễ thì doanh nghiệp được sa thải nếu vi phạm nghiêm trọng.",
        "Phải kỷ luật bằng cảnh cáo đối với người đi làm muộn.",
    ):
        assert disciplinary_example_issue(question, bad)
    for good in (
        "Không được phạt tiền thay việc xử lý kỷ luật lao động.",
        "Không thể sa thải chỉ vì đi trễ.",
        "Cảnh cáo không phải là hình thức kỷ luật lao động theo Điều 124.",
        "Không thể áp dụng hình thức kỷ luật như cảnh cáo.",
        "Không được mặc nhiên sa thải. Cần kiểm tra căn cứ và trình tự.",
        "Công ty có thể khiển trách nếu đã đủ căn cứ và tuân thủ đúng thủ tục.",
    ):
        assert not disciplinary_example_issue(question, good)
    assert not disciplinary_example_issue("Xử phạt hành chính là gì?", "Có thể áp dụng hình thức cảnh cáo.")


@pytest.mark.parametrize("query", [
    "Bà Hà chết năm 2025 có di sản ròng 600 triệu đồng, không di chúc. "
    "Hàng thứ nhất nếu mọi người còn sống gồm con Ánh và con Lâm. "
    "Lâm chết trước Hà, có con Mỹ và Huy còn sống. Không có tình tiết loại trừ. Chia di sản.",
    "Mai sinh ngày 13/02/2010, thực hiện hành vi ngày 18/06/2025. "
    "Giả định áp dụng khoản 2 Điều 134 BLHS 2015. Xác định điều kiện tuổi và phân loại theo Điều 9.",
])
def test_solver_rewrite_does_not_repeat_a_rejected_answer(server, query):
    import json
    client, worker = server
    first = "Nội dung bị bác. " * 30 + "Áp dụng Điều 9999 BLDS 2015."
    worker.drafts = [first, first]
    response = client.post("/api/v1/chat", json=body(query, as_of="2026-12-14")).json()
    assert response["telemetry"]["answer_source"] == "symbolic"
    draft, repair = worker.calls
    assert repair[:2] == draft
    fields = json.loads(repair[-1]["content"])
    assert fields["cau_hoi"] == json.loads(draft[1]["content"])["cau_hoi"]
    assert fields["ban_nhap_can_sua"] == ""
    assert "9999" not in fields["yeu_cau_doi_chieu"]
    assert "du_kien_doi_chieu" in fields["yeu_cau_doi_chieu"]
    assert "Nội dung bị bác" not in str(repair) + response["answer"]


def test_specific_solver_directions_without_repeating_other_offences():
    from VietLawAssist_Cloud_V2.backend.composition import writer_guidance
    age = writer_guidance("CRIMINAL_AGE")
    assert "không chép danh mục" in age.lower()
    assert "Điều 9" in age and "Điều 12" in age
    assert "Điều 644" in writer_guidance("CIVIL_INHERIT")
