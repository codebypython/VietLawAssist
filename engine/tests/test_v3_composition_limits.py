"""Same legal date, complete solver proof and a bounded evidence budget for V3."""
from datetime import date
import pytest
from engine.tests.test_v3_chat import db, server, body
from engine.tests.test_v3_packing import article, bundle, textbook, UnitTokenizer, json_render
from VietLawAssist_Cloud_V2.backend.evidence_packing import pack_evidence, PackingError
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import extract_criminal_age_from_query


@pytest.mark.parametrize("query, day", [
    ("A sinh ngày 02/03/2009, hành vi ngày 09/02/2025.", "2025-02-09"),
    ("A thực hiện hành vi thuộc khoản 1 Điều 173 BLHS đúng ngày 02/10/2025.", "2025-10-02"),
    ("Ngày 09/06/2025 mở thừa kế.", "2025-06-09"),
    ("M sinh ngày 19/09/2000 phạm tội ngày 02/06/2025.", "2025-06-02"),
    ("A thực hiện hành vi phạm tội vào ngày 2025-10-21.", "2025-10-21"),
    ("A sinh ngày 10/06/2000. Phiên xử ngày 02/07/2026.", "2024-03-10"),
])
def test_event_date_takes_priority_over_previous_case_day(server, query, day):
    client, _ = server
    resolver = client.app.state.unified_rag.resolve_as_of
    assert resolver(query, inherited=date(2024, 3, 10)) == date.fromisoformat(day)
    assert resolver(query, date(2023, 2, 20), inherited=date(2024, 3, 10)) == date(2023, 2, 20)


def test_criminal_age_opinion_is_not_an_assumed_legal_class():
    scenario = "An 15 tuổi tròn khi thực hiện hành vi thuộc khoản 2 Điều 173 BLHS."
    fact, *_ = extract_criminal_age_from_query(scenario + " Đề xác định đây là tội rất nghiêm trọng.")
    assert fact.severity is not None
    dispute, *_ = extract_criminal_age_from_query(scenario + " Có ý kiến cho rằng đây là tội rất nghiêm trọng. Đánh giá.")
    assert dispute.severity is None


def test_solver_supplies_additional_verified_law_only_within_token_cap():
    sources = [article(str(i), "Văn bản", exact=True) for i in range(6)]
    evidence = bundle(*sources, textbook("extra", "Tùy chọn"))
    with pytest.raises(PackingError, match="required_source_count"):
        pack_evidence(UnitTokenizer(), evidence, render=json_render)
    packed = pack_evidence(UnitTokenizer(), evidence, render=json_render, solver_law_ids={"5"})
    assert len(packed.kept_ids) == 6 and packed.dropped_ids == ("extra",)
    assert packed.coverage()["solver_law_ids"] == ["5"]
    with pytest.raises(PackingError, match="required_evidence_budget"):
        pack_evidence(UnitTokenizer(), evidence, render=json_render, solver_law_ids={"5"}, evidence_limit=15)
    with pytest.raises(PackingError, match="invalid_solver_law"):
        pack_evidence(UnitTokenizer(), evidence, render=json_render, solver_law_ids={"extra"})


def test_unavailable_stream_never_claims_model_authorship_or_leaks_error(server, monkeypatch):
    client, worker = server
    async def broken(**kwargs):
        yield {"type": "delta", "content": "PRIVATE_DRAFT"}
        yield {"type": "error", "message": "PRIVATE_ERROR"}
        yield {"type": "finish", "done": True, "finish_reason": "stop"}
    monkeypatch.setattr(worker, "stream_chat", broken)
    response = client.post("/api/v1/chat", json=body("Điều 149 BLDS 2015 quy định gì về thời hiệu?"))
    assert response.status_code == 503
    result = response.json()
    assert result["telemetry"]["answer_source"] == "unavailable"
    assert result["telemetry"]["model_attempted"] and not result["telemetry"]["model_authored"]
    assert result["provenance"]["fallback_reason"] == "unavailable"
    assert "PRIVATE_" not in response.text
