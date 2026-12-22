"""Protect legal issues from displacement by unrelated but lexical matches."""
import pytest
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2, _course_topic_documents
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    path = tmp_path_factory.mktemp("legal-topic") / "corpus.db"
    build_vietlaw_db(path)
    with CorpusStore(path) as store:
        yield RAGPipelineV2(store)


@pytest.mark.parametrize("question,required", [
    ("Chủ thể ký hợp đồng vào lúc không nhận thức và làm chủ được hành vi. Giải thích theo BLDS.", {128,132}),
    ("BLDS 2015. Giao dịch dân sự vô hiệu do nhầm lẫn có thời hiệu yêu cầu không?", {126,132}),
    ("Theo Bộ luật Dân sự, so sánh bảo lãnh và đặt cọc.", {328,335}),
    ("Nêu đặc điểm và giới hạn bảo lãnh theo BLDS.", {335}),
    ("Khi nào có thể yêu cầu trả lại di sản đã chia nếu xuất hiện người thừa kế mới?", {662}),
    ("Đã phân chia di sản theo pháp luật, nay có người thừa kế mới. Có chia lại hiện vật không?", {650,651,662}),
])
def test_statutory_topic_preserved_in_sparse_search(pipeline, question, required):
    r = pipeline.retrieve(question, mode=detect_archetype_mode(question))
    assert required <= {d.article_number for d in r.evidence if d.law_code == "BLDS2015"}
    assert not any(d.exact_match for d in r.evidence)


@pytest.mark.parametrize("query", [
    "Giải thích bảo lãnh theo Bộ luật Dân sự 2005.",
    "Theo BLHS, trường hợp không nhận thức và làm chủ được hành vi khi thực hiện hành vi phạm tội.",
    "Theo Điều 129 BLDS 2015, giải thích giao dịch dân sự vô hiệu do nhầm lẫn.",
    "Nêu khái niệm bảo lãnh ngân hàng theo Luật Các tổ chức tín dụng.",
    "Giải thích theo BLDS thế nào là quyền làm chủ của nhân dân.",
    "Nêu nghĩa vụ bảo quản di sản trước khi phân chia.",
])
def test_do_not_expand_ambiguous_historical_or_explicit_question(query):
    docs = _course_topic_documents(parse_legal_query(query, mode=detect_archetype_mode(query)))
    assert not {k for k, _ in docs if k.startswith("BLDS2015_D")}


@pytest.mark.parametrize("issue,extra", [
    ("giao xe sai chủng loại", 439),
    ("giao không đúng số lượng", 437),
    ("giao vật không đồng bộ", 438),
])
def test_sale_issues_retain_main_relationship_and_relevant_remedy(issue, extra):
    q = f"Phân tích quan hệ mua bán, bên bán {issue}. Nêu nghĩa vụ của bên mua theo BLDS."
    docs = _course_topic_documents(parse_legal_query(q, mode=detect_archetype_mode(q)))
    assert {k for k, _ in docs} == {f"BLDS2015_D{n}" for n in (430, extra, 440)}


@pytest.mark.parametrize("q", [
    "BLDS. Quan hệ tặng cho tài sản, giao sai chủng loại thì xử lý thế nào?",
    "Bên thuê nhận tài sản không đúng số lượng. Giải thích theo BLDS.",
    "Mua bán tài sản theo Điều 430 BLDS, bên bán giao không đúng số lượng.",
    "Giải thích việc giao xe trong quan hệ mua bán theo Bộ luật Dân sự 2005.",
])
def test_partial_delivery_clues_cannot_override_scope(q):
    docs = _course_topic_documents(parse_legal_query(q, mode=detect_archetype_mode(q)))
    assert all(k not in {"BLDS2015_D437", "BLDS2015_D438", "BLDS2015_D439"} for k, _ in docs)
