"""Check the scope of one fully supplied classroom provision."""

import pytest

from engine.tests.test_cloud_v2_qppl_final_audit import corpus, exchange

from VietLawAssist_Cloud_V2.backend.qppl_rules import civil_grounding_issue, inspect_qppl


def classroom(provision: str, task: str = "Tách giả định, quy định và chế tài.") -> str:
    return f'Quy tắc mô phỏng viết “{provision}” {task}'


@pytest.mark.parametrize(
    "provision, condition, disposition",
    [
        ("Tổ chức có kho lưu trữ được quyền yêu cầu đối chiếu danh mục.",
         "Tổ chức có kho lưu trữ.", "Tổ chức có kho lưu trữ được quyền yêu cầu đối chiếu danh mục."),
        ("Cá nhân đăng ký tham dự có quyền lựa chọn giờ phỏng vấn.",
         "Cá nhân đăng ký tham dự.", "Cá nhân đăng ký tham dự có quyền lựa chọn giờ phỏng vấn."),
        ("Cơ sở có nhân viên mới phải phổ biến nội quy, trừ trường hợp đã phổ biến khi tuyển dụng.",
         "Cơ sở có nhân viên mới.", "Cơ sở có nhân viên mới phải phổ biến nội quy"),
    ],
)
def test_classroom_provision_identifies_condition_actor_and_scope(provision, condition, disposition):
    answer = inspect_qppl(classroom(provision), [])
    assert answer.outcome == "answer"
    assert answer.reason == "classroom_rule"
    assert f"**Giả định**\n\n{condition}" in answer.answer
    assert f"**Quy định**\n\n{disposition}" in answer.answer
    assert "không nêu chế tài trực tiếp" in answer.answer
    assert civil_grounding_issue(answer, answer.answer) is None


def test_classroom_reference_to_conditions_does_not_require_the_appendix():
    answer = inspect_qppl(
        "Trong đề giả định, Điều 28 viết “Đơn vị đạt điều kiện tại Phụ lục II được đề nghị gia hạn giấy phép.” "
        "Phụ lục nêu hai tiêu chuẩn chuyên môn. Phụ lục thuộc bộ phận nào?",
        [],
    )
    assert answer.outcome == "answer"
    assert "**Giả định**\n\nĐơn vị đạt điều kiện tại Phụ lục II." in answer.answer
    assert "**Quy định**\n\nĐơn vị đạt điều kiện tại Phụ lục II được đề nghị gia hạn giấy phép." in answer.answer


@pytest.mark.parametrize(
    "question",
    [
        "Tách giả định, quy định, chế tài của Điều 28.",
        "Tách các phần của Điều 28 BLDS 2015. Đề mô phỏng ghi “Cơ sở phải mở cửa.”",
        classroom("Ai cung cấp hồ sơ ... thì được đề nghị gia hạn."),
        classroom("Trường hợp thẻ còn hiệu lực thì cơ sở phải xử lý hồ sơ."),
        classroom("Nhân viên được bộ phận quản lý kiểm tra."),
        classroom("Cơ sở có thẻ được sử dụng phòng đọc nhưng phải thanh toán phí."),
        classroom("Cơ sở có thẻ phải giao lại hồ sơ. Vi phạm bị phạt."),
        classroom("Cơ sở có thẻ phải giao lại hồ sơ, trừ trường hợp khác, nếu bộ phận đồng ý."),
        classroom("Cơ sở đáp ứng yêu cầu phải giao lại hồ sơ.", "Tra văn bản áp dụng và phân tích giả định."),
        classroom("Cơ sở đáp ứng yêu cầu phải giao lại hồ sơ.",
                  "Tách giả định, quy định và chế tài. Nếu Mai làm mất thẻ thì có bị phạt không?"),
    ],
)
def test_classroom_analysis_preserves_other_questions_and_ambiguous_inputs(question):
    assert inspect_qppl(question, []).reason != "classroom_rule"


def structured(condition: str, disposition: str, sanction: str = "Đoạn trích không quy định chế tài.") -> str:
    return f"**Giả định:** {condition}\n\n**Quy định:** {disposition}\n\n**Chế tài:** {sanction}"


@pytest.mark.parametrize("hypothesis", [
    "Người đứng tên hợp đồng được ủy quyền cho bên khác nhận hàng.",
    "Chủ thể là người đứng tên hợp đồng. Hoàn cảnh là được ủy quyền cho bên khác nhận hàng.",
])
def test_permission_cannot_be_repeated_as_hypothesis(hypothesis):
    decision = inspect_qppl(classroom("Người đứng tên hợp đồng được ủy quyền cho bên khác nhận hàng."), [])
    assert civil_grounding_issue(decision, structured(hypothesis, "Có thể ủy quyền nhận hàng."))


def test_distinguish_the_choice_to_delegate_from_the_recipient_performing_the_action():
    decision = inspect_qppl(classroom("Người đứng tên hợp đồng được ủy quyền cho bên khác nhận hàng."), [])
    wrong = structured("Người đứng tên hợp đồng.", "Bên nhận hàng thay có quyền nhận hàng.")
    correct = structured("Người đứng tên hợp đồng.", "Họ có thể giao quyền nhận hàng cho người khác.")
    assert civil_grounding_issue(decision, wrong)
    assert civil_grounding_issue(decision, correct) is None


@pytest.mark.parametrize("disposition, flag", [
    ("Đơn vị phải bàn giao tài sản. Trừ trường hợp đã thanh lý, quy tắc này không áp dụng.", True),
    ("Đơn vị phải bàn giao tài sản, trừ trường hợp đã thanh lý.", False),
    ("Đơn vị phải bàn giao tài sản. Nếu đã thanh lý thì nghĩa vụ bàn giao không áp dụng.", False),
])
def test_exception_applies_only_to_stated_case(disposition, flag):
    decision = inspect_qppl(
        classroom("Đơn vị quản lý phải bàn giao tài sản, trừ trường hợp đã thanh lý."), []
    )
    issue = civil_grounding_issue(decision, structured("Đơn vị quản lý.", disposition))
    assert bool(issue) is flag




def test_answer_is_repaired_within_the_supplied_writing(corpus, tmp_path):
    provision = "Đơn vị có cơ sở lưu trữ được ủy quyền cho tổ chức khác vận chuyển hồ sơ."
    question = classroom(provision)
    bad = structured(provision, "Tổ chức vận chuyển có quyền vận chuyển hồ sơ.")
    good = structured(
        "Đơn vị có cơ sở lưu trữ.",
        "Đơn vị có cơ sở lưu trữ có thể ủy quyền cho tổ chức khác vận chuyển hồ sơ.",
    )
    answer, saved, calls = exchange(corpus, tmp_path / "repair.db", query=question, stream=True, replies=(bad, good))
    assert calls == 2
    assert answer["answer"] == saved["content"] == good
    assert answer["telemetry"]["answer_source"] == "llm_repaired"


def test_failed_classroom_repair_uses_the_supplied_text(corpus, tmp_path):
    question = classroom("Người đứng tên hồ sơ có quyền chọn cách nhận thông báo.")
    bad = structured("Người đứng tên hồ sơ có quyền chọn cách nhận thông báo.", "Bắt buộc nhận trực tiếp.")
    answer, saved, calls = exchange(corpus, tmp_path / "fallback.db", query=question, stream=True, replies=(bad,))
    assert calls == 2
    assert answer["answer"] == saved["content"]
    assert answer["telemetry"]["answer_source"] == "evidence_rule"
    assert answer["telemetry"]["guardrail"]["total_citations"] == 0
    assert "Câu mô phỏng trong đề" in answer["answer"]

def test_copular_negative_description_has_no_operative_modal():
    q = classroom("Cơ sở đăng ký lưu trữ không phải là đơn vị xử lý hồ sơ.")
    assert inspect_qppl(q, []).reason != "classroom_rule"


def test_prohibition_with_exception_does_not_create_an_independent_right():
    q = classroom("Nhân viên lưu trữ không được đưa hồ sơ ra khỏi phòng, trừ khi có quyết định bàn giao.")
    result = inspect_qppl(q, [])
    assert result.reason == "classroom_rule"
    assert "Nhân viên lưu trữ không được đưa hồ sơ ra khỏi phòng." in result.answer
    assert "không áp dụng trong trường hợp có quyết định bàn giao" in result.answer
    assert "có quyền" not in result.answer

def test_auto_referenced_appendix_uses_the_classroom_rule(corpus, tmp_path):
    query = (
        "Trong đề giả định, Điều 26 viết “Cơ sở đạt điều kiện tại Phụ lục III được đề nghị xác nhận hồ sơ.” "
        "Phụ lục nêu các thông số chuyên môn. Phụ lục thuộc bộ phận nào?"
    )
    stalled = "Bạn cung cấp thêm nguyên văn Phụ lục III thì mình mới phân tích được."
    visible, saved, calls = exchange(corpus, tmp_path / "appendix.db", mode="AUTO", query=query, replies=(stalled,))
    assert calls == 0
    assert visible["answer"] == saved["content"]
    assert visible["telemetry"]["answer_source"] == "evidence_rule"
    assert "**Giả định**\n\nCơ sở đạt điều kiện tại Phụ lục III." in visible["answer"]
    assert "Kết quả giải quyết chưa được xác định." in visible["answer"]
