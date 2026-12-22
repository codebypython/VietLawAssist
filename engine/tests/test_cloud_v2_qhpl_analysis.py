"""QHPL analyses require both a supported factual pattern and verified clauses."""
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import inspect_qhpl, qhpl_article_ids
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from engine.tests.cloud_corpus_fixture import build_pinned_corpus

CUSTODY = (
    "Bình thuê hộ kinh doanh của bà Hương bảo quản một đàn vĩ cầm đã định danh trong bốn tuần. "
    "Hai bên đã giao nhận hợp lệ, thỏa thuận tiền công 750 nghìn đồng và trả lại chính chiếc đàn cuối kỳ. "
    "Chưa có hành vi vi phạm. Xác định chủ thể, nội dung quyền và nghĩa vụ đối ứng, khách thể và đối tượng tài sản."
)
PASSAGE = (
    "Thửa đất K bị vây bọc và không có lối đi ra đường công cộng. Chủ K và chủ L liền kề thỏa thuận hợp lệ "
    "mở lối qua L và đền bù 8 triệu đồng. Phân tích chủ thể, quyền và nghĩa vụ tương ứng, khách thể và phần đất làm lối đi."
)
PASSAGE_CONFLICT = PASSAGE.replace("và đền bù 8 triệu đồng", "và chủ L đền bù 8 triệu đồng cho chủ K")
PASSAGE_FREE = PASSAGE.replace("và đền bù 8 triệu đồng", "và không đền bù")
SALE = (
    "Một hội thiện nguyện mua của cơ sở kinh doanh 15 chiếc rèm vải để sử dụng tại hội trường. "
    "Hợp đồng dân sự có hiệu lực và ghi rõ chủng loại, giá và thời hạn giao. "
    "Người bán đã giao 15 chiếc rèm nhựa, chưa có thỏa thuận thay thế. "
    "Bên mua muốn yêu cầu giao đúng chủng loại để tiếp tục hợp đồng. Phân tích chủ thể, nội dung và khách thể."
)
GIFT = (
    "Một người trưởng thành tặng chiếc máy đọc sách thuộc sở hữu riêng cho bạn trưởng thành với điều kiện "
    "sau khi nhận phải giao sách cho thư viện. Điều kiện hợp pháp, máy đã giao, đến hạn bên được tặng vẫn chưa thực hiện. "
    "Phân tích chủ thể, nội dung quyền và nghĩa vụ, khách thể và hậu quả theo BLDS 2015."
)
PRE_GIFT = (
    "An tặng chiếc máy ảnh cho Vũ với điều kiện phải thực hiện nghĩa vụ trước khi tặng cho. "
    "Điều kiện hợp pháp, Vũ đã hoàn thành nghĩa vụ nhưng An không giao tài sản. Phân tích chủ thể, nội dung và khách thể."
)

@pytest.fixture(scope="module")
def corpus(tmp_path_factory) -> Path:
    return build_pinned_corpus(tmp_path_factory.mktemp("qhpl-analysis") / "corpus.db")


def get_evidence(corpus: Path, question: str):
    with CorpusStore(corpus) as store:
        return [store.get_doc_by_id(doc_id, doc_type="article") for doc_id in qhpl_article_ids(question)]


@pytest.mark.parametrize(("question", "reason", "expected"), [
    (CUSTODY, "safekeeping", ("Điều 554", "750 nghìn đồng", "bốn tuần", "đúng tình trạng", "hộ kinh doanh", "Chưa", "Khách thể")),
    (PASSAGE, "adjacent_passage", ("Điều 254", "chủ K", "chủ L", "8 triệu đồng", "ra đường công cộng", "Khách thể")),
    (PASSAGE_FREE, "adjacent_passage", ("Điều 254", "không đền bù", "ra đường công cộng")),
    (SALE, "nonconforming_kind", ("khoản 2 Điều 439", "15 chiếc rèm vải", "rèm nhựa", "hội thiện nguyện", "cơ sở kinh doanh", "Khách thể")),
    (GIFT, "gift_after_condition", ("khoản 3 Điều 462", "máy đọc sách", "giao sách cho thư viện", "đòi lại tài sản", "thiệt hại", "Khách thể")),
    (PRE_GIFT, "gift_before_condition", ("khoản 2 Điều 462", "thanh toán", "nghĩa vụ", "Khách thể")),
])
def test_verified_rules_apply_to_other_scenarios(corpus, question, reason, expected):
    docs = get_evidence(corpus, question)
    assert docs and all(docs)
    assessment = inspect_qhpl(question, docs)
    assert assessment and assessment.reason == reason
    assert assessment.answer
    assert all(term.casefold() in assessment.answer.casefold() for term in expected)
    assert assessment.source_ids
    assert set(assessment.source_ids) <= {doc.doc_id for doc in docs}


def test_missing_or_unverified_primary_source_is_guidance_only(corpus):
    docs = get_evidence(corpus, SALE)
    for wrong in (None, "curated_unverified", "stale", "wrong_clause"):
        evidence = []
        for doc in docs:
            if doc.article_number != 439:
                evidence.append(doc)
            elif wrong == "curated_unverified":
                evidence.append(doc.model_copy(update={"verification_status": wrong}))
            elif wrong == "stale":
                evidence.append(doc.model_copy(update={"is_active": False}))
            elif wrong == "wrong_clause":
                evidence.append(doc.model_copy(update={"content": "1. Khi hai bên chưa thỏa thuận."}))
        assessment = inspect_qhpl(SALE, evidence)
        assert assessment and assessment.answer is None and "439" in assessment.guidance
        assert "BLDS2015_D439" not in assessment.source_ids


@pytest.mark.parametrize("question", [
    CUSTODY.replace("bảo quản", "mượn").replace("tiền công", "tiền thuê"),
    PASSAGE.replace("bị vây bọc và không có lối đi ra đường công cộng", "có lối đi thuận tiện ra đường công cộng"),
    PASSAGE.replace("thỏa thuận hợp lệ", "chưa thỏa thuận").replace("và đền bù 8 triệu đồng", ""),
    PASSAGE_CONFLICT,
    CUSTODY.replace("thỏa thuận tiền công 750 nghìn đồng", "không lấy tiền công nhưng thu tiền công 750 nghìn đồng"),
    SALE.replace("15 chiếc rèm nhựa", "10 chiếc rèm vải"),
    SALE.replace("chưa có thỏa thuận thay thế", "đã có thỏa thuận thay thế hợp lệ"),
    SALE.replace("Người bán đã giao 15 chiếc rèm nhựa", "Người mua cho rằng người bán đã giao 15 chiếc rèm nhựa"),
    SALE.replace("Hợp đồng dân sự có hiệu lực", "Hợp đồng dân sự ký ngày 10/12/2016 có hiệu lực"),
    GIFT.replace("đến hạn", "chưa đến hạn"),
    GIFT.replace("Điều kiện hợp pháp", "Điều kiện bị luật cấm"),
    GIFT.replace("sau khi nhận", "trước khi nhận"),
    SALE.replace("Hợp đồng dân sự có hiệu lực", "Hợp đồng dân sự xác lập năm 2016"),
])
def test_distinct_civil_issues_are_not_solved_with_these_rules(corpus, question):
    assessment = inspect_qhpl(question, get_evidence(corpus, question))
    assert assessment is None or assessment.answer is None
