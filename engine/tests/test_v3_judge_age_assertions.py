"""Deterministic assessment of Vietnamese age assertions and uncertainty."""
import pytest
from research.v3.unified import judge_checks as checker
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.judge_sources import SourceCatalog


@pytest.fixture(scope="module")
def checks():
    return checker


def sample(oracle=None):
    return Case.model_validate(dict(
        id="age-fixture", family_id="age-fixture", mode="CRIMINAL_AGE",
        question="Xác định điều kiện tuổi tại ngày xảy ra hành vi của Phúc.", gold="Phúc 16 tuổi.",
        required_sources=[], rubric=["Tuổi tại thời điểm thực hiện hành vi"],
        oracle=oracle or {"numeric": [{"label": "Phúc", "value": "16", "unit": "YEARS"}],
                          "age_verdict": "liable"},
    ))


def run(checks, answer, case=None, numeric=None):
    case = case or sample()
    return checks.deterministic_check(case, Prediction(
        id=case.id, mode=case.mode, answer=answer, numeric=numeric or [],
    ), SourceCatalog(), authored=True)


@pytest.mark.parametrize("line", [
    "**Tuổi:** 16 tuổi tại thời điểm thực hiện hành vi.",
    "**Tuổi:** 16 tuổi 1 tháng 4 ngày vào thời điểm phạm tội.",
    "- Tuổi: 16 tuổi.",
    "Phúc vừa đủ 16 tuổi.",
])
def test_actual_age(checks, line):
    assert run(checks, line).arithmetic == "pass"


@pytest.mark.parametrize(("answer", "status"), [
    ("Tuổi: 15 tuổi.", "fail"),
    ("Tuổi: 16 tuổi.\nTuổi: 15 tuổi.", "fail"),
    ("Tuổi: 16 tuổi.\nPhúc 15 tuổi.", "fail"),
    ("Tuổi: 16 tuổi.\nHà 16 tuổi.", "unverifiable"),
    ("Tuổi: 16 tuổi.\nHà 15 tuổi.", "unverifiable"),
    ("Tuổi: 16 hoặc 17 tuổi.", "unverifiable"),
    ("Tuổi: 16 tuổi hoặc 17 tuổi.", "unverifiable"),
    ("Tuổi: không phải 16 tuổi.", "unverifiable"),
    ("Tuổi: 16 tuổi tại phiên tòa.", "unverifiable"),
    ("Tuổi: 16 tuổi.\nChủ thể (15 tuổi) được coi là đủ tuổi.", "fail"),
    ("Tuổi: 16 tuổi.\nTuổi của bị cáo: 15 tuổi.", "fail"),
    ("Tuổi: 16 tuổi 13 tháng.", "unverifiable"),
    ("Tuổi: 16 tuổi 5 tháng 33 ngày.", "unverifiable"),
    ("Tuổi: 16 tuổi.\nNếu chủ thể (15 tuổi) thì phải áp dụng quy tắc khác.", "pass"),
    ("Tuổi: 16 tuổi.\nNgười thực hiện hành vi (16 tuổi) đáp ứng điều kiện tuổi.", "pass"),
    ("Tuổi: 16 tuổi tại thời điểm thực hiện hành vi.\nTheo Điều 12, người từ đủ 14 đến dưới 16 tuổi chỉ chịu TNHS trong phạm vi luật định.", "pass"),
    ("Tuổi: 16 tuổi.\nTheo Điều 9, hình phạt có thể đến 7 năm tù.", "pass"),
    ("Điều 12 quy định từ đủ 16 tuổi.", "unverifiable"),
    ("Tính tuổi theo ngày xảy ra hành vi.", "unverifiable"),
])
def test_numeric_ambiguity(checks, answer, status):
    assert run(checks, answer).arithmetic == status


def test_multiple_subjects_require_named_ages(checks):
    case = sample({"numeric": [
        {"label": "Phúc", "value": "16", "unit": "YEARS"},
        {"label": "Nam", "value": "14", "unit": "YEARS"},
    ]})
    assert run(checks, "Tuổi: 16 tuổi.", case).arithmetic == "unverifiable"
    assert run(checks, "Phúc 16 tuổi.\nNam 14 tuổi.", case).arithmetic == "pass"


def test_wrong_metadata_still_fails(checks):
    data = [{"label": "Phúc", "value": "15", "unit": "YEARS"}]
    assert run(checks, "Tuổi: 16 tuổi.", numeric=data).arithmetic == "fail"


@pytest.mark.parametrize("answer", [
    "Kết luận: Phúc đáp ứng điều kiện tuổi để chịu trách nhiệm hình sự.",
    "Kết luận:\n- Phúc đáp ứng điều kiện về độ tuổi chịu TNHS.",
    "Kết luận: Phúc đủ tuổi chịu trách nhiệm hình sự.",
    "Kết luận: Phúc đáp ứng điều kiện tuổi chung. Cần kiểm tra lỗi và các điều kiện khác.",
    "Kết luận: Không thể kết luận về tội danh. Về độ tuổi, Phúc đáp ứng điều kiện tuổi.",
    "Kết luận: Phúc đáp ứng điều kiện tuổi. Ví dụ, nếu Phúc không đáp ứng điều kiện tuổi thì phải phân tích khác.",
    "Kết luận: Phúc đáp ứng điều kiện tuổi. Việc này chưa kết luận trách nhiệm hình sự toàn diện.",
])
def test_affirmative_age_conclusion(checks, answer):
    result = run(checks, answer)
    assert "age_verdict_unverifiable" not in result.unresolved
    assert "incorrect_age_verdict" not in result.failures


@pytest.mark.parametrize("answer", [
    "Kết luận: Phúc không đáp ứng điều kiện tuổi để chịu trách nhiệm hình sự.",
    "Kết luận: Phúc chưa đáp ứng điều kiện về độ tuổi chịu TNHS.",
    "Kết luận: Phúc chưa đủ tuổi chịu trách nhiệm hình sự.",
    "Kết luận: Phúc chưa phải chịu TNHS.",
    "Kết luận: Phúc không đủ điều kiện tuổi đối với tội danh giả định.",
    "Kết luận: Phúc không đáp ứng điều kiện tuổi và không thể chịu trách nhiệm hình sự.",
])
def test_wrong_age_conclusion(checks, answer):
    result = run(checks, answer)
    assert "age_verdict_unverifiable" not in result.unresolved
    assert "incorrect_age_verdict" in result.failures


@pytest.mark.parametrize("answer", [
    "Kết luận: Chưa thể kết luận Phúc đáp ứng điều kiện tuổi.",
    "Kết luận: Phúc đáp ứng điều kiện tuổi nếu tội danh thực tế thuộc danh sách.",
    "Kết luận: Nếu lời khai đúng thì Phúc đáp ứng điều kiện tuổi.",
    "Kết luận: Phúc có đáp ứng điều kiện tuổi không?",
    "Điều 12 quy định người đủ tuổi chịu trách nhiệm hình sự theo luật.",
    "Ví dụ: Khi phạm tội tương tự, người khác có thể chịu trách nhiệm hình sự.",
    "Khung tuổi 14–16 cần đối chiếu điều luật. Kết luận chưa rõ.",
])
def test_age_conclusion_needs_assertion(checks, answer):
    assert "age_verdict_unverifiable" in run(checks, answer).unresolved


@pytest.mark.parametrize("answer", [
    "Kết luận: Phúc không đáp ứng điều kiện tuổi. Phúc đáp ứng điều kiện tuổi.",
    "Kết luận: Phúc đáp ứng điều kiện tuổi nhưng Phúc không đáp ứng điều kiện tuổi.",
    "Phúc phải chịu TNHS.\nKết luận: Phúc không đáp ứng điều kiện tuổi.",
])
def test_contradictory_conclusions_remain_errors(checks, answer):
    assert "incorrect_age_verdict" in run(checks, answer).failures

@pytest.mark.parametrize("answer", [
    "Tuổi: 13 tuổi 11 tháng 30 ngày tại thời điểm thực hiện hành vi.\n"
    "Người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự.",
    "Tuổi khi thực hiện hành vi là 13 tuổi 11 tháng 30 ngày.",
    "Theo Điều 12. Chủ thể (13 tuổi, từ đủ 12 đến dưới 14 tuổi) chưa đáp ứng điều kiện tuổi.",
])
def test_age_fields_and_generic_threshold(checks, answer):
    case = sample({"numeric": [{"label": "Phúc", "value": "13", "unit": "YEARS"}]})
    assert run(checks, answer, case).arithmetic == "pass"


@pytest.mark.parametrize(("answer", "status"), [
    ("Tuổi khi thực hiện hành vi là 15 tuổi.", "fail"),
    ("Tuổi khi xảy ra hành vi là 16 tuổi.\nChủ thể (15 tuổi) không đáp ứng điều kiện tuổi.", "fail"),
    ("Chủ thể (15 tuổi, từ đủ 14 đến dưới 16 tuổi) không đáp ứng điều kiện tuổi.", "fail"),
    ("Tuổi khi xét xử là 16 tuổi.", "unverifiable"),
    ("Nếu chủ thể (16 tuổi) thì đáp ứng điều kiện tuổi.", "unverifiable"),
    ("Chủ thể (16 tuổi trở lên) đáp ứng điều kiện tuổi.", "unverifiable"),
    ("Về phiên tòa, chủ thể (16 tuổi) đáp ứng điều kiện tuổi.", "unverifiable"),
    ("Chủ thể (16 tuổi) đáp ứng điều kiện tuổi khi xét xử.", "unverifiable"),
    ("Ví dụ:\nChủ thể (16 tuổi) đáp ứng điều kiện tuổi.", "unverifiable"),
    ("Hà 16 tuổi. Chủ thể (16 tuổi) đáp ứng điều kiện tuổi.", "unverifiable"),
])
def test_extended_age_extraction_requires_reported_actor_and_time(checks, answer, status):
    assert run(checks, answer).arithmetic == status
