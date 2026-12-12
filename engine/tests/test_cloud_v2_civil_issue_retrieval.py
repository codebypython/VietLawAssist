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
