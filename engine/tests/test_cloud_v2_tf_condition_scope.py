"""A qualification on a different issue must not decide the exam proposition."""
import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.tf_verifier import verified_civil_test
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@pytest.fixture(scope="module")
def clauses(tmp_path_factory):
    corpus = build_pinned_corpus(tmp_path_factory.mktemp("tf-conditions") / "law.db")
    with CorpusStore(corpus) as store:
        return [store.exact_article_lookup("BLDS2015", n)[0] for n in (149, 393)]


def evaluate(statement, clauses):
    question = "Nhận định sau đúng hay sai: " + statement
    parsed = parse_legal_query(question, mode=detect_archetype_mode(question))
    assert parsed.mode == ArchetypeMode.TRUE_FALSE
    assert verified_civil_test(parsed, []) is None
    return verified_civil_test(parsed, clauses)


LIMIT = "Trong tranh chấp hợp đồng dân sự, Tòa án không được tự động áp dụng thời hiệu đã hết khi các bên đều không yêu cầu"
SILENT = "sự im lặng đúng hạn của bên được đề nghị"
ABSENCE = "Khi hai bên không có thỏa thuận và không có thói quen"
AGREEMENT = "có thỏa thuận hợp pháp về việc chấp nhận bằng im lặng"


@pytest.mark.parametrize("extra", [
    "nhưng phải áp dụng thời hiệu nếu một bên yêu cầu lần đầu tại cấp phúc thẩm",
    "tuy nhiên vẫn phải áp dụng nếu một bên lần đầu yêu cầu ở phiên tòa phúc thẩm",
])
def test_appeal_is_too_late_even_when_first_part_is_correct(clauses, extra):
    answer = evaluate(f"{LIMIT}, {extra}.", clauses)
    assert answer and not answer.conclusion
    assert "phúc thẩm" in answer.explanation and "sơ thẩm" in answer.explanation
    assert answer.required_sources == ((149, 2),)


@pytest.mark.parametrize("verb,expected", [("là", True), ("không được coi là", False)])
@pytest.mark.parametrize("other", ["địa điểm thanh toán", "giá giao hàng"])
def test_agreement_controls_only_its_own_issue(clauses, other, verb, expected):
    answer = evaluate(f"{ABSENCE} về {other} nhưng {AGREEMENT}, {SILENT} {verb} chấp nhận đề nghị giao kết hợp đồng.", clauses)
    assert answer and answer.conclusion is expected
    assert "đúng hạn" in answer.explanation and answer.required_sources == ((393, 2),)


@pytest.mark.parametrize("statement", [
    f"{ABSENCE} về nơi giao hàng, {SILENT} là chấp nhận đề nghị giao kết hợp đồng.",
    f"{ABSENCE} về tiền thuê nhưng chưa {AGREEMENT}, {SILENT} là chấp nhận đề nghị giao kết hợp đồng.",
    f"{ABSENCE} về số lượng nhưng {AGREEMENT} đã bị hủy bỏ, {SILENT} là chấp nhận đề nghị giao kết hợp đồng.",
    f"{ABSENCE} về giá nhưng {AGREEMENT}, sự im lặng quá hạn của bên được đề nghị là chấp nhận đề nghị giao kết hợp đồng.",
    f"{LIMIT}, nhưng phải áp dụng nếu một bên đã yêu cầu ở sơ thẩm và nhắc lại tại phúc thẩm.",
    f"{LIMIT}, nhưng không phải áp dụng nếu một bên yêu cầu lần đầu ở phúc thẩm.",
])
def test_unsupported_second_condition_needs_further_reasoning(clauses, statement):
    assert evaluate(statement, clauses) is None


@pytest.mark.parametrize("statement,expected", [
    (LIMIT + ".", True),
    (f"{ABSENCE} về việc chấp nhận bằng im lặng, {SILENT} là chấp nhận đề nghị giao kết hợp đồng.", False),
    (f"{ABSENCE}, {SILENT} không phải là chấp nhận đề nghị giao kết hợp đồng.", True),
])
def test_plain_controls(clauses, statement, expected):
    answer = evaluate(statement, clauses)
    assert answer and answer.conclusion is expected
