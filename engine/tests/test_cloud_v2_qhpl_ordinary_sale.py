"""Ordinary civil sales with separately established signature and performance dates."""
import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from VietLawAssist_Cloud_V2.backend.qhpl_analysis import inspect_qhpl, qhpl_article_ids
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


SALE = (
    "Ngày 18/9/2023, Vi và Toản đều đã thành niên. Hai người ký hợp đồng mua bán có hiệu lực ngay. "
    "Vi bán một cây đàn thuộc sở hữu của mình cho Toản với giá 28,5 triệu đồng. "
    "Hai bên hẹn giao đàn và thanh toán vào cùng ngày 26/9. "
    "Xác định sự kiện pháp lý, loại quan hệ, chủ thể, khách thể, quyền và nghĩa vụ."
)


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    with CorpusStore(build_pinned_corpus(tmp_path_factory.mktemp("ordinary-sale") / "law.db")) as store:
        yield store


def test_sale_uses_actual_dates_and_pairs_rights_with_duties(corpus):
    bundle = RAGPipelineV2(corpus).retrieve(SALE, mode=ArchetypeMode.QHPL_STRUCTURE)
    case = inspect_qhpl(SALE, bundle.evidence)
    assert case and case.answer and set(case.source_ids) == {"BLDS2015_D401", "BLDS2015_D430"}
    assert "18/9/2023" in case.answer and "26/9" in case.answer
    assert "**Bên bán** — Vi." in case.answer and "**Bên mua** — Toản." in case.answer
    prose = case.answer.replace("**", "")
    assert "Vi có quyền yêu cầu Toản trả đủ 28,5 triệu đồng" in prose
    assert "Toản có quyền yêu cầu Vi giao" in prose
    assert "lợi ích" in case.answer and "quyền sở hữu" in case.answer and "cây đàn" in case.answer
    assert not inspect_qhpl(SALE, [doc for doc in bundle.evidence if doc.article_number != 401]).answer


@pytest.mark.parametrize("old,new", [
    ("có hiệu lực ngay", "chưa có hiệu lực"),
    ("có hiệu lực ngay", "có hiệu lực ngay nếu được duyệt"),
    ("ký hợp đồng", "dự định ký hợp đồng"),
    ("cho Toản", "cho Hải"),
    ("Vi bán", "Hải bán"),
    ("giao đàn", "giao và trả lại đàn"),
    ("Xác định sự kiện", "Sau đó Toản không trả tiền đúng hạn. Xác định sự kiện"),
])
def test_sale_answer_requires_matching_parties_and_no_competing_issue(old, new):
    assert not qhpl_article_ids(SALE.replace(old, new))

