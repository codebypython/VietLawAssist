import pytest

from VietLawAssist_Cloud_V2.backend.vppl_analysis import (
    classify_fault,
    inspect_vppl,
    vppl_draft_conflict,
)
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


def article(number, content):
    return RetrievedDoc(
        doc_id=f"BLDS2015_D{number}",
        doc_type="article",
        title=f"Điều {number}",
        law_code="BLDS2015",
        article_number=number,
        effective_date="2017-01-01",
        source_doc="91/2015/QH13",
        verification_status="verified_official",
        content=content,
    )


WARRANTY = (
    article(351, "1. Bên có nghĩa vụ mà vi phạm nghĩa vụ thì phải chịu trách nhiệm dân sự."),
    article(446, "Bên bán có nghĩa vụ bảo hành đối với vật mua bán nếu các bên thỏa thuận."),
    article(447, "Trong thời hạn bảo hành, bên mua có quyền yêu cầu bên bán sửa chữa."),
    article(448, "1. Bên bán phải sửa chữa vật.\n3. Bên mua có quyền yêu cầu hoàn thành việc sửa chữa trong thời hạn."),
)
TORT = (
    article(584, "1. Người xâm phạm tài sản của người khác mà gây thiệt hại thì phải bồi thường.\n"
                 "2. Không phải chịu trách nhiệm khi thiệt hại phát sinh do sự kiện bất khả kháng hoặc hoàn toàn do lỗi của bên bị thiệt hại."),
    article(585, "1. Thiệt hại thực tế phải được bồi thường toàn bộ và kịp thời."),
    article(586, "1. Người từ đủ mười tám tuổi trở lên gây thiệt hại thì phải tự bồi thường."),
)

WARRANTY_QUESTION = (
    "Bên bán và bên mua ký hợp đồng mua bán dân sự hợp pháp đối với một đàn piano, "
    "thỏa thuận nghĩa vụ bảo hành ba tháng. Trong thời hạn bảo hành, khuyết tật thuộc diện "
    "bảo hành được xác nhận và bên mua yêu cầu sửa. Bên bán đã thành niên, đầy đủ năng lực, "
    "biết rõ nghĩa vụ, có thể sửa nhưng cố tình không sửa để giữ lịch đi du lịch. "
    "Hạn sửa đã hết. Hãy xác định vi phạm pháp luật theo bốn mặt."
)
TORT_QUESTION = (
    "Chị Trâm 31 tuổi, có đầy đủ năng lực. Khi chuyển chậu cây, chị không rào lối đi dù phải rào "
    "và có thể làm. Chị không nghĩ chậu sẽ đổ nhưng trong hoàn cảnh đó phải thấy trước và có thể thấy trước. "
    "Chậu đổ trực tiếp làm vỡ cửa kính của hàng xóm, thiệt hại đã được xác định. "
    "Không có sự kiện bất khả kháng hoặc lỗi của người bị thiệt hại. Hãy phân tích cấu thành vi phạm pháp luật."
)
HYPOTHETICAL_QUESTION = (
    "Trong tình huống giả định về hội chợ, quy phạm đã cho buộc người điều hành "
    "gửi cam kết vệ sinh trước ngày hội chợ và quy định xử phạt hành chính cá nhân "
    "có năng lực cố ý không gửi cam kết đúng hạn. Bà Liên 44 tuổi, đủ năng lực, "
    "biết nghĩa vụ và thời hạn, có thể gửi nhưng chủ động không gửi cam kết để bớt công việc. "
    "Hạn gửi đã hết. Phân tích bốn dấu hiệu và bốn mặt của vi phạm pháp luật theo quy phạm giả định."
)


@pytest.mark.parametrize(("text", "expected"), [
    ("Người lái xe thấy trước hậu quả có thể xảy ra nhưng tin rằng mình có thể ngăn ngừa được.", "overconfidence"),
    ("Người lái xe không thấy trước hậu quả, mặc dù phải thấy trước và có thể thấy trước hậu quả.", "carelessness"),
    ("Người lái xe nhận thức hành vi nguy hiểm, thấy trước hậu quả và mong muốn hậu quả xảy ra.", "direct_intent"),
    ("Người lái xe nhận thức hành vi nguy hiểm và thấy trước hậu quả có thể xảy ra, tuy không mong muốn nhưng để mặc hậu quả xảy ra.", "indirect_intent"),
    ("Người tổ chức biết rõ nghĩa vụ và có khả năng gửi nhưng quyết định không gửi.", "intentional_omission"),
])
def test_fault_separates_actor_knowledge_and_attitude(text, expected):
    assessment = classify_fault(text)
    assert assessment is not None and assessment.kind == expected
    assert assessment.awareness and assessment.volition
    assert assessment.source_text


@pytest.mark.parametrize("text", [
    "Anh ấy không mong muốn hậu quả xảy ra.",
    "Anh ấy thấy trước hậu quả nhưng không tin rằng mình có thể ngăn ngừa được.",
    "Chưa rõ người này có thấy trước hậu quả và muốn hậu quả xảy ra hay không.",
    "Anh ấy không thấy trước hậu quả và không phải thấy trước cũng không thể thấy trước.",
    "Nếu người này thấy trước hậu quả nhưng tin có thể ngăn ngừa thì phân loại thế nào?",
    "Tùng thấy trước hậu quả. Mai nói rằng mình có thể ngăn được hậu quả.",
    "Chưa rõ người bán cố tình không sửa hay có nguyên nhân khách quan.",
])
def test_fault_never_guesses_missing_or_hypothetical_facts(text):
    assert classify_fault(text) is None


def assert_three_parts(answer):
    assert answer
    assert answer.index("Phần 1") < answer.index("Phần 2") < answer.index("Phần 3")
    for item in ("Khách quan", "Chủ quan", "Chủ thể", "Khách thể", "Lý trí", "Ý chí"):
        assert item in answer


def test_private_warranty_has_contractual_omission_route():
    result = inspect_vppl(WARRANTY_QUESTION, WARRANTY)
    assert result and result.category == "civil"
    assert_three_parts(result.answer)
    assert "không hành động" in result.answer
    assert "dân sự" in result.answer and "Điều 351" in result.answer
    assert "lỗi cố ý" in result.answer
    assert "BLDS2015_D448" in result.source_ids


@pytest.mark.parametrize("question", [
    WARRANTY_QUESTION.replace("Hạn sửa đã hết.", "Hạn sửa vẫn còn."),
    WARRANTY_QUESTION.replace("khuyết tật thuộc diện bảo hành", "khuyết tật ngoài phạm vi bảo hành"),
    WARRANTY_QUESTION.replace("biết rõ nghĩa vụ, có thể sửa nhưng cố tình không sửa", "chưa được báo lỗi nên chưa sửa"),
    WARRANTY_QUESTION.replace("bên mua yêu cầu sửa", "bên mua chưa yêu cầu sửa"),
    WARRANTY_QUESTION.replace("hợp đồng mua bán dân sự hợp pháp", "hợp đồng mua bán đang tranh chấp về hiệu lực"),
    WARRANTY_QUESTION.replace("Bên bán đã thành niên, đầy đủ năng lực,", "Bên mua đã thành niên, đầy đủ năng lực. Bên bán"),
    WARRANTY_QUESTION.replace("Hạn sửa đã hết.", "Hạn đăng ký hộ kinh doanh đã qua."),
    "Năm 2015, " + WARRANTY_QUESTION,
    "Ngày 12/11/2015, " + WARRANTY_QUESTION,
    WARRANTY_QUESTION.replace("đầy đủ năng lực", "không có đầy đủ năng lực"),
])
def test_warranty_conditions_keep_guidance_when_fact_missing(question):
    result = inspect_vppl(question, WARRANTY)
    assert result is None or result.answer is None


def test_no_deterministic_claim_from_absent_or_wrong_sources():
    for evidence in ((), WARRANTY[1:], [d.model_copy(update={"is_active": False}) for d in WARRANTY]):
        result = inspect_vppl(WARRANTY_QUESTION, evidence)
        assert result is None or result.answer is None


def test_third_party_tort_relies_on_actual_damage_and_returns_civil():
    result = inspect_vppl(TORT_QUESTION, TORT)
    assert result and result.category == "civil"
    assert result.fault.kind == "carelessness"
    assert_three_parts(result.answer)
    assert "cẩu thả" in result.answer and "ngoài hợp đồng" in result.answer
    assert "Điều 584" in result.answer and "Điều 586" in result.answer
    assert "động cơ" in result.answer


@pytest.mark.parametrize("question", [
    TORT_QUESTION.replace("cửa kính của hàng xóm", "cửa kính nhà mình"),
    TORT_QUESTION.replace("làm vỡ cửa kính", "suýt làm vỡ cửa kính"),
    TORT_QUESTION.replace("Không có sự kiện bất khả kháng hoặc lỗi của người bị thiệt hại.", "Thiệt hại hoàn toàn do lỗi người bị thiệt hại."),
    TORT_QUESTION.replace("31 tuổi", "13 tuổi"),
])
def test_tort_controls_do_not_assert_adult_fault_and_liability(question):
    result = inspect_vppl(question, TORT)
    assert result is None or result.answer is None


def test_hypothetical_rule_binds_omission_to_specified_sanction():
    result = inspect_vppl(HYPOTHETICAL_QUESTION, [])
    assert result and result.category == "administrative"
    assert_three_parts(result.answer)
    assert "không hành động" in result.answer
    assert "hành chính" in result.answer
    assert "cam kết" in result.answer
    assert "Điều " not in result.answer


@pytest.mark.parametrize("question", [
    HYPOTHETICAL_QUESTION.replace("không gửi cam kết để bớt công việc", "không gửi báo cáo ngân sách để bớt công việc"),
    HYPOTHETICAL_QUESTION.replace("Hạn gửi đã hết.", "Chưa đến hạn gửi."),
    HYPOTHETICAL_QUESTION.replace("Bà Liên", "Khách tham dự Liên"),
    HYPOTHETICAL_QUESTION.replace("quy định xử phạt hành chính", "chưa quy định xử phạt hành chính"),
    HYPOTHETICAL_QUESTION.replace("cố ý không gửi cam kết đúng hạn", "cố ý không gửi phiếu thu đúng hạn"),
])
def test_hypothetical_controls_do_not_assume_rule_matches(question):
    result = inspect_vppl(question, [])
    assert result is None or result.answer is None


def test_conflict_checks_require_an_explicit_contradictory_claim():
    assessment = inspect_vppl(WARRANTY_QUESTION, WARRANTY)
    assert assessment
    assert vppl_draft_conflict("Loại vi phạm là vi phạm hành chính.", assessment)
    assert vppl_draft_conflict("Loại vi phạm: dân sự. Lỗi vô ý do cẩu thả.", assessment)
    assert vppl_draft_conflict("Dạng thức: hành động. Vi phạm dân sự.", assessment)
    assert not vppl_draft_conflict("Đây là vi phạm dân sự, không phải vi phạm hành chính.", assessment)
    assert not vppl_draft_conflict("Nếu còn dữ kiện khác mới xem có vi phạm hành chính hay không.", assessment)
    assert not vppl_draft_conflict("Không có lỗi vô ý do cẩu thả. Đây là lỗi cố ý.", assessment)


def test_statute_publication_year_does_not_date_the_event():
    result = inspect_vppl(WARRANTY_QUESTION + ' Dựa theo Bộ luật Dân sự năm 2015.', WARRANTY)
    assert result and result.answer
