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


@pytest.mark.parametrize(("question", "require"), [
    ("Nhận tiền do chuyển nhầm, không có căn cứ nhận tiền. Có phải hoàn trả không?", {579, 275}),
    ("Người bán từ chối sửa chữa hàng trong thời hạn bảo hành theo hợp đồng mua thiết bị.", {446, 447, 448, 351}),
    ("Phân tích theo BLDS quan hệ khi một người nhận tài sản của người khác để bảo quản, "
     "sau đó phải trả lại chính tài sản đó và được nhận tiền công.", {554, 557, 559}),
])
def test_roles_and_conduct_can_identify_the_civil_relationship(pipeline, question, require):
    result = pipeline.retrieve(question, mode=detect_archetype_mode(question))
    assert not result.abstain.should_abstain
    assert require <= {d.article_number for d in result.evidence if d.law_code == "BLDS2015"}


@pytest.mark.parametrize(("query", "excluded"), [
    ("Chứng cứ không có căn cứ pháp luật trong vụ án chiếm đoạt tiền.", {579, 275}),
    ("Cơ quan có quyền bảo quản hồ sơ theo luật lưu trữ. Khi nào phải trả lại?", {554, 557, 559}),
    ("Phải bảo quản và trả lại tài sản thuê theo hợp đồng thuê có trả tiền.", {554, 557, 559}),
    ("Bên mượn phải tự bảo quản và trả lại tài sản mượn cho bên cho mượn.", {554, 557, 559}),
    ("Người bán gói dịch vụ bảo hành có phải là người thực hiện bảo hành không?", {446, 447, 448}),
])
def test_nearby_issues_do_not_trigger_sale_or_custody(query, excluded):
    parsed = parse_legal_query(query, mode=detect_archetype_mode(query))
    ids = {key for key, _ in _civil_issue_documents(parsed)}
    assert not ids.intersection(f"BLDS2015_D{n}" for n in excluded)


@pytest.mark.parametrize("date_phrase", [
    "xác lập trước ngày 01/01/2017",
    "được ký ngày 31 tháng 12 năm 2016",
    "giao kết vào tháng 11 năm 2014",
    "ký năm 2016",
])
def test_transition_rules_follow_transaction_date(pipeline, date_phrase):
    q = f"Hợp đồng {date_phrase} thì áp dụng Bộ luật Dân sự nào?"
    result = pipeline.retrieve(q, mode=detect_archetype_mode(q))
    assert {688, 689} <= {d.article_number for d in result.evidence if d.law_code == "BLDS2015"}
    assert "Thời hiệu được áp dụng theo quy định của Bộ luật này" in result.formatted_context


@pytest.mark.parametrize("query", [
    "Hợp đồng ký ngày 01 tháng 01 năm 2017 có hiệu lực khi nào?",
    "Hợp đồng giao kết năm 2018 thực hiện theo Bộ luật Dân sự 2015.",
    "Hợp đồng ký năm 2020, người bán sinh năm 1988, người mua sinh năm 1991.",
    "Phân tích quyền và nghĩa vụ của bên thuê tài sản, bảo quản và trả lại chính tài sản thuê.",
])
def test_no_implicit_backdating_or_custody(query):
    parsed = parse_legal_query(query, mode=detect_archetype_mode(query))
    suggested = {key for key, _ in _civil_issue_documents(parsed)}
    assert suggested.isdisjoint({f"BLDS2015_D{i}" for i in (554, 557, 559, 688, 689)})


def test_entrusting_custody_preserves_both_parties_and_search_limits(pipeline):
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode

    q = ("Anh Huy thuê một cửa hàng bảo quản bộ tranh để nhận lại sau chuyến đi. "
         "Cửa hàng nhận tiền công và phải trả lại chính bộ tranh. Phân tích quan hệ "
         "pháp luật, quyền và nghĩa vụ hai bên đối với tài sản theo BLDS.")
    mode = ArchetypeMode.QHPL_STRUCTURE
    result = pipeline.retrieve(q, mode=mode)
    ids = {d.doc_id for d in result.evidence}
    assert {f"BLDS2015_D{i}" for i in range(554, 560)} <= ids
    assert "TH_CH04_SEC03_QHPL_ELEMENTS" in ids
    assert len(result.formatted_context) <= pipeline.max_context_chars
    assert len(pipeline.retrieve(q, mode=mode, top_k=3).evidence) <= 3
    limited = RAGPipelineV2(pipeline.store, top_k=4)
    assert len(limited.retrieve(q, mode=mode).evidence) <= 4
