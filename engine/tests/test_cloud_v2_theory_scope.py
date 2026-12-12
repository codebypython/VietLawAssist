"""Protect the theoretical shortcuts from overriding material premises."""

import pytest

from VietLawAssist_Cloud_V2.backend.study_concepts import (
    answer_study_concept,
    theory_application_source,
)
from VietLawAssist_Cloud_V2.backend.study_theory import inspect_theory_application
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search


@pytest.mark.parametrize(
    "premise",
    [
        "Hiến pháp nước Bách thiết lập cả chính quyền liên bang và chính quyền bang, "
        "mỗi cấp có thẩm quyền riêng. Hãy giải thích vì sao",
        "Các tiểu bang có hiến pháp riêng. Hãy giải thích vì sao",
        "Các đơn vị lãnh thổ chỉ là đơn vị hành chính, "
        "trung ương phân quyền cho các địa phương, hãy giải thích vì sao",
    ],
)
def test_territorial_premises_require_analysis_even_with_an_elected_head(premise):
    question = (
        "Giả sử nước Bách có nguyên thủ do cử tri bầu theo nhiệm kỳ. "
        f"{premise} nước Bách là nhà nước đơn nhất hay liên bang."
    )
    assert inspect_theory_application(question, normalize_for_search(question)) is None
    assert answer_study_concept(question, "EXPLAIN") is None
    assert theory_application_source(question, "EXPLAIN") is None


def test_election_alone_retains_explanation_of_the_missing_territorial_facts():
    question = (
        "Giả sử nước Bách có nguyên thủ do cử tri bầu theo nhiệm kỳ. "
        "Hãy giải thích vì sao chưa đủ dữ kiện để xác định nước Bách là nhà nước đơn nhất hay liên bang."
    )
    answer = answer_study_concept(question, "EXPLAIN")
    assert answer and "Chưa đủ dữ kiện để xác định cấu trúc nhà nước" in answer
    assert theory_application_source(question, "EXPLAIN") == "TH_CH01_SEC05_STATE_FORMS"


def _comparison(status=""):
    return (
        "Giả sử cùng một cơ quan ký hai văn bản. "
        "Nghị quyết K đặt ra quy tắc chung áp dụng nhiều lần cho mọi tổ chức. "
        "Quyết định V căn cứ Nghị quyết K để giải quyết yêu cầu cụ thể của hợp tác xã Mai. "
        f"{status}"
        "Hãy so sánh hai văn bản theo đối tượng, phạm vi áp dụng và tác dụng pháp lý."
    )


@pytest.mark.parametrize(
    "status",
    [
        "Trước khi có hiệu lực, Quyết định V bị thu hồi. ",
        "Sau đó, Quyết định V đã hết hiệu lực. ",
        "Cơ quan ký đã đình chỉ thi hành Quyết định V. ",
        "Hiệu lực của Nghị quyết K bị đình chỉ. ",
    ],
)
def test_relevant_document_status_requires_analysis_before_describing_legal_effect(status):
    question = _comparison(status)
    assert inspect_theory_application(question, normalize_for_search(question)) is None
    assert answer_study_concept(question, "COMPARE") is None
    assert theory_application_source(question, "COMPARE") is None


@pytest.mark.parametrize("status", ["", "Về sau cơ quan ký đã thu hồi Quyết định Q. "])
def test_document_roles_remain_available_without_a_relevant_status_change(status):
    question = _comparison(status)
    answer = answer_study_concept(question, "COMPARE")
    assert answer and "**Nghị quyết K**" in answer and "**Quyết định V**" in answer
    assert theory_application_source(question, "COMPARE") == "TH_CH03_SEC04_LAW_SOURCES"
