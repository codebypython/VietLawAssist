"""Guard legal classification before rendering a safekeeping analysis."""

import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import (
    inspect_qhpl,
    qhpl_article_ids,
)
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


_SAFEKEEPING_EXCERPTS = {
    554: (
        "Hợp đồng gửi giữ tài sản là sự thỏa thuận giữa các bên, theo đó bên giữ nhận "
        "tài sản của bên gửi để bảo quản và trả lại chính tài sản đó cho bên gửi khi "
        "hết thời hạn hợp đồng, bên gửi phải trả tiền công cho bên giữ, trừ trường "
        "hợp gửi giữ không phải trả tiền công."
    ),
    555: (
        "1. Báo ngay cho bên giữ biết tình trạng tài sản và biện pháp bảo quản "
        "thích hợp đối với tài sản gửi giữ.\n"
        "2. Trả đủ tiền công, đúng thời hạn và đúng phương thức đã thỏa thuận."
    ),
    557: (
        "1. Bảo quản tài sản theo đúng thỏa thuận, trả lại tài sản cho bên gửi "
        "theo đúng tình trạng như khi nhận giữ.\n"
        "4. Phải bồi thường thiệt hại, nếu làm mất, hư hỏng tài sản gửi giữ, "
        "trừ trường hợp bất khả kháng."
    ),
    559: (
        "1. Bên giữ phải trả lại chính tài sản đã nhận và cả hoa lợi nếu có, "
        "trừ trường hợp có thỏa thuận khác.\n"
        "2. Bên giữ phải trả lại tài sản đúng thời hạn và chỉ có quyền yêu cầu "
        "bên gửi lấy lại tài sản trước thời hạn nếu có lý do chính đáng."
    ),
}


def _question(facts: str) -> str:
    return facts + " Hãy phân tích quan hệ pháp luật giữa hai bên."


def _safekeeping_evidence() -> list[RetrievedDoc]:
    return [
        RetrievedDoc(
            doc_id=f"BLDS2015_D{article}",
            doc_type="article",
            title=f"Điều {article} BLDS 2015",
            content=content,
            law_code="BLDS2015",
            article_number=article,
            effective_date="2017-01-01",
            verification_status="verified_official",
        )
        for article, content in _SAFEKEEPING_EXCERPTS.items()
    ]


@pytest.mark.parametrize("clarification", ("", " Hai bên xác nhận đây không phải là hợp đồng vay."))
def test_safekeeping_applies_to_affirmative_same_asset_return(clarification):
    question = _question(
        "Lưu đã giao 4 bao đỗ cho Trân để bảo quản. Trân không được sử dụng số đỗ "
        "và có nghĩa vụ trả lại chính 4 bao đỗ đã nhận." + clarification
    )

    result = inspect_qhpl(question, _safekeeping_evidence())

    assert qhpl_article_ids(question) == tuple(
        f"BLDS2015_D{article}" for article in _SAFEKEEPING_EXCERPTS
    )
    assert result is not None and result.reason == "safekeeping"
    assert result.answer and "hợp đồng gửi giữ tài sản" in result.answer


@pytest.mark.parametrize(
    "facts",
    (
        pytest.param(
            "Lưu đã giao 4 bao đỗ cho Trân để bảo quản trong kho trước khi sử dụng theo hợp đồng vay. "
            "Trân được sử dụng số đỗ và phải trả đỗ cùng loại, không phải trả lại chính 4 bao đỗ đã nhận.",
            id="express-loan-and-negated-return",
        ),
        pytest.param(
            "Lưu đã giao 4 bao đỗ cho Trân để bảo quản trong kho theo hợp đồng vay. "
            "Đến hạn, Lưu yêu cầu Trân trả lại chính 4 bao đỗ đã nhận.",
            id="express-loan-with-unilateral-demand",
        ),
        pytest.param(
            "Lưu đã giao 4 bao đỗ cho Trân để bảo quản. Trân được sử dụng số đỗ và chỉ phải trả đỗ cùng loại, "
            "không cần trả lại chính 4 bao đỗ đã nhận.",
            id="equivalent-return-and-negated-return",
        ),
        pytest.param(
            "Lưu đã giao 4 bao đỗ cho Trân để bảo quản. Hai bên thống nhất Trân không có nghĩa vụ "
            "phải trả lại chính 4 bao đỗ đã nhận.",
            id="negated-obligation-without-loan-facts",
        ),
        pytest.param(
            "Lưu đã giao 4 bao đỗ cho Trân để bảo quản. Hai bên thỏa thuận từ đầu Trân không cần phải "
            "trả lại chính 4 bao đỗ đã nhận.",
            id="negated-obligation-with-modal-sequence",
        ),
        pytest.param(
            "Lưu đã giao 4 bao đỗ cho Trân để bảo quản. Hai bên thỏa thuận Trân được sử dụng số đỗ và chỉ phải "
            "trả đỗ cùng loại. Sau đó Lưu yêu cầu Trân trả lại chính 4 bao đỗ đã nhận.",
            id="unilateral-demand-after-kind-repayment-agreement",
        ),
    ),
)
def test_safekeeping_does_not_override_conflicting_facts(facts):
    question = _question(facts)

    assert not qhpl_article_ids(question)
    assert inspect_qhpl(question, _safekeeping_evidence()) is None
