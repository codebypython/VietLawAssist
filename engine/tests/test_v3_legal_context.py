"""References in an invented classroom rule differ from citations to enacted law."""
from datetime import date
from engine.tests.test_v3_chat import db, server
from engine.tests.test_v3_packing import article
from VietLawAssist_Cloud_V2.backend.source_provenance import legal_fields
from VietLawAssist_Cloud_V2.backend.question_understanding import understand
from VietLawAssist_Cloud_V2.rag.unified import format_unified_context

def test_quoted_mock_provision_keeps_short_final_demand_without_real_article(server):
    client, _ = server
    query = (
        'Đề giả định Điều 9 viết “Người có đủ điều kiện tại Phụ lục C được xin chứng nhận.” '
        'Phụ lục liệt kê yêu cầu về kỹ thuật. Phụ lục thuộc bộ phận nào?'
    )
    q = understand(query)
    assert q.route_query.endswith("Phụ lục thuộc bộ phận nào?")
    assert q.mode.value == "QPPL_STRUCTURE" and not q.missing_fields
    ev = client.app.state.unified_rag.retrieve(q.route_query, mode=q.mode)
    assert not ev.telemetry["resolved_explicit_refs"]
    assert ev.evidence and all(d.doc_type == "textbook" for d in ev.evidence)
    assert not ev.abstain.should_abstain


def test_authority_change_note_survives_render_and_metadata():
    note = "Kể từ ngày chuyển giao, đối chiếu thẩm quyền của cấp xã."
    doc = article("A", "Nội dung gốc.").model_copy(update={"applicability_note": note})
    text = format_unified_context([doc])
    assert note in text and doc.content in text
    assert legal_fields(doc, date(2026, 12, 14))["applicability_note"] == note
