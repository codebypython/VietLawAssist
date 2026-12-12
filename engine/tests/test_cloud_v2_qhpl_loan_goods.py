"""Exercise the public facts and evidence boundaries of a direct goods loan."""

import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import inspect_qhpl, qhpl_article_ids
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


_ARTICLES = {
    463: (
        "Hợp đồng vay tài sản là sự thỏa thuận giữa các bên, theo đó bên cho vay "
        "giao tài sản cho bên vay; khi đến hạn trả, bên vay phải hoàn trả cho bên "
        "cho vay tài sản cùng loại theo đúng số lượng, chất lượng và chỉ phải trả "
        "lãi nếu có thỏa thuận hoặc pháp luật có quy định."
    ),
    464: "Bên vay trở thành chủ sở hữu tài sản vay kể từ thời điểm nhận tài sản đó.",
    465: (
        "1. Giao tài sản cho bên vay đầy đủ, đúng chất lượng, số lượng vào thời "
        "điểm và địa điểm đã thỏa thuận."
    ),
    466: (
        "1. Bên vay tài sản là tiền thì phải trả đủ tiền khi đến hạn; nếu tài sản "
        "là vật thì phải trả vật cùng loại đúng số lượng, chất lượng, trừ trường hợp "
        "có thỏa thuận khác."
    ),
}
_IDS = tuple(f"BLDS2015_D{article}" for article in _ARTICLES)
_LOAN = (
    "Thủy đã giao cho Hoàng 30 kg hạt bí hạng 2. Hai bên thỏa thuận Hoàng được dùng "
    "hết số hạt và phải trả đủ 30 kg hạt bí hạng 2 sau một tuần."
)


def _question(facts):
    return facts + " Hãy phân tích quan hệ pháp luật giữa hai bên."


def _doc(article, **overrides):
    fields = {
        "doc_id": f"BLDS2015_D{article}",
        "doc_type": "article",
        "title": f"Điều {article} BLDS 2015",
        "content": _ARTICLES[article],
        "law_code": "BLDS2015",
        "article_number": article,
        "effective_date": "2017-01-01",
        "verification_status": "verified_official",
    }
    fields.update(overrides)
    return RetrievedDoc(**fields)


@pytest.mark.parametrize(
    ("facts", "lender", "borrower", "asset"),
    (
        (_LOAN, "Thủy", "Hoàng", "30 kg hạt bí hạng 2"),
        (
            "Thu Phương đã nhận từ Nhật Minh 3 lít mật mía hạng A theo thỏa thuận vay. "
            "Thu Phương phải trả đủ 3 lít mật mía hạng A cùng chất lượng sau ba ngày. Hai bên không "
            "thỏa thuận về lãi.",
            "Nhật Minh", "Thu Phương", "3 lít mật mía hạng A",
        ),
        (
            "Ông Khải đã giao 5 kg vừng rang loại A cho bà Lê vay. Bà Lê phải trả "
            "5 kg vừng rang loại A trong hai tuần, không cần phải trả lại chính số vừng đã nhận.",
            "Ông Khải", "bà Lê", "5 kg vừng rang loại A",
        ),
    ),
)
def test_identifies_direct_loan_with_named_parties_and_verified_law(facts, lender, borrower, asset):
    question = _question(facts)
    result = inspect_qhpl(question, [_doc(article) for article in _ARTICLES])

    assert qhpl_article_ids(question) == _IDS
    assert result is not None and result.reason == "loan_goods" and result.answer
    assert result.source_ids == _IDS
    answer = result.answer
    for term in (lender, borrower, asset, "Điều 463", "Điều 464", "Điều 465", "Điều 466"):
        assert term in answer
    assert "chủ sở hữu" in answer
    assert "từ khi nhận" in answer
    assert "cùng loại" in answer
    assert "chất lượng" in answer


@pytest.mark.parametrize(
    "facts",
    (
        _LOAN.replace("Hoàng được dùng hết số hạt và phải trả", "Hoàng không phải trả"),
        _LOAN.replace("Hoàng được dùng hết số hạt và phải trả", "Hải phải trả"),
        _LOAN.replace("Thủy đã giao", "Thủy sẽ giao"),
        _LOAN.replace("30 kg hạt bí hạng 2 sau", "30 kg lúa hạng 2 sau"),
        _LOAN.replace("30 kg hạt bí hạng 2 sau", "25 kg hạt bí hạng 2 sau"),
        _LOAN.replace("30 kg hạt bí hạng 2 sau", "30 kg hạt bí hạng 1 sau"),
        _LOAN.replace("30 kg hạt bí hạng 2 sau", "chính số hạt đã nhận sau"),
        _LOAN.replace("30 kg hạt bí hạng 2", "300.000 đồng"),
        "Thủy đã giao cho Hoàng 30 kg hạt bí hạng 2. Hoàng tay không lúc nhận và "
        "không có nghĩa vụ phải trả lại chính số hạt ban đầu.",
        _LOAN + " Đến hạn Hoàng chưa trả đủ và Thủy yêu cầu lãi chậm trả.",
        _LOAN + " Hoàng không thể trả vật và Thủy đồng ý nhận tiền thay số hạt.",
        _LOAN + " Hoàng nói hai bên chưa đồng ý điều kiện hoàn trả.",
        _LOAN + " Khi nhận hạt Hoàng phát hiện hạt không đạt chất lượng.",
        _LOAN + " Hai bên sau đó đã sửa thỏa thuận, Hoàng phải trả lại chính số hạt.",
        _LOAN.replace("được dùng", "không được dùng") + " Thủy giao hạt để giữ nguyên niêm phong.",
    ),
)
def test_avoids_direct_loan_with_conflicting_or_incomplete_facts(facts):
    question = _question(facts)

    assert qhpl_article_ids(question) != _IDS
    result = inspect_qhpl(question, [_doc(article) for article in _ARTICLES])
    assert result is None or result.reason != "loan_goods"


@pytest.mark.parametrize(
    "overrides",
    (
        {"verification_status": "unverified"},
        {"is_active": False},
        {"effective_date": "2016-01-01"},
        {"doc_id": "BLDS2015_D468"},
        {"content": "Bên vay phải hoàn trả tài sản."},
    ),
)
def test_requires_verified_article_with_relevant_text(overrides):
    question = _question(_LOAN)
    evidence = [_doc(article) for article in _ARTICLES if article != 464]
    evidence.append(_doc(464, **overrides))

    result = inspect_qhpl(question, evidence)

    assert result is not None and result.reason == "loan_goods"
    assert result.answer is None
    assert result.source_ids == ("BLDS2015_D463", "BLDS2015_D465", "BLDS2015_D466")
    assert "464" in result.guidance


def test_separates_intraterm_interest_from_the_goods_obligation():
    evidence = [_doc(article) for article in _ARTICLES]
    no_interest = inspect_qhpl(
        _question(_LOAN + " Hai bên không thỏa thuận về lãi."), evidence
    )
    agreed_interest = inspect_qhpl(
        _question(_LOAN + " Hai bên có thỏa thuận hợp pháp về trả lãi."), evidence
    )

    assert no_interest and no_interest.answer and "chưa có căn cứ tính lãi trong hạn" in no_interest.answer
    assert agreed_interest and agreed_interest.answer and "trả lãi theo thỏa thuận hợp pháp" in agreed_interest.answer


@pytest.mark.parametrize(
    "question",
    (
        _LOAN + " Hãy phân tích quan hệ pháp luật và tính lãi trong hạn theo tháng.",
        _LOAN + " Hãy phân tích quan hệ pháp luật. Hãy xác định tiền chậm trả.",
        _question(_LOAN.replace("hạng 2. Hai bên", "hạng 2 để làm tin. Hai bên")),
        _question(_LOAN.replace("hạng 2. Hai bên", "hạng 2 để làm bảo đảm. Hai bên")),
        _question(_LOAN.replace("30 kg hạt bí hạng 2", "30 tờ séc vô danh")),
    ),
)
def test_does_not_direct_analyze_extended_requests_or_other_purposes(question):
    assert qhpl_article_ids(question) != _IDS


def test_resolves_expressly_unilateral_request_after_mutual_equivalent_repayment():
    question = _question(
        "Nhung đã nhận 18 kg lá chè của Ngọc theo thỏa thuận vay và phải trả "
        "18 kg lá chè cùng loại, cùng chất lượng sau ba ngày. Sau đó Ngọc đơn phương yêu cầu Nhung giao "
        "lại chính số lá chè đã nhận."
    )
    result = inspect_qhpl(question, [_doc(article) for article in _ARTICLES])

    assert result and result.answer
    assert "đơn phương" in result.answer
    assert "sau ba ngày" in result.answer


def test_respects_express_equivalent_repayment_after_temporary_storage():
    question = _question(
        "Bảo đã giao cho Quỳnh 22 kg bột ngô để Quỳnh bảo quản tạm trước khi dùng. "
        "Quỳnh phải trả đủ 22 kg bột ngô trong hai tuần. Hai bên thống nhất Quỳnh "
        "không cần trả lại chính số bột ngô đã nhận."
    )

    assert qhpl_article_ids(question) == _IDS


def test_accepts_a_due_date_inside_an_affirmative_repayment_clause():
    question = _question(
        "Nhi đã giao cho Tâm 9 kg ngô rang hạng A. Hai bên thỏa thuận Tâm được sử "
        "dụng hết ngô và sau năm ngày phải trả đủ 9 kg ngô rang hạng A."
    )
    result = inspect_qhpl(question, [_doc(article) for article in _ARTICLES])

    assert result and result.answer and "sau năm ngày" in result.answer


def test_equivalent_short_form_must_link_to_the_original_kind_and_quality():
    good = (
        "Cường đã giao cho Lan hai thùng sơn màu xanh loại A. Lan phải trả hai "
        "thùng sơn cùng loại, cùng chất lượng sau hai ngày."
    )
    not_enough = good.replace("cùng loại, cùng chất lượng", "cùng chất lượng")
    other_kind = good.replace("hai thùng sơn cùng loại", "hai thùng mực cùng loại")

    assert qhpl_article_ids(_question(good)) == _IDS
    assert qhpl_article_ids(_question(not_enough)) != _IDS
    assert qhpl_article_ids(_question(other_kind)) != _IDS


@pytest.mark.parametrize(
    "facts",
    (
        "Ánh đã giao cho Thoa một chiếc xe đạp. Thoa phải trả một chiếc xe đạp sau hai ngày.",
        "Ánh đã cho Thoa vay một chiếc xe đạp và Thoa đã nhận. "
        "Thoa phải trả một chiếc xe đạp sau hai ngày.",
        "Đức đã giao cho Vy 12 kg thiết bị điện. Hai bên thỏa thuận Vy được dùng số thiết bị "
        "và phải trả 12 kg thiết bị điện sau hai ngày.",
        "Đức đã giao cho Vy một hộp hạt tiêu. Vy phải trả một hộp hạt tiêu sau hai ngày.",
        "Vy đã nhận từ Đức 12 kg thiết bị điện loại A theo thỏa thuận vay. "
        "Vy phải trả 12 kg thiết bị điện loại A sau hai ngày.",
        "Đức đã giao cho Vy 12 kg thiết bị điện. Hai bên thỏa thuận Vy được dùng hết công suất "
        "và phải trả 12 kg thiết bị điện sau hai ngày.",
    ),
)
def test_plain_return_does_not_establish_substitution_or_transfer_of_title(facts):
    question = _question(facts)

    assert qhpl_article_ids(question) != _IDS
    result = inspect_qhpl(question, [_doc(article) for article in _ARTICLES])
    assert result is None or result.reason != "loan_goods"


def test_identifiable_item_can_be_a_loan_if_parties_expressly_allow_replacement():
    question = _question(
        "Mạnh đã giao cho Khánh một chiếc xe đạp kiểu X. Khánh phải trả một chiếc "
        "xe đạp kiểu X sau hai ngày, không cần trả lại chính chiếc xe đã nhận."
    )
    result = inspect_qhpl(question, [_doc(article) for article in _ARTICLES])

    assert result and result.answer
    assert "Mạnh có quyền yêu cầu Khánh" in result.answer
    assert "Khánh có nghĩa vụ trả đủ" in result.answer


@pytest.mark.parametrize(
    "terms",
    (
        "theo thỏa thuận vay mười ngày",
        "theo thỏa thuận vay trong mười ngày",
        "theo thỏa thuận vay. Hai bên thỏa thuận thời hạn vay là mười ngày",
    ),
)
def test_retains_agreed_term_after_timely_performance(terms):
    question = _question(
        f"Lâm đã nhận từ Hạnh 5 kg tinh bột hạng B {terms}. "
        "Đến hạn, Lâm đã hoàn trả đủ 5 kg tinh bột hạng B."
    )
    result = inspect_qhpl(question, [_doc(article) for article in _ARTICLES])

    assert result and result.answer
    assert "thời hạn vay theo thỏa thuận là mười ngày" in result.answer.lower()
    assert "đã hoàn trả đúng hạn" in result.answer


@pytest.mark.parametrize(
    "details",
    (
        "Lan phải trả 8 kg sắn lát hạng B cùng chất lượng sau một tháng.",
        "Lan phải trả 8 kg sắn lát hạng B cùng chất lượng đúng hạn. "
        "Hai bên thống nhất thời hạn vay là ba tháng.",
    ),
)
def test_conflicting_explicit_terms_prevent_direct_answer(details):
    question = _question(
        "Lan đã nhận từ Ngọc 8 kg sắn lát hạng B theo thỏa thuận vay hai tháng. " + details
    )

    assert qhpl_article_ids(question) != _IDS


def test_matching_term_and_due_may_use_different_number_spellings():
    question = _question(
        "Lan đã nhận từ Ngọc 8 kg sắn lát hạng B theo thỏa thuận vay hai tháng. "
        "Lan phải trả 8 kg sắn lát hạng B cùng chất lượng sau 2 tháng."
    )
    result = inspect_qhpl(question, [_doc(article) for article in _ARTICLES])

    assert result and result.answer and "sau 2 tháng" in result.answer


def test_states_interest_free_agreement_separately_from_absent_agreement():
    evidence = [_doc(article) for article in _ARTICLES]
    explicitly_free = inspect_qhpl(
        _question(_LOAN + " Hai bên đã thỏa thuận không tính lãi trong hạn."),
        evidence,
    )
    absent_agreement = inspect_qhpl(
        _question(_LOAN + " Hai bên không có thỏa thuận về lãi."),
        evidence,
    )

    assert explicitly_free and explicitly_free.answer
    assert "Theo thỏa thuận, khoản vay không tính lãi trong hạn" in explicitly_free.answer
    assert absent_agreement and absent_agreement.answer
    assert "Hai bên không có thỏa thuận về lãi" in absent_agreement.answer


def test_contradictory_interest_clauses_prevent_direct_answer():
    question = _question(
        "Tâm đã nhận từ Chi 2 lít mật mía hạng A theo thỏa thuận vay không tính lãi. "
        "Tâm phải trả 2 lít mật mía hạng A cùng chất lượng sau ba ngày. "
        "Hai bên không thỏa thuận về lãi."
    )

    assert qhpl_article_ids(question) != _IDS
