"""Distinguish each conduct rule from the stated consequence of breach."""
import pytest
from fastapi.testclient import TestClient

from engine.tests.test_v3_chat import Worker, body, db, server
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings

from VietLawAssist_Cloud_V2.backend.qppl_rules import civil_grounding_issue, inspect_qppl
from engine.tests.test_cloud_v2_qppl_classroom import classroom, structured

REFERENCE = (
    "Giả sử quy tắc ghi “Đơn vị vận chuyển mẫu sinh học phải niêm phong hộp trước khi giao. "
    "Đơn vị không niêm phong hộp bị xử lý theo điều về vận chuyển của cùng văn bản.” "
    "Chỉ ra giả định, quy định, chế tài."
)
REMEDY = (
    "Đề cho hai câu giả định “Doanh nghiệp quản lý tài khoản không được chia sẻ mã truy cập.” "
    "“Doanh nghiệp vi phạm quy định trên phải thu hồi mã đã chia sẻ.” Phân tích cấu trúc quy phạm."
)
PARALLEL = classroom(
    "Cơ sở quản lý phòng đọc phải kiểm tra cửa mỗi ngày và không được để tài liệu ngoài tủ."
)
FINE = (
    "Đề cho điều khoản mô phỏng “Phạt tiền 2 triệu đồng đối với đơn vị trả hồ sơ sau thời hạn quy định.” "
    "Xác định điều kiện xử lý, chế tài và khả năng biết chính xác hạn từ đoạn trích."
)


@pytest.mark.parametrize("query, condition, disposition, sanction", [
    (REFERENCE, "Đơn vị vận chuyển mẫu sinh học", "phải niêm phong hộp trước khi giao",
     "bị xử lý theo điều về vận chuyển của cùng văn bản"),
    (REMEDY, "Doanh nghiệp quản lý tài khoản", "không được chia sẻ mã truy cập", "phải thu hồi mã đã chia sẻ"),
    (PARALLEL, "Cơ sở quản lý phòng đọc", "phải kiểm tra cửa mỗi ngày",
     "không nêu chế tài trực tiếp"),
    (FINE, "đơn vị trả hồ sơ sau thời hạn quy định", "trả hồ sơ đúng thời hạn", "Phạt tiền 2 triệu đồng"),
])
def test_distinguishes_sections_from_provision(query, condition, disposition, sanction):
    decision = inspect_qppl(query, [])
    assert decision.reason == "classroom_rule"
    hypothesis, norm = decision.answer.split("**Quy định**")
    norm, penalty = norm.split("**Chế tài**")
    assert condition in hypothesis
    assert disposition in norm
    assert sanction in penalty
    assert civil_grounding_issue(decision, decision.answer) is None
    if query == PARALLEL:
        assert "không được để tài liệu ngoài tủ" in norm
    if query == FINE:
        assert "Mốc thời hạn cụ thể" in norm


@pytest.mark.parametrize("wrong", [
    structured("Đơn vị vận chuyển mẫu sinh học chưa niêm phong hộp.",
               "Đơn vị không niêm phong hộp bị xử lý theo điều về vận chuyển của cùng văn bản.", "Không có."),
    structured("Đơn vị bị xử lý theo điều về vận chuyển của cùng văn bản.",
               "Phải niêm phong hộp trước khi giao.", "Bị xử lý theo điều về vận chuyển của cùng văn bản."),
    structured("Đơn vị vận chuyển mẫu sinh học.", "Phải niêm phong hộp trước khi giao.",
               "Bị xử lý theo điều về vận chuyển của cùng văn bản và bị phạt tiền."),
])
def test_cross_reference_cannot_move_to_hypothesis_or_become_an_unspecified_fine(wrong):
    assert civil_grounding_issue(inspect_qppl(REFERENCE, []), wrong)


def test_accepts_cross_reference_without_assuming_specific_penalty():
    draft = structured("Đơn vị vận chuyển mẫu sinh học trước khi giao mẫu.", "Phải niêm phong hộp trước khi giao.",
                       "Bị xử lý theo điều về vận chuyển của cùng văn bản. Mức phạt chưa được nêu.")
    assert civil_grounding_issue(inspect_qppl(REFERENCE, []), draft) is None


@pytest.mark.parametrize("wrong", [
    structured("Doanh nghiệp quản lý tài khoản.", "Phải thu hồi mã đã chia sẻ.", "Không có."),
    structured("Doanh nghiệp quản lý tài khoản.", "Cấm chia sẻ mã truy cập.",
               "Phải thu hồi mã đã chia sẻ. Bị tước giấy phép."),
])
def test_remedy_is_sanction_of_a_breach_and_keeps_stated_remedy(wrong):
    assert civil_grounding_issue(inspect_qppl(REMEDY, []), wrong)


def test_remedy_allows_no_stated_fine():
    good = structured("Doanh nghiệp quản lý tài khoản.", "Cấm chia sẻ mã truy cập.",
                      "Nếu vi phạm thì phải thu hồi mã đã chia sẻ. Không nêu mức phạt tiền.")
    assert civil_grounding_issue(inspect_qppl(REMEDY, []), good) is None


def test_missing_parallel_prohibition_triggers_review():
    wrong = structured("Cơ sở quản lý phòng đọc.", "Phải kiểm tra cửa mỗi ngày.")
    assert civil_grounding_issue(inspect_qppl(PARALLEL, []), wrong)


def test_inverted_implicit_obligation_triggers_review():
    wrong = structured("Đơn vị trả hồ sơ sau thời hạn quy định.", "Cấm trả hồ sơ đúng thời hạn.", "Phạt tiền 2 triệu đồng.")
    assert civil_grounding_issue(inspect_qppl(FINE, []), wrong)


@pytest.mark.parametrize("question", [
    classroom("Cơ sở có phòng chuyên môn phải nộp báo cáo. Một cơ sở khác bị xử lý theo điều về xây dựng."),
    classroom("Đơn vị lưu trữ phải sắp xếp hồ sơ. Đơn vị vi phạm bị xử lý."),
    'Đề cho hai câu giả định “Cơ sở phải dán nhãn.” “Đơn vị có thể đăng ký.” Phân tích cấu trúc quy phạm.',
    classroom("Cơ sở phải nộp báo cáo và cơ quan có quyền cấp giấy."),
    classroom("Cơ sở quản lý phòng đọc phải kiểm tra cửa mỗi ngày và không được để tài liệu ngoài tủ.",
              "Phân tích quy định. Nếu A làm việc này thì áp dụng thế nào?"),
    classroom("Cơ sở không được lưu tài liệu tại nhà, trừ trường hợp cấp cứu và phải xin phép."),
    classroom("Phạt tiền 2 triệu đồng đối với đơn vị trả hồ sơ sau thời hạn nêu ở Điều 45 của luật này."),
])
def test_unlinked_multi_clause_and_unresolved_case_keep_existing_scope(question):
    assert inspect_qppl(question, []).reason != "classroom_rule"



@pytest.mark.parametrize("amount, expected_issue", [
    ("Bị phạt tiền 2.000.000 đồng.", False),
    ("Bị phạt tiền 2000000 đồng.", False),
    ("Bị phạt tiền 3 triệu đồng.", True),
    ("Áp dụng khoản tiền phạt.", True),
])
def test_stated_fine_retains_the_amount_with_equivalent_currency_formats(amount, expected_issue):
    answer = structured("Đơn vị trả hồ sơ trễ.", "Đơn vị phải trả hồ sơ đúng hạn.", amount)
    assert bool(civil_grounding_issue(inspect_qppl(FINE, []), answer)) is expected_issue


def test_generic_remedy_heading_does_not_substitute_for_the_stated_measure():
    answer = structured("Doanh nghiệp quản lý tài khoản.", "Cấm chia sẻ mã truy cập.",
                        "Đơn vị áp dụng biện pháp khắc phục hậu quả.")
    assert civil_grounding_issue(inspect_qppl(REMEDY, []), answer)


def test_remedy_accepts_visible_paraphrase():
    answer = structured("Doanh nghiệp quản lý tài khoản.", "Cấm chia sẻ mã truy cập.",
                        "Doanh nghiệp phải thu lại mã từng chia sẻ.")
    assert civil_grounding_issue(inspect_qppl(REMEDY, []), answer) is None

@pytest.mark.parametrize("query, bad_reply, expected_fragment", [
    (REFERENCE, structured("Đơn vị chưa niêm phong hộp.",
          "Không niêm phong bị xử lý theo điều về vận chuyển.", "Không có."),
     "Hình thức và mức xử lý cụ thể chưa được nêu."),
    (REMEDY, structured("Doanh nghiệp không được chia sẻ mã.",
          "Doanh nghiệp phải thu hồi mã đã chia sẻ.", "Không có."),
     "phải thu hồi mã đã chia sẻ"),
    (PARALLEL, structured("Cơ sở quản lý phòng đọc.", "Phải kiểm tra cửa mỗi ngày."),
     "không được để tài liệu ngoài tủ"),
    (FINE, structured("Đơn vị trả hồ sơ sau thời hạn quy định.",
          "Cấm trả đúng hạn.", "Phạt tiền 5 triệu đồng."),
     "Phạt tiền 2 triệu đồng"),
])
def test_v3_model_first_retries_once_then_persists_grounded_rule(db, server, tmp_path,
                                                              query, bad_reply, expected_fragment):
    worker = Worker()
    worker.drafts = [bad_reply, bad_reply]
    config = CloudV2Settings(
        corpus_db_path=db, sessions_db_path=tmp_path / "classroom-v3.db", v3_enabled=True,
        strict_study_scope=True, v3_tokenizer_path=tmp_path, model_first=True,
    )
    with TestClient(create_app(settings=config, llm_client=worker)) as client:
        response = client.post("/api/v1/chat", json=body(query, archetype_mode="AUTO", as_of="2026-12-14"))
        assert response.status_code == 200
        result = response.json()
        assert result["provenance"]["answer_source"] == "evidence_rule", result
        assert len(worker.calls) == 2
        assert expected_fragment in result["answer"]
        assert result["answer"] == client.app.state.session_store.get_session_turns(result["session_id"])[-1]["content"]
        assert result["telemetry"]["guardrail"]["total_citations"] == 0
