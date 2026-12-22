"""Exercises with explicitly stipulated liability or a contractual omission."""
import pytest
from VietLawAssist_Cloud_V2.backend.vppl_analysis import inspect_vppl
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


CONTRACT = (
    "Một người 26 tuổi, đủ năng lực trách nhiệm pháp lý, được thuê quản lý xưởng và cam kết phải "
    "khóa cổng trước khi rời xưởng lúc 17 giờ. Người đó biết rõ nghĩa vụ, đủ khả năng thực hiện, "
    "cố tình bỏ qua để đón con. Không có thiệt hại. Chỉ xét vi phạm hợp đồng. "
    "Phân tích cấu thành vi phạm pháp luật và xác định loại vi phạm."
)
REPORT = (
    "Đề giả định một quy phạm hành chính có hiệu lực bắt buộc người kinh doanh báo cáo trước ngày 22 "
    "và coi việc cố ý không báo cáo đúng hạn là vi phạm hành chính, không cần thiệt hại. "
    "Phúc 40 tuổi đủ năng lực, biết nghĩa vụ và thời hạn, làm được nhưng chủ ý bỏ báo cáo để đi nghỉ. "
    "Hết hạn vẫn không nộp. Hãy phân tích bốn dấu hiệu, bốn mặt cấu thành và loại vi phạm."
)
DOCUMENT = (
    "Năm 2024, Y 42 tuổi, đủ năng lực trách nhiệm hình sự, biết rõ giấy xác nhận của một cơ quan là giả "
    "nhưng vẫn sử dụng để thực hiện hành vi trái pháp luật. Theo đề đã đủ các điều kiện thuộc khoản 1 "
    "Điều 341 BLHS 2015 sửa đổi năm 2017, chưa gây thiệt hại vật chất. Phân tích cấu thành vi phạm pháp luật."
)


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    db = build_pinned_corpus(tmp_path_factory.mktemp("omissions") / "corpus.db")
    with CorpusStore(db) as store:
        yield store


@pytest.mark.parametrize("question,category,phrases", [
    (CONTRACT, "civil", ("17 giờ", "khóa cổng", "đón con", "Điều 351", "bồi thường", "không hành động")),
    (REPORT, "administrative", ("Phúc", "ngày 22", "đi nghỉ", "thiệt hại", "giả định", "không hành động")),
    (DOCUMENT, "criminal", ("42 tuổi", "cố ý trực tiếp", "hành động", "Điều 341", "thiệt hại vật chất")),
])
def test_evidence_and_analysis(corpus, question, category, phrases):
    bundle = RAGPipelineV2(corpus).retrieve(question, mode=ArchetypeMode.VPPL_ELEMENTS)
    a = inspect_vppl(question, bundle.evidence)
    assert a and a.answer and a.category == category
    assert all(term in a.answer for term in (*phrases, "Phần 1", "Phần 2", "Phần 3", "Lý trí", "Ý chí"))
    if category == "administrative":
        assert not a.source_ids and "Điều " not in a.answer
    else:
        assert a.source_ids
        missing = inspect_vppl(question, [])
        assert not missing or not missing.answer
    if category == "criminal":
        assert "đề đã loại trừ" not in a.answer and "xét hồ sơ" not in a.answer


@pytest.mark.parametrize("question", [
    CONTRACT.replace("cố tình bỏ qua", "không cố tình bỏ qua"),
    CONTRACT.replace("đủ khả năng", "không đủ khả năng"),
    CONTRACT.replace("biết rõ", "không biết rõ"),
    CONTRACT.replace("cam kết phải", "không cam kết phải"),
    CONTRACT.replace("Không có thiệt hại", "Chưa đến hạn thực hiện"),
    CONTRACT.replace("phải khóa", "phải không khóa"),
    CONTRACT.replace("cố tình bỏ qua", "cố tình bỏ qua việc khác"),
    REPORT.replace("Phúc 40", "Phúc không phải người kinh doanh. Phúc 40"),
    REPORT.replace("làm được", "chưa làm được"),
    REPORT.replace("Hết hạn vẫn không nộp", "Hết hạn vẫn không khai báo"),
    REPORT.replace("không báo cáo đúng hạn", "không đăng ký đúng hạn"),
    REPORT.replace("chủ ý bỏ báo cáo", "chủ ý bỏ thông báo"),
    REPORT.replace("Hết hạn", "Chưa hết hạn"),
    REPORT.replace("đủ năng lực", "không đủ năng lực"),
    REPORT.replace("làm được", "không làm được"),
    DOCUMENT.replace("đủ các điều kiện", "chưa đủ các điều kiện"),
    DOCUMENT.replace("biết rõ", "không biết rõ"),
    DOCUMENT.replace("vẫn sử dụng", "chưa sử dụng"),
    DOCUMENT.replace("đã đủ các điều kiện", "chưa thể khẳng định đã đủ các điều kiện"),
    DOCUMENT.replace("là giả", "không phải là giả"),
    DOCUMENT.replace("Năm 2024", "Năm 2016"),
])
def test_insufficient_facts_do_not_establish_liability(corpus, question):
    docs = [corpus.get_doc_by_id(i, doc_type="article") for i in ("BLDS2015_D351", "BLHS2015_D341")]
    a = inspect_vppl(question, docs)
    assert not a or not a.answer


@pytest.mark.parametrize("question", [CONTRACT, REPORT, DOCUMENT])
def test_auto_routes_the_verified_answer(corpus, tmp_path, question):
    from engine.tests.test_cloud_v2_qppl_final_audit import exchange
    response, _, calls = exchange(corpus.db_path, tmp_path / "sessions.db", query=question, mode="AUTO", stream=True)
    assert calls == 0 and response["provenance"]["answer_source"] == "evidence_rule"
    assert "Phần 3" in response["answer"]


@pytest.mark.parametrize("description", [
    "nộp giấy đó cho cơ quan có thẩm quyền",
    "xuất trình tài liệu giả tại cơ quan tiếp nhận",
    "nộp hồ sơ cho tổ chức xét duyệt",
])
def test_objective_element_records_the_actual_act(corpus, description):
    text = DOCUMENT.replace("sử dụng để", description + " để")
    docs = RAGPipelineV2(corpus).retrieve(text, mode=ArchetypeMode.VPPL_ELEMENTS).evidence
    case = inspect_vppl(text, docs)
    assert case and case.answer
    objective = case.answer.partition("**Khách quan**")[2].partition("**Chủ quan**")[0]
    assert description in objective
    assert "đã nhận được" not in objective


@pytest.mark.parametrize("change", [
    "dự định nộp nhưng chưa hề sử dụng", "không nộp", "được yêu cầu nộp nhưng chưa nộp",
    "từ chối nộp", "định nộp", "nộp đơn tố giác việc làm giả",
])
def test_stipulation_does_not_override_contradictory_use(corpus, change):
    text = DOCUMENT.replace("sử dụng để", change + " để")
    docs = RAGPipelineV2(corpus).retrieve(text, mode=ArchetypeMode.VPPL_ELEMENTS).evidence
    case = inspect_vppl(text, docs)
    assert case is None or not case.answer
