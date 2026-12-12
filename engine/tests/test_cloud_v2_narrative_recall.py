"""Retrieve the legal ingredients of an issue without pre-judging the case."""
import pytest
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode as M
from VietLawAssist_Cloud_V2.rag.pipeline import _course_topic_documents


@pytest.fixture(scope="module")
def rag(tmp_path_factory):
    with CorpusStore(build_pinned_corpus(tmp_path_factory.mktemp("issues") / "law.db")) as store:
        yield RAGPipelineV2(store)


@pytest.mark.parametrize("mode,query,required", [
    (M.TRUE_FALSE, "Cứ nhiều người cùng vô ý gây ra một hậu quả thì được xem là đồng phạm, đúng hay sai?",
     {"BLHS2015_D17"}),
    (M.TRUE_FALSE, "Người giúp sức chỉ là đồng phạm khi trực tiếp thực hiện hành vi phạm tội, đúng hay sai?",
     {"BLHS2015_D17"}),
    (M.QHPL_STRUCTURE, "Sơn và Lộc đều đã thành niên. Hai người ký hợp đồng mua bán có hiệu lực ngay. "
     "Sơn bán cây đàn cho Lộc với giá 18 triệu đồng. Phân tích quan hệ pháp luật và sự kiện pháp lý.",
     {"BLDS2015_D430", "BLDS2015_D401", "BLDS2015_D116", "BLDS2015_D117"}),
    (M.QHPL_STRUCTURE, "Lan và Quân ký hợp đồng mua bán có hiệu lực ngay. Bên bán hẹn giao đàn vào hôm sau. "
     "Nhận diện sự kiện pháp lý, khách thể và quyền, nghĩa vụ của từng người trong quan hệ pháp luật này.",
     {"BLDS2015_D430", "BLDS2015_D401"}),
    (M.VPPL_ELEMENTS, "Một người 19 tuổi lén lút lấy điện thoại của chị Kim trị giá 13 triệu đồng để chiếm đoạt. "
     "Phân tích các yếu tố của vi phạm pháp luật và xác định lỗi.",
     {"BLHS2015_D173", "BLHS2015_D12"}),
    (M.VPPL_ELEMENTS, "Năm 2025 chị T 32 tuổi biết rõ quy định nhưng vẫn điều khiển xe mô tô hai bánh "
     "mà không đội mũ bảo hiểm. Phân tích cấu thành vi phạm pháp luật, làm rõ năng lực và lỗi.",
     {"TTATGTDB2024_D33", "ND1682024_D7", "XLVPHC2012_D5"}),
])
def test_reserve_relevant_material_without_prompting_specific_numbers(rag, mode, query, required):
    result = rag.retrieve(query, mode=mode)
    refs = {doc.doc_id for doc in result.evidence if doc.is_active}
    assert required <= refs
    assert required <= set(result.telemetry["rubric_context_ids"])
    if mode == M.VPPL_ELEMENTS:
        assert "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS" in refs
        assert not any(key in refs for key in ["BLHS2015_D141", "BLHS2015_D142"])
    assert len(rag.retrieve(query, mode=mode, top_k=2).evidence) <= 2


@pytest.mark.parametrize("mode,query,excluded", [
    (M.QHPL_STRUCTURE, "Hợp đồng mua bán lao động theo pháp luật nước ngoài.", "BLDS2015_D430"),
    (M.TRUE_FALSE, "Tìm đồng phạm theo Điều 9 BLHS 2015 đúng hay sai?", "BLHS2015_D17"),
    (M.TRUE_FALSE, "Theo BLDS 2015 có khái niệm đồng phạm không?", "BLHS2015_D17"),
    (M.VPPL_ELEMENTS, "Năm 2022, T lái xe máy không đội mũ bảo hiểm.", "ND1682024_D7"),
    (M.VPPL_ELEMENTS, "A lấy tài sản của mình rồi giao hàng trong hợp đồng mua bán.", "BLHS2015_D173"),
    (M.VPPL_ELEMENTS, "Lén lấy sách trong thư viện để đọc một lúc.", "BLHS2015_D173"),
])
def test_no_issue_expansion_for_mismatched_scope(mode, query, excluded):
    assert (excluded, "article") not in _course_topic_documents(parse_legal_query(query, mode=mode))
