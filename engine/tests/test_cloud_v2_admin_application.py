"""Exercise both delivery paths and reject unsupported responsibility findings."""
import json

import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_admin_sources import TRAFFIC, ORDER
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.vppl_analysis import inspect_vppl
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("conduct") / "law.db")


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("query,refs,terms", [
    (TRAFFIC, {"ND1682024_D7","TTATGTDB2024_D33","XLVPHC2012_D5"},
     ("Thu", "điểm h khoản 2 Điều 7", "khoản 2 Điều 33", "không hành động", "tai nạn", "22 tuổi")),
    (ORDER, {"ND1442021_D7","XLVPHC2012_D2","XLVPHC2012_D5"},
     ("Hòa", "điểm a khoản 2 Điều 7", "144/2021", "năm phút", "26 tuổi", "hết hiệu lực")),
])
def test_actual_responsibility_and_date_are_visible(law, tmp_path, query, refs, terms, stream):
    reply, stored, calls = exchange(law, tmp_path / "law.db", query=query, mode="AUTO", stream=stream)
    proof = reply["telemetry"]["final_provenance"]
    assert proof["answer_source"] == "evidence_rule" and not calls
    assert set(proof["verified_parts"]["source_ids"]) == refs
    assert json.loads(stored["provenance_json"])["verified_parts"] == proof["verified_parts"]
    assert all(word in reply["answer"] for word in
               (*terms, "Phần 1", "Phần 2", "Phần 3", "Lý trí", "Ý chí", "cố ý", "hành chính"))


@pytest.mark.parametrize("case,source,change", [
    (TRAFFIC, "Thu", "Liên"), (ORDER,"năm phút","14 phút"), (ORDER,"Hòa","An"),
    (TRAFFIC + " Không cần lượng hình hoặc tính mức phạt.", "22 tuổi", "32 tuổi"),
    (ORDER + " Không yêu cầu tính mức phạt.", "năm phút", "bảy phút"),
    (TRAFFIC,"22 tuổi","19 tuổi"), (TRAFFIC,"mô tô","gắn máy"),
])
def test_slots_are_filled_from_this_case(law, case, source, change):
    query = case.replace(source, change)
    with CorpusStore(law) as db:
        ev = RAGPipelineV2(db).retrieve(query,mode=ArchetypeMode.VPPL_ELEMENTS).evidence
    analysis = inspect_vppl(query,ev)
    assert analysis and analysis.answer and change in analysis.answer
    assert not (missing := inspect_vppl(query,[])) or not missing.answer
    broken = [d.model_copy(update={"content":d.content+" Sửa đổi nội dung."}) for d in ev]
    assert not (bad := inspect_vppl(query,broken)) or not bad.answer


@pytest.mark.parametrize("query", [
    TRAFFIC.replace("22 tuổi", "13 tuổi"), TRAFFIC.replace("cố ý", "vô ý"),
    TRAFFIC.replace("03/02/2025", "31/12/2024"), TRAFFIC.replace("không đội", "đã đội"),
    TRAFFIC.replace("lái xe", "ngồi sau xe"), TRAFFIC.replace("không đội", "chở em bé không đội"),
    TRAFFIC.replace("biết", "không biết"), TRAFFIC.replace("đường bộ", "sân nhà"),
    TRAFFIC + " Tính cả mức tiền phạt.", TRAFFIC + " Người ngồi sau có bị phạt không?",
    ORDER.replace("5/4/2023","20/12/2025"), ORDER.replace("Hòa biết","Ngân biết"),
    ORDER.replace("cố ý", "vô ý"), ORDER.replace("Không có dấu hiệu","Có dấu hiệu"),
    ORDER.replace("mong muốn", "không mong muốn"), ORDER.replace("rượu","nước lọc"),
    ORDER.replace("có khả năng", "không có khả năng"), ORDER + " Tư vấn kháng cáo.",
])
def test_no_unearned_inference(law, query):
    with CorpusStore(law) as db:
        evidence = RAGPipelineV2(db).retrieve(query, mode=ArchetypeMode.VPPL_ELEMENTS).evidence
    result = inspect_vppl(query, evidence)
    assert not result or not result.answer


@pytest.mark.parametrize("query", [
    TRAFFIC.replace("vẫn cố ý", "Bình vẫn cố ý"),
    TRAFFIC.replace("khi lái", "ở nhà, sau đó đã đội mũ đúng quy cách khi lái"),
    TRAFFIC.replace("khi lái xe", "và không tự lái xe").replace("đường bộ", "đường bộ mà chỉ dắt xe"),
    TRAFFIC.replace("trên đường bộ", "trong sân nhà, chưa đi ra đường bộ"),
    TRAFFIC.replace("Ngày", "Ngày lập biên bản").replace("biết", "năm trước đã biết"),
    TRAFFIC.replace("Không có thiệt hại.", "Sau đó Thu đánh Hải gây thương tích 25%. Không có thiệt hại khác."),
    TRAFFIC.replace("Phân tích", "Phân tích thêm trách nhiệm của cơ quan ra quyết định và"),
    ORDER.replace("uống rượu", "không hề uống rượu"),
    ORDER.replace("sẽ làm", "không thể làm"),
    ORDER.replace("năm phút", "năm phút do mất điện"),
    ORDER.replace("Ngày", "Ngày lập hồ sơ").replace("uống rượu", "ba năm trước uống rượu"),
    ORDER.replace("rồi cố ý", "rồi Nam cố ý"),
    ORDER.replace("cố ý hò hét", "cố ý không hò hét"),
    ORDER.replace("năm phút", "năm phút vì lý do khác"),
    ORDER + " Xét theo quy định mới nhất.",
])
def test_do_not_combine_unrelated_acts_actors_or_dates(law, query):
    with CorpusStore(law) as db:
        evidence = RAGPipelineV2(db).retrieve(query, mode=ArchetypeMode.VPPL_ELEMENTS).evidence
    result = inspect_vppl(query, evidence)
    assert not result or not result.answer


def test_traffic_cue_does_not_suppress_a_separate_injury(law):
    from VietLawAssist_Cloud_V2.rag.administrative import HELMET_SOURCES
    from VietLawAssist_Cloud_V2.rag.pipeline import _scenario_sources
    from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

    query = TRAFFIC + " Sau đó Thu đánh Hải gây thương tích 25%. Làm rõ cả hai hành vi."
    parsed = parse_legal_query(query, mode=ArchetypeMode.VPPL_ELEMENTS)
    assert {d for d, kind in _scenario_sources(parsed)} != set(HELMET_SOURCES)
    with CorpusStore(law) as db:
        evidence = RAGPipelineV2(db).retrieve(query, mode=ArchetypeMode.VPPL_ELEMENTS).evidence
    assert "BLHS2015_D134" in {doc.doc_id for doc in evidence}
