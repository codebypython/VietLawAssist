"""Grounded VPPL results for completed theft and competing explanations."""
import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from VietLawAssist_Cloud_V2.backend.vppl_analysis import inspect_vppl, vppl_draft_conflict
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


FACTS = (
    "Ngày 4/4/2024, Minh, 19 tuổi, đủ khả năng nhận thức và điều khiển hành vi, "
    "lén lút lấy máy ảnh của bà Liên trị giá 2.000.000 đồng, đưa máy ảnh ra khỏi "
    "sự kiểm soát của bà nhằm chiếm đoạt. Ba ngày sau Minh trả lại máy ảnh."
)
REQUEST = " Hãy phân tích cấu thành vi phạm pháp luật và xác định loại vi phạm."


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    with CorpusStore(build_pinned_corpus(tmp_path_factory.mktemp("theft") / "law.db")) as store:
        yield store


@pytest.fixture
def docs(corpus):
    return [corpus.get_doc_by_id(article, doc_type="article")
            for article in ("BLHS2015_D173", "BLHS2015_D12")]


@pytest.mark.parametrize("amount", ["2.000.000 đồng", "7,25 triệu đồng", "49999999 đồng"])
def test_completed_theft_has_objective_and_subjective_elements(corpus, amount):
    question = FACTS.replace("2.000.000 đồng", amount) + REQUEST
    bundle = RAGPipelineV2(corpus).retrieve(question, mode=ArchetypeMode.VPPL_ELEMENTS)
    case = inspect_vppl(question, bundle.evidence)

    assert case and case.answer and case.category == "criminal"
    assert case.conduct == "action" and case.fault.kind == "direct_intent"
    assert set(case.source_ids) == {"BLHS2015_D173", "BLHS2015_D12"}
    assert all(term in case.answer for term in (
        "Phần 1", "Phần 2", "Phần 3", "hành động", "khoản 1 Điều 173",
        "máy ảnh", amount, "sự kiểm soát", "19 tuổi", "khoản 1 Điều 12",
        "Lý trí", "Ý chí", "cố ý trực tiếp", "quan hệ sở hữu",
        "hoàn trả", "tội trộm cắp tài sản",
    ))
    assert not vppl_draft_conflict(case.answer, case)
    assert vppl_draft_conflict("Đây là vi phạm hành chính.", case)


@pytest.mark.parametrize("original,change", [
    ("2.000.000 đồng", "1.999.999 đồng"),
    ("2.000.000 đồng", "50 triệu đồng"),
    ("2.000.000 đồng", "khoảng 2.000.000 đồng"),
    ("2.000.000 đồng", "2.000.000 đồng hoặc 5 triệu đồng"),
    ("2.000.000 đồng", "0,0000001 triệu đồng"),
    ("4/4/2024", "4/4/2017"),
    ("19 tuổi", "15 tuổi"),
    ("đủ khả năng", "không đủ khả năng"),
    ("đủ khả năng", "không có đầy đủ khả năng"),
    ("đưa máy ảnh", "chưa đưa máy ảnh"),
    (", đưa máy ảnh", ". Một người khác đưa máy ảnh"),
    ("máy ảnh của bà Liên", "máy ảnh đã mua của bà Liên"),
    ("lén lút lấy", "chưa lén lút lấy"),
    ("lén lút lấy", "dùng vũ lực ép bà Liên giao rồi lén lút lấy"),
    ("máy ảnh của bà Liên", "máy ảnh của mình"),
    ("lén lút lấy", "được bà Liên cho mượn rồi lén lút lấy"),
    ("đưa máy ảnh ra khỏi", "định đưa máy ảnh ra khỏi"),
    ("nhằm chiếm đoạt", "để xem rồi trả lại"),
    ("nhằm chiếm đoạt", "nhằm chiếm đoạt hoặc chỉ để trêu bà Liên"),
    ("Ba ngày sau Minh trả lại máy ảnh.", "Minh chưa đưa được máy ảnh ra khỏi nơi bà Liên đang quản lý."),
    ("Ba ngày sau Minh trả lại máy ảnh.", "Bà Liên đã đồng ý cho Minh lấy trước đó."),
    ("Ba ngày sau Minh trả lại máy ảnh.", "Theo khoản 1 Điều 175 BLHS 2015."),
])
def test_uncertain_or_different_conduct_is_not_resolved_as_theft(docs, original, change):
    case = inspect_vppl(FACTS.replace(original, change) + REQUEST, docs)
    assert case is None or case.answer is None


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("invalid", [
    {"verification_status": "curated_unverified"},
    {"is_active": False},
    {"content": "2. Tài liệu không chứa khoản được viện dẫn."},
])
def test_actual_current_verified_clause_must_be_present(docs, index, invalid):
    docs[index] = docs[index].model_copy(update=invalid)
    case = inspect_vppl(FACTS + REQUEST, docs)
    assert case is None or case.answer is None

