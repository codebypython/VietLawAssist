"""General civil issues, their governing provisions and scope boundaries."""
import pytest

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2, _civil_issue_documents
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    path = tmp_path_factory.mktemp("obligations") / "law.db"
    build_vietlaw_db(path)
    with CorpusStore(path) as store:
        yield RAGPipelineV2(store)


@pytest.mark.parametrize(("query", "required"), [
    ("Người được lợi về tài sản không có căn cứ pháp luật có nghĩa vụ hoàn trả không?", {275, 579}),
    ("Quyền được thanh toán chi phí khi thực hiện công việc không có ủy quyền?", {574, 576}),
    ("Phân biệt nghĩa vụ liên đới và nghĩa vụ riêng rẽ.", {287, 288}),
    ("Theo BLDS, so sánh biện pháp đặt cọc với bảo lãnh.", {328, 335, 336}),
    ("Quyền của bên mua nếu bên bán bảo lưu quyền sở hữu trong hợp đồng?", {331, 333}),
    ("Hợp đồng tặng cho tài sản có điều kiện theo BLDS có cần thực hiện nghĩa vụ trước không?", {457, 462}),
    ("BLDS. Phân tích quan hệ gửi giữ tài sản và nghĩa vụ trả lại tài sản của bên giữ.", {554, 557, 559}),
    ("Quyền về lối đi qua bất động sản liền kề được xác lập thế nào?", {245, 248, 254}),
    ("Bên bán vi phạm nghĩa vụ bảo hành vật mua bán theo hợp đồng. Cần sửa chữa ra sao?", {351, 446, 447, 448}),
    ("Theo Bộ luật Dân sự, hợp đồng được giao kết năm 2016 và đã thực hiện xong. Áp dụng luật nào?", {688, 689}),
    ("Giao dịch dân sự xác lập ngày 31/12/2016, nay phát sinh tranh chấp. Xét luật nào?", {688, 689}),
])
def test_explicit_civil_issues_retrieve_original_sources(pipeline, query, required):
    result = pipeline.retrieve(query, mode=detect_archetype_mode(query))
    assert not result.abstain.should_abstain
    visible = {d.article_number for d in result.evidence if d.law_code == "BLDS2015"}
    assert required <= visible
    assert all(not doc.exact_match for doc in result.evidence)
    for n in required:
        assert f"[BLDS2015 | Điều {n} |" in result.formatted_context


@pytest.mark.parametrize(("query", "excluded"), [
    ("Quyền về lối đi qua theo Điều 254 BLDS 2015?", {245, 248}),
    ("Phân tích Điều 457 BLDS về tặng cho có điều kiện.", {462}),
    ("So sánh nghĩa vụ liên đới theo Bộ luật Dân sự 2005.", {287, 288}),
    ("Bảo lãnh ngân hàng theo Luật Các tổ chức tín dụng.", {335, 336}),
    ("Bao hành sản phẩm là gì?", {446, 447, 448}),
    ("Nêu hình thức bảo hành phần mềm trong dự án tin học.", {351, 446, 447, 448}),
    ("Bên nhận chỉ gửi thư chứ không gửi giữ tài sản. Phân tích hợp đồng mua bán.", {554, 557}),
    ("Xác định lỗi trong vụ đánh nhau ở lối đi qua sân trường.", {245, 248, 254}),
    ("So sánh tội liên quan tới tài sản với trách nhiệm liên đới của đồng phạm.", {287, 288}),
    ("Di sản của người chết năm 2016 được chia thế nào theo pháp luật?", {688, 689}),
    ("Theo BLDS 2015, hợp đồng được ký vào ngày 01/01/2017.", {688, 689}),
    ("Hợp đồng được ký vào năm 2021 theo BLDS 2015. Thời điểm giao kết là khi nào?", {688, 689}),
    ("Các bên ký hợp đồng lao động năm 2016 theo Bộ luật Lao động.", {688, 689}),
])
def test_civil_issues_do_not_invent_topic_or_version(query, excluded):
    parsed = parse_legal_query(query, mode=detect_archetype_mode(query))
    suggested = {doc_id for doc_id, _ in _civil_issue_documents(parsed)}
    assert suggested.isdisjoint(f"BLDS2015_D{n}" for n in excluded)
