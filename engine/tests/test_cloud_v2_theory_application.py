"""Exercise theory from a hypothetical premise and its requested inference."""

import pytest

from VietLawAssist_Cloud_V2.backend.study_concepts import answer_study_concept, theory_application_source


def test_elected_head_does_not_settle_territorial_structure():
    question = (
        "Giả sử nguyên thủ do cử tri bầu theo nhiệm kỳ. "
        "Giải thích vì sao dữ kiện đó chưa đủ để suy ra nhà nước đơn nhất hay liên bang. "
        "Cần hỏi thêm gì về các đơn vị lãnh thổ?"
    )
    answer = answer_study_concept(question, "GENERAL_THEORY")
    assert answer
    assert "tổ chức, thành lập và quan hệ giữa các cơ quan quyền lực tối cao" in answer
    assert "gợi dấu hiệu" in answer
    assert "địa vị thành viên" in answer
    assert "thẩm quyền lập pháp" in answer
    assert "hiến pháp chung" in answer.lower()
    assert "phân cấp" in answer.lower()
    assert "Chương 1" in answer
    assert theory_application_source(question, "GENERAL_THEORY") == "TH_CH01_SEC05_STATE_FORMS"


def test_hereditary_head_also_leaves_territorial_structure_open():
    question = (
        "Người đứng đầu quốc gia lên ngôi theo nguyên tắc thế tập. "
        "Có thể suy ra đây là liên bang hay nhà nước đơn nhất không?"
    )
    answer = answer_study_concept(question, "FREE_CHAT")
    assert answer
    assert "chính thể quân chủ" in answer
    assert "địa vị thành viên" in answer


def test_legal_document_roles_follow_content_instead_of_order_and_name():
    question = (
        "Giả sử cùng một cơ quan có thẩm quyền ban hành hai quyết định. "
        "Quyết định X căn cứ quyết định Y để giải quyết một vụ việc của tổ chức M. "
        "Quyết định Y quy định quy tắc chung áp dụng nhiều lần cho mọi tổ chức thuộc phạm vi điều chỉnh. "
        "Giải thích khác biệt về phạm vi, đối tượng và tác dụng của hai quyết định. "
        "Cùng cơ quan ký thì phân biệt thế nào?"
    )
    answer = answer_study_concept(question, "GENERAL_THEORY")
    assert answer
    assert "**Quyết định Y**" in answer and "**Quyết định X**" in answer
    assert "văn bản quy phạm pháp luật" in answer
    assert "quyết định áp dụng pháp luật cá biệt" in answer
    assert "đúng thẩm quyền, hình thức, trình tự và thủ tục" in answer
    assert "hệ quả" in answer.lower() and "kéo dài" in answer
    assert "Chương 3" in answer
    assert theory_application_source(question, "GENERAL_THEORY") == "TH_CH03_SEC04_LAW_SOURCES"


@pytest.mark.parametrize(
    "question",
    [
        "Giả sử nguyên thủ do cử tri bầu theo nhiệm kỳ. Cơ quan nào quyết định bầu cử?",
        "Quốc gia này có phải liên bang hay đơn nhất theo Hiến pháp Hoa Kỳ?",
        "Căn cứ liên bang hay nhà nước đơn nhất, có thể suy ra người đứng đầu do bầu theo nhiệm kỳ không?",
        "Giả sử người đứng đầu quốc gia được bầu theo nhiệm kỳ. "
        "Nước đó có bang thành viên được hiến pháp liên bang bảo đảm thẩm quyền lập pháp. "
        "Giải thích có phải đơn nhất hay liên bang.",
        "Văn bản A quy định quy tắc chung áp dụng nhiều lần cho mọi doanh nghiệp. "
        "Văn bản B cũng quy định quy tắc chung áp dụng nhiều lần cho mọi doanh nghiệp. "
        "Giải thích khác biệt về đối tượng của hai văn bản.",
        "Văn bản A đặt quy tắc chung áp dụng nhiều lần cho mọi tổ chức. "
        "Văn bản B căn cứ văn bản A để giải quyết một hồ sơ của bà An. "
        "Tôi có thể khiếu nại quyết định B bằng thủ tục nào?",
        "Giả sử có hai văn bản. Văn bản A đặt quy tắc chung áp dụng nhiều lần cho mọi tổ chức. "
        "Văn bản B căn cứ văn bản C để giải quyết một hồ sơ của bà An. "
        "Phân biệt hai văn bản đã nêu.",
    ],
)
def test_incomplete_or_different_requests_stay_with_general_analysis(question):
    assert answer_study_concept(question, "GENERAL_THEORY") is None
    assert theory_application_source(question, "GENERAL_THEORY") is None


@pytest.mark.parametrize(("rule","decision","topic","case"), [
    ("F", "L", "hạn nộp hồ sơ", "xác định hồ sơ của chị Lệ có đúng hạn hay không"),
    ("III", "I", "giờ đăng ký", "chấp thuận một yêu cầu đăng ký cụ thể của tổ chức Minh An"),
    ("7", "2", "thời gian tiếp nhận", "giải quyết tình trạng đúng hạn của duy nhất hồ sơ của anh Khải"),
])
def test_decision_link_identifies_the_concrete_effect(rule, decision, topic, case):
    question = (
        f"Giả sử một cơ quan ban hành hai văn bản. Văn bản {decision} căn cứ văn bản {rule} để {case}. "
        f"Văn bản {rule} đặt quy tắc chung về {topic}, áp dụng nhiều lần cho mọi cá nhân. "
        "Giải thích khác biệt về phạm vi, đối tượng và tác dụng, dù cùng một cơ quan ký."
    )
    answer = answer_study_concept(question, "GENERAL_THEORY")
    assert answer
    assert case in answer
    assert answer.index(f"**Văn bản {rule}**") < answer.index(f"**Văn bản {decision}**")
    assert theory_application_source(question, "GENERAL_THEORY") == "TH_CH03_SEC04_LAW_SOURCES"


@pytest.mark.parametrize("decision", [
    "Chỉ thị S căn cứ nghị quyết R để giải quyết hồ sơ duy nhất của bà Tú.",
    "Chỉ thị S căn cứ quyết định R và văn bản U để giải quyết hồ sơ duy nhất của bà Tú.",
    "Chỉ thị S căn cứ quyết định R để giải quyết hồ sơ duy nhất của bà Tú hay của bà Thu.",
])
def test_decision_link_requires_an_unambiguous_referenced_rule_and_case(decision):
    question = (
        "Giả sử cùng một cơ quan ban hành hai văn bản. Quyết định R đặt quy tắc chung "
        f"và áp dụng nhiều lần cho mọi tổ chức. {decision} Phân biệt hai văn bản."
    )
    assert answer_study_concept(question, "GENERAL_THEORY") is None
