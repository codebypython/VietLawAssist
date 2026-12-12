"""Verify article 439 and 462 against factual variants and competing interpretations."""
import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import inspect_qhpl, qhpl_article_ids
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from engine.tests.cloud_corpus_fixture import build_pinned_corpus

SALE = (
    "Cửa hàng cam kết bán đúng 8 cuộn vải lanh cho một khách hàng, hợp đồng ghi rõ chủng loại và giá. "
    "Cửa hàng giao đủ 8 cuộn nhưng là vải bông. Bên mua không đồng ý thay thế, muốn tiếp tục hợp đồng. "
    "Phân tích chủ thể, khách thể và nội dung."
)
GIFT = (
    "Hai cá nhân thỏa thuận tặng một chiếc máy in với điều kiện bên nhận phải hoàn tất "
    "một công việc hợp pháp trước khi tặng cho. Bên nhận đã hoàn thành nghĩa vụ đúng yêu cầu "
    "nhưng người tặng không giao tài sản. Xác định các thành phần của quan hệ pháp luật."
)


@pytest.fixture(scope="module")
def documents(tmp_path_factory):
    db = build_pinned_corpus(tmp_path_factory.mktemp("exchange") / "articles.db")
    with CorpusStore(db) as store:
        return [store.get_doc_by_id(f"BLDS2015_D{i}", doc_type="article")
                for i in (430, 439, 440, 457, 462)]


@pytest.mark.parametrize("seller", ["Cửa hàng", "Đại lý"])
def test_declining_substitution_is_consistent_with_performance(seller, documents):
    question = SALE.replace("Cửa hàng", seller)
    case = inspect_qhpl(question, documents)
    assert case and case.answer and case.reason == "nonconforming_kind"
    for phrase in ("8 cuộn vải lanh", "vải bông", "từ chối", "khoản 2 Điều 439", "Điều 440",
                   "thanh toán", "nếu hợp đồng có hiệu lực", seller):
        assert phrase.casefold() in case.answer.casefold()
    assert "là pháp nhân" not in case.answer
    assert inspect_qhpl(question, []).answer is None


def test_prior_performance_supports_payment_only(documents):
    case = inspect_qhpl(GIFT, documents)
    assert case and case.answer and case.reason == "gift_before_condition"
    for phrase in ("máy in", "khoản 2 Điều 462", "thanh toán", "Điều 457", "không", "giao"):
        assert phrase in case.answer
    assert "đòi lại tài sản" not in case.answer
    assert inspect_qhpl(GIFT, []).answer is None


@pytest.mark.parametrize("question", [
    SALE.replace("giao đủ 8", "giao đủ 6"),
    SALE.replace("vải bông", "vải lanh"),
    SALE.replace("không đồng ý", "đã đồng ý"),
    SALE.replace("muốn tiếp tục", "không muốn tiếp tục"),
    SALE.replace("ghi rõ", "vô hiệu dù ghi rõ"),
    SALE.replace("giao đủ", "chưa giao đủ"),
    GIFT.replace("hợp pháp", "không hợp pháp"),
    GIFT.replace("đã hoàn thành", "chưa hoàn thành"),
    GIFT.replace("đã hoàn thành", "không thể chứng minh đã hoàn thành"),
    GIFT.replace("trước khi", "sau khi"),
    GIFT.replace("không giao", "đã giao"),
])
def test_no_inference_with_distinct_or_uncertain_facts(question):
    assert not qhpl_article_ids(question)


def test_unperformed_delivery_is_distinct_from_later_breach(documents):
    case = inspect_qhpl(GIFT, documents)
    assert "khoản 3 Điều 462" in case.answer
    assert "chưa giao" in case.answer
    assert "sau khi tặng cho" in case.answer
    # Do not describe the contrasting remedy from a source without the later clause.
    broken = [d.model_copy(update={"content": d.content.partition("\n3.")[0]})
              if d.doc_id == "BLDS2015_D462" else d for d in documents]
    incomplete = inspect_qhpl(GIFT, broken)
    assert not incomplete.answer or "khoản 3 Điều 462" not in incomplete.answer
