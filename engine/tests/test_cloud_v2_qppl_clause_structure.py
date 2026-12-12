"""Generalized statutory clause analysis with scope and semantic controls."""

import pytest

from VietLawAssist_Cloud_V2.backend.qppl_rules import inspect_qppl, matches_exact_qppl_answer
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


def analyze(content, *, number=206, law="BLDS 2015", code="BLDS2015", clause=1, quote="", **kwargs):
    scope = f"khoản {clause} " if clause is not None else ""
    query = f"Phân tích cơ cấu quy phạm tại {scope}Điều {number} {law}." + quote
    doc = RetrievedDoc(
        doc_id=f"{code}_D{number}", doc_type="article", title=f"Điều {number}. Điều khoản",
        law_code=code, article_number=number, law_name=law, exact_match=True, content=content,
        verification_status=kwargs.pop("verification_status", "verified_official"), **kwargs,
    )
    result = inspect_qppl(query, [doc])
    if result.outcome == "answer":
        assert matches_exact_qppl_answer(query, [doc], result.answer)
    return result


def parts(decision):
    assert decision.outcome == "answer", decision
    return decision.answer.split("\n\n")


def test_unumbered_article_bounds_right_and_condition():
    decision = analyze(
        "Khi việc sử dụng tài sản bị cản trở, chủ sở hữu có quyền yêu cầu người cản trở chấm dứt hành vi.",
        clause=None,
    )
    _, condition, _, disposition, _, sanction, ref = parts(decision)
    assert condition == "Khi việc sử dụng tài sản bị cản trở."
    assert disposition == "Chủ sở hữu có quyền yêu cầu người cản trở chấm dứt hành vi."
    assert "không nêu chế tài trực tiếp" in sanction
    assert ref == "**Căn cứ:** Điều 206 BLDS 2015."


def test_labor_right_and_points_are_one_disposition():
    decision = analyze(
        "Khoản 1. Người lao động có quyền đơn phương chấm dứt hợp đồng lao động nhưng phải báo trước "
        "cho người sử dụng lao động:\n"
        "a) Ít nhất 45 ngày nếu làm việc theo hợp đồng lao động không xác định thời hạn;\n"
        "b) Ít nhất 30 ngày nếu làm việc theo hợp đồng lao động xác định thời hạn có thời hạn từ 12 tháng đến 36 tháng;\n"
        "c) Ít nhất 03 ngày làm việc nếu làm việc theo hợp đồng lao động xác định thời hạn có thời hạn dưới 12 tháng.",
        number=35, law="Bộ luật Lao động 2019", code="BLLD2019",
    )
    _, condition, heading, disposition, _, sanction, ref = parts(decision)
    assert "Người lao động" in condition
    assert heading == "**Quy định**"
    assert "có quyền đơn phương" in disposition and "phải báo trước" in disposition
    assert all(s in disposition for s in ("45 ngày", "30 ngày", "03 ngày làm việc"))
    assert "không nêu chế tài trực tiếp" in sanction
    assert "Điều 35" in ref


def test_penal_alternatives_stay_in_the_antecedent():
    result = analyze(
        "Khoản 1. Người nào trộm cắp tài sản của người khác trị giá từ 2.000.000 đồng đến dưới 50.000.000 đồng "
        "hoặc dưới 2.000.000 đồng nhưng thuộc một trong các trường hợp sau đây, thì bị phạt cải tạo không giam giữ "
        "đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm:\n"
        "a) Đã bị xử phạt vi phạm hành chính về hành vi chiếm đoạt tài sản mà còn vi phạm;\n"
        "b) Làm tài sản đó mất khả năng sử dụng.",
        number=173, code="BLHS2015", law="BLHS 2015",
    )
    _, condition, heading, disposition, _, sanction, _ = parts(result)
    assert "hoặc dưới 2.000.000 đồng nhưng thuộc một trong" in condition
    assert "Đã bị xử phạt vi phạm hành chính" in condition
    assert heading == "**Quy định (ngầm định)**" and disposition.startswith("Cấm")
    assert "phạt tù" not in disposition and "phạt tù từ 06 tháng đến 03 năm" in sanction


def test_administrative_penalty_first_keeps_actor_and_all_points():
    decision = analyze(
        "Khoản 2. Phạt tiền từ 400.000 đồng đến 600.000 đồng đối với người điều khiển xe "
        "thực hiện một trong các hành vi sau đây:\na) Không chấp hành vạch kẻ đường;\nb) Chuyển hướng không báo hiệu.",
        number=10, clause=2, code="ND1682024", law="Nghị định 168/2024/NĐ-CP",
    )
    _, condition, heading, disposition, _, sanction, _ = parts(decision)
    assert "người điều khiển xe" in condition.lower()
    assert "vạch kẻ đường" in condition and "Chuyển hướng không báo hiệu" in condition
    assert heading == "**Quy định (ngầm định)**" and "400.000" not in disposition
    assert sanction == "Phạt tiền từ 400.000 đồng đến 600.000 đồng."


def test_remediation_keeps_condition_exceptions_and_person():
    decision = analyze(
        "Khoản 1. Trường hợp có thiệt hại do vi phạm nghĩa vụ gây ra thì bên có nghĩa vụ phải bồi thường "
        "toàn bộ thiệt hại, trừ trường hợp có thỏa thuận khác hoặc luật có quy định khác.",
        number=360,
    )
    _, condition, heading, disposition, _, sanction, _ = parts(decision)
    assert "thiệt hại do vi phạm nghĩa vụ gây ra" in condition
    assert heading == "**Quy định (ngầm định)**" and "thực hiện đúng nghĩa vụ" in disposition
    assert "Bên có nghĩa vụ phải bồi thường toàn bộ" in sanction
    assert "thỏa thuận khác hoặc luật có quy định khác" in sanction


def test_statutory_invalidity_is_an_effect_and_preserves_the_exception():
    decision = analyze(
        "Giao dịch dân sự không có một trong các điều kiện được quy định tại Điều 117 của Bộ luật này "
        "thì vô hiệu, trừ trường hợp Bộ luật này có quy định khác.", number=122, clause=None,
    )
    _, condition, heading, disposition, _, sanction, ref = parts(decision)
    assert "Điều 117" in condition and "Điều 122" in ref
    assert heading == "**Quy định**" and "cấm" not in disposition.lower()
    assert "vô hiệu, trừ trường hợp bộ luật này có quy định khác" in sanction.casefold()


def test_status_effect_in_a_validity_rule_does_not_invent_a_sanction():
    decision = analyze(
        "Khoản 1. Trường hợp giao dịch dân sự vô hiệu nhưng đối tượng của giao dịch là tài sản không phải đăng ký "
        "đã được chuyển giao cho người thứ ba ngay tình thì giao dịch được xác lập, thực hiện với người thứ ba "
        "vẫn có hiệu lực, trừ trường hợp quy định tại Điều 167 của Bộ luật này.",
        number=133,
    )
    _, condition, heading, disposition, _, sanction, _ = parts(decision)
    assert "người thứ ba ngay tình" in condition
    assert heading == "**Quy định**" and "vẫn có hiệu lực" in disposition
    assert "không nêu chế tài trực tiếp" in sanction


def test_provision_compares_several_condition_outcome_pairs():
    decision = analyze(
        "Khoản 2. Trường hợp hợp đồng được thực hiện thì tài sản đặt cọc được trả lại cho bên đặt cọc; "
        "nếu bên đặt cọc từ chối thực hiện hợp đồng thì tài sản đặt cọc thuộc về bên nhận đặt cọc; "
        "nếu bên nhận đặt cọc từ chối thực hiện hợp đồng thì phải trả cho bên đặt cọc tài sản đặt cọc "
        "và một khoản tiền tương đương giá trị tài sản đặt cọc, trừ trường hợp có thỏa thuận khác.",
        number=328, clause=2,
    )
    _, condition, heading, disposition, _, sanction, _ = parts(decision)
    assert all(s in condition for s in ("hợp đồng được thực hiện", "bên đặt cọc từ chối", "bên nhận đặt cọc từ chối"))
    assert heading == "**Quy định**" and "được trả lại cho bên đặt cọc" in disposition
    assert "bên đặt cọc từ chối" in sanction.lower() and "thuộc về bên nhận đặt cọc" in sanction
    assert "bên nhận đặt cọc từ chối" in sanction.lower() and "tương đương giá trị" in sanction
    assert "trừ trường hợp có thỏa thuận khác" in sanction


@pytest.mark.parametrize("content", [
    "Khoản 1. Giao dịch có hiệu lực khi có đủ các điều kiện sau đây:\na) Hoàn toàn tự nguyện;",
    "Khoản 1. Người nào vi phạm thì bị phạt tiền từ 100.000 đồng đến 300.000 đồng:\na) Che giấu hồ sơ",
    "Khoản 1. Khi các bên nộp hồ sơ thì ...",
    "Khoản 1. Tòa án không áp dụng hình phạt bổ sung. 2. Tòa án phải áp dụng phạt tiền.",
    "Khoản 1. Người nhận cọc phải bồi thường",
    "Khoản 1. Bên có quyền xử lý tài sản trong các trường hợp sau đây:\na) Vi phạm nghĩa vụ.",
])
def test_unbound_incomplete_or_mixed_scope_is_not_certified(content):
    assert analyze(content).outcome == "clarification"


def test_visual_mismatch_or_inactive_source_keeps_gate():
    s = "Khoản 1. Khi cần tài liệu, công dân có quyền yêu cầu cung cấp thông tin."
    assert analyze(s, quote=" “Chủ tọa có quyền giữ người.”").reason == "quote_mismatch"
    assert analyze(s, is_active=False).reason == "inactive"


def test_relief_from_compensation_stays_in_disposition():
    result = analyze(
        "Khoản 2. Trường hợp bên có nghĩa vụ vi phạm nghĩa vụ do sự kiện bất khả kháng "
        "thì không phải bồi thường, trừ trường hợp có thỏa thuận khác hoặc luật có quy định khác.",
        number=351, clause=2,
    )
    _, _, heading, disposition, _, sanction, _ = parts(result)
    assert heading == "**Quy định**"
    assert "không phải bồi thường" in disposition.casefold()
    assert "không nêu chế tài trực tiếp" in sanction


def test_statutory_registration_and_linked_status_effect():
    decision = analyze(
        "Khoản 1. Việc kết hôn phải được đăng ký và do cơ quan nhà nước có thẩm quyền thực hiện theo "
        "quy định của Luật này và pháp luật về hộ tịch. Hôn nhân không được đăng ký theo quy định "
        "tại khoản này thì không có giá trị pháp lý.",
        number=9, code="HNGD2014", law="Luật Hôn nhân và gia đình 2014",
    )
    _, condition, heading, disposition, _, sanction, _ = parts(decision)
    assert "Việc kết hôn" in condition
    assert heading == "**Quy định**" and "phải được đăng ký" in disposition
    assert "Hôn nhân không được đăng ký" in sanction and "không có giá trị pháp lý" in sanction


def test_whole_article_does_not_combine_numbered_clauses_from_different_scopes():
    assert analyze(
        "1. Người lao động phải báo trước.\n2. Người sử dụng lao động có quyền yêu cầu cung cấp thông tin.",
        clause=None,
    ).reason == "scope"


def test_optional_remedy_is_not_reported_as_mandatory():
    result = analyze(
        "Khoản 1. Trường hợp bên có nghĩa vụ vi phạm nghĩa vụ thì bên có quyền có thể yêu cầu bồi thường.",
        number=351,
    )
    _, _, heading, disposition, _, sanction, _ = parts(result)
    assert heading == "**Quy định**" and "có thể yêu cầu bồi thường" in disposition
    assert "không nêu chế tài trực tiếp" in sanction


def test_unverified_abridged_list_is_not_certified():
    decision = analyze(
        "Khoản 1. Người lao động phải thông báo trước:\na) 45 ngày khi có điều kiện thứ nhất;\n"
        "b) 30 ngày khi có điều kiện thứ hai.",
        code="BLLD2019", law="Bộ luật Lao động 2019", verification_status="curated_unverified",
    )
    assert decision.outcome == "clarification"
