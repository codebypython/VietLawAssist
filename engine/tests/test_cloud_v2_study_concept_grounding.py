"""Ground comparisons and general explanations in the reviewed statute catalog."""

import pytest

from VietLawAssist_Cloud_V2.backend.study_concepts import (
    answer_study_concept,
    study_concept_context,
    study_concept_sources,
)


MODE = "GENERAL_THEORY"


def test_capacity_comparison_uses_representation_below_six():
    question = (
        "Phân biệt năng lực hành vi dân sự và năng lực pháp luật dân sự theo BLDS 2015. "
        "Lấy một trường hợp minh họa việc vẫn có quyền dân sự mà chưa thể tự mình xác lập giao dịch."
    )
    answer = answer_study_concept(question, MODE)

    assert answer
    for number in (16, 19, 21):
        assert f"Điều {number} BLDS 2015" in answer
    assert "chưa đủ 6 tuổi" in answer
    assert "người đại diện theo pháp luật xác lập và thực hiện" in answer
    assert "chưa đủ 15 tuổi" in answer and "nhu cầu sinh hoạt hằng ngày" in answer
    assert "nhận di sản" in answer


def test_security_comparison_accepts_a_list_of_complete_criteria_questions():
    question = (
        "Đối chiếu ký quỹ và ký cược theo BLDS 2015. Ai giữ tài sản bảo đảm? "
        "Bảo đảm nghĩa vụ nào và xử lý ra sao khi vi phạm? Cho ví dụ minh họa."
    )
    answer = answer_study_concept(question, MODE)

    assert answer
    for fragment in (
        "Điều 330 BLDS 2015",
        "Điều 329 BLDS 2015",
        "tài khoản phong tỏa tại một tổ chức tín dụng",
        "sau khi trừ chi phí dịch vụ",
        "trả lại động sản thuê",
        "sau khi trả tiền thuê",
        "không còn để trả lại",
    ):
        assert fragment in answer
    assert study_concept_sources(question, MODE)[:2] == (("BLDS2015", 330), ("BLDS2015", 329))


def test_possession_explanation_distinguishes_control_title_and_presumption():
    question = (
        "Giải thích mối quan hệ giữa chiếm hữu và quyền sở hữu theo BLDS 2015. Lấy ví dụ."
    )
    answer = answer_study_concept(question, MODE)

    assert answer
    for number in (158, 165, 179, 184, 188):
        assert f"Điều {number} BLDS 2015" in answer
    assert "nắm giữ, chi phối tài sản một cách trực tiếp hoặc gián tiếp" in answer
    assert "suy đoán" in answer and "chứng minh" in answer
    assert "cho thuê máy in" in answer and "hợp đồng thuê" in answer


def test_validity_explanation_checks_each_condition_and_gives_legal_counterexample():
    question = (
        "Giải thích điều kiện có hiệu lực của giao dịch dân sự theo Điều 117 BLDS 2015. "
        "Nêu một phản ví dụ ngắn."
    )
    answer = answer_study_concept(question, MODE)

    assert answer
    for fragment in (
        "Điều 117 BLDS 2015",
        "năng lực pháp luật dân sự và năng lực hành vi dân sự phù hợp",
        "hoàn toàn tự nguyện",
        "không vi phạm điều cấm của luật",
        "không trái đạo đức xã hội",
        "khi luật có quy định",
        "Điều 127 BLDS 2015",
        "yêu cầu Tòa án tuyên bố",
    ):
        assert fragment in answer


def test_an_authentic_signature_alone_does_not_establish_validity():
    question = (
        "Có người khẳng định chữ ký trên văn bản là xác thực nên hợp đồng đương nhiên có hiệu lực. "
        "Hãy nêu các điều kiện theo Điều 117 BLDS 2015. Cho phản ví dụ."
    )
    answer = answer_study_concept(question, MODE)

    assert answer
    assert "hoàn toàn tự nguyện" in answer
    assert "Điều 127 BLDS 2015" in answer
    applied = f"Hợp đồng thuê của tôi đang có tranh chấp. {question}"
    assert answer_study_concept(applied, MODE) is None
    assert study_concept_context(applied, MODE)


def test_context_finds_independent_basis_of_compensation_without_a_contract():
    question = (
        "Vì sao hai người chưa giao kết hợp đồng mà một người vẫn phải bồi thường thiệt hại? "
        "Giải thích và nêu một ngoại lệ."
    )
    context = study_concept_context(question, MODE)

    assert context
    assert "Khoản 5 Điều 275 BLDS 2015" in context
    assert "Khoản 2 Điều 584 BLDS 2015" in context
    assert "hoàn toàn do lỗi của bên bị thiệt hại" in context
    assert "trừ trường hợp có thỏa thuận khác hoặc luật có quy định khác" in context
    assert "không thể lường trước" in context and "không thể khắc phục" in context
    assert study_concept_sources(question, MODE)[:2] == (("BLDS2015", 584), ("BLDS2015", 275))


def test_an_unsigned_replacement_does_not_imply_absence_of_a_contract():
    question = "Vì sao phải bồi thường thiệt hại do chậm thực hiện hợp đồng dù chưa ký hợp đồng mới?"
    assert study_concept_context(question, MODE) is None


def test_equality_explanation_uses_constitutional_text_and_outcome_distinction():
    question = "Giải thích ý nghĩa của nguyên tắc bình đẳng trước pháp luật theo Hiến pháp năm 2013. Cho ví dụ."
    answer = answer_study_concept(question, MODE)

    assert answer
    assert "Khoản 1 Điều 16 Hiến pháp 2013" in answer
    assert "Khoản 2 Điều 16 Hiến pháp 2013" in answer
    assert "không ai bị phân biệt đối xử" in answer.lower()
    assert "cùng tiêu chí tuyển sinh" in answer and "kết quả khác nhau" in answer
    assert study_concept_sources(question, MODE) == (("HP2013", 16),)


@pytest.mark.parametrize(
    "question",
    [
        "Phân biệt ký quỹ và ký cược. Ai giữ tài sản bảo đảm nếu bên thuê bị mất xe tại nhà?",
        "Phân biệt năng lực hành vi dân sự và năng lực pháp luật dân sự. Nêu trường hợp bé 8 tuổi tự bán xe.",
        "Giải thích điều kiện có hiệu lực của giao dịch dân sự. Cho ví dụ và kết luận giấy mua nhà của tôi.",
        "Giải thích chiếm hữu tài sản trong giao dịch của bên bán và bên mua căn hộ.",
    ],
)
def test_general_explanations_leave_case_facts_for_application(question):
    assert answer_study_concept(question, MODE) is None
    assert study_concept_context(question, MODE)


def test_equality_context_survives_a_following_request_to_distinguish_outcomes():
    question = (
        "Giải thích bình đẳng trước pháp luật theo Hiến pháp 2013. "
        "Phân biệt nguyên tắc đó với việc mọi thí sinh được nhận cùng điểm số."
    )
    assert answer_study_concept(question, MODE) is None
    assert study_concept_sources(question, MODE) == (("HP2013", 16),)


def test_explicit_constitutional_version_is_respected():
    question = "Giải thích bình đẳng trước pháp luật theo Hiến pháp năm 1992."
    assert answer_study_concept(question, MODE) is None
    assert study_concept_context(question, MODE) is None


@pytest.mark.parametrize(
    ("question", "left", "right"),
    [
        ("Đối chiếu quy phạm pháp luật với quan hệ pháp luật theo bản chất, phạm vi và ví dụ.",
         "Quy phạm pháp luật", "Quan hệ pháp luật"),
        ("Phân biệt QHPL và QPPL về phạm vi và bản chất. Cho ví dụ.",
         "Quan hệ pháp luật", "Quy phạm pháp luật"),
    ],
)
def test_rule_and_relationship_comparison_uses_one_linked_example(question, left, right):
    answer = answer_study_concept(question, MODE)

    assert answer
    assert f"| Tiêu chí | {left} | {right} |" in answer
    assert "quy tắc xử sự chung" in answer
    assert "quyền và nghĩa vụ" in answer
    assert "sự kiện pháp lý" in answer
    assert "thuê máy chiếu" in answer and "trả tiền thuê" in answer
    assert "Khái niệm và cơ cấu quy phạm pháp luật" in answer
    assert "Điều kiện phát sinh và thành phần của quan hệ pháp luật" in answer


@pytest.mark.parametrize(
    "question",
    [
        "Không so sánh quy phạm pháp luật và quan hệ pháp luật.",
        "So sánh quy phạm đạo đức với quan hệ pháp luật.",
        "So sánh QPPL với QHPL rồi giải quyết hợp đồng thuê của tôi.",
    ],
)
def test_rule_and_relationship_comparison_remains_scoped(question):
    assert answer_study_concept(question, MODE) is None


@pytest.mark.parametrize("terms", ["đặt cọc và bảo lãnh", "bảo lãnh với đặt cọc"])
def test_apply_security_rules_to_a_prospective_lease(terms):
    question = (
        f"Đối chiếu {terms} theo BLDS 2015. Xét tình huống dự kiến giao kết hợp đồng thuê văn phòng. "
        "Phân biệt chủ thể, cách bảo đảm và hậu quả khi nghĩa vụ được bảo đảm không được thực hiện."
    )
    answer = answer_study_concept(question, MODE)

    assert answer
    assert "thuê văn phòng" in answer
    assert "trả lại khoản cọc và trả thêm một khoản bằng giá trị cọc" in answer
    assert "trừ khi có thỏa thuận khác" in answer
    assert "bên dự định thuê từ chối giao kết" in answer
    assert "đến hạn" in answer and "phạm vi cam kết" in answer
    assert "Điều 328 BLDS 2015" in answer and "Điều 335 BLDS 2015" in answer


@pytest.mark.parametrize("reverse", [False, True])
def test_apply_payment_rules_to_alternative_agreements(reverse):
    options = ["nếu mỗi người chỉ trả phần riêng", "nếu họ có nghĩa vụ liên đới"]
    if reverse:
        options.reverse()
    question = (
        "Hai người cùng phải thanh toán tiền thuê dụng cụ cho bên cho thuê. "
        f"Hãy đối chiếu {options[0]} với {options[1]}. "
        "Bên cho thuê được yêu cầu ai, và nếu một người đã trả hết trong trường hợp liên đới thì sao?"
    )
    answer = answer_study_concept(question, MODE)

    assert answer
    order = ("Nghĩa vụ liên đới", "Nghĩa vụ riêng rẽ") if reverse else ("Nghĩa vụ riêng rẽ", "Nghĩa vụ liên đới")
    assert f"| Tiêu chí | {order[0]} | {order[1]} |" in answer
    assert "Khoản 1 Điều 288 BLDS 2015" in answer and "Khoản 2 Điều 288 BLDS 2015" in answer
    assert "Bên cho thuê có thể yêu cầu mỗi người trả đúng phần riêng" in answer
    assert "yêu cầu bất kỳ người có nghĩa vụ liên đới nào trả toàn bộ" in answer
    assert "nếu một người đã trả thay hoặc trả vượt phần của mình" in answer


@pytest.mark.parametrize("reverse", [False, True])
def test_explain_two_attitudes_to_the_same_foreseen_risk(reverse):
    terms = ["lỗi cố ý gián tiếp", "lỗi vô ý vì quá tự tin"]
    if reverse:
        terms.reverse()
    question = (
        "Giả sử người vận hành thấy trước nguy cơ thiết bị có thể gây thiệt hại. "
        f"Hãy phân biệt {terms[0]} với {terms[1]} về lý trí và ý chí. "
        "Nêu hai cách diễn giải thái độ đối với hậu quả. Dựa trên BLHS 2015."
    )
    answer = answer_study_concept(question, MODE)

    assert answer
    assert "Khoản 2 Điều 10 BLHS 2015" in answer and "Khoản 1 Điều 11 BLHS 2015" in answer
    assert "người vận hành" in answer
    assert "có ý thức để mặc" in answer
    assert "đánh giá quá cao hiệu quả của biện pháp phòng ngừa đã thực hiện" in answer


@pytest.mark.parametrize(
    "question",
    [
        "So sánh đặt cọc với bảo lãnh. Xét tình huống chuẩn bị ký hợp đồng thuê văn phòng nhưng bên thuê bị cưỡng ép.",
        "Hai người phải trả 3 triệu cho bên cho thuê. So sánh nghĩa vụ riêng rẽ với nghĩa vụ liên đới. "
        "Một người đã trả hơn phần của mình thì có đòi đúng 2 triệu được không?",
        "Giả sử người vận hành thấy trước nguy cơ thiết bị có thể gây thiệt hại. "
        "Phân biệt lỗi cố ý gián tiếp và vô ý vì quá tự tin. Hãy xác định lỗi của người đó.",
        "Hai người phải trả tiền thuê dụng cụ cho bên cho thuê. "
        "So sánh nếu mỗi người chỉ trả phần riêng với nếu họ có nghĩa vụ liên đới. "
        "Bên bán được đòi ai?",
        "Hai người phải trả tiền thuê dụng cụ cho bên cho thuê. "
        "So sánh nếu mỗi người chỉ trả phần riêng với nếu họ có nghĩa vụ liên đới. "
        "Bên cho thuê được đòi ai, và nếu một người đã trả hết trong trường hợp riêng rẽ thì sao?",
    ],
)
def test_comparison_examples_do_not_decide_unresolved_facts(question):
    assert answer_study_concept(question, MODE) is None
    assert study_concept_context(question, MODE)
