"""A dated request must not silently change to the host clock."""
from datetime import date

import pytest

from engine.tests.test_v31_integrated_parts import candidate
from engine.tests.test_v3_chat import body


OLD, NEW = "2027-02-28", "2027-03-01"
QUERY = "Theo Điều 98 Bộ luật Lao động 2019, tiền lương làm thêm giờ tính thế nào?"
BEFORE = "Hành vi xảy ra ngày 28/02/2027."
AFTER = "Hành vi xảy ra ngày 01/03/2027."
BOTH = f"{BEFORE} {AFTER} {QUERY}"


@pytest.mark.parametrize("events, expected", [
    (f"{BEFORE} {AFTER}", ("28/02/2027", "01/03/2027")),
    ("Ngày 28/02/2027 A thực hiện hành vi, ngày 01/03/2027 B thực hiện hành vi.",
     ("28/02/2027", "01/03/2027")),
    ("A phạm tội ngày 28 tháng 02 năm 2027, B phạm tội ngày 2027-03-01.",
     ("28/02/2027", "01/03/2027")),
    ("Hành vi xảy ra ngày 31/02/2027.", ("31/02/2027", "không hợp lệ")),
    ("Hành vi xảy ra ngày 29/02/2027. " + BEFORE, ("29/02/2027", "không hợp lệ")),
    ("Hành vi xảy ra ngày 28/02/2027 và ngày 01/03/2027.", ("28/02/2027", "01/03/2027")),
])
def test_unclear_single_chat_requests_a_day_without_binding_today(candidate, events, expected):
    request = body(f"{events} {QUERY}")
    reply = candidate.post("/api/v1/chat", json=request)
    assert reply.status_code == 200
    data = reply.json()
    p = data["provenance"]
    assert p["answer_source"] == "clarification"
    assert all(term in data["answer"] for term in expected)
    assert not p.get("as_of") and not data["telemetry"].get("as_of")
    assert not p["statutory_hits"] and not data["telemetry"]["model_attempted"]
    assert candidate.post("/api/v1/chat", json=request).json() == data


def test_ambiguous_search_does_not_offer_a_false_edition(candidate):
    result = candidate.get("/api/v1/search", params={"q": BOTH})
    posted = candidate.post("/api/v1/search", json={"query": BOTH})
    for response in (result, posted):
        assert response.status_code == 200
        record = response.json()
        assert not record["results"] and not record.get("as_of")
        assert record["abstain"]["should_abstain"]
        assert "28/02/2027" in record["abstain"]["message_vi"]
        assert "01/03/2027" in record["abstain"]["message_vi"]


def test_explicit_day_selects_the_requested_side_of_the_boundary(candidate):
    for day in (OLD, NEW):
        reply = candidate.post("/api/v1/chat", json=body(BOTH, as_of=day)).json()
        assert reply["provenance"]["as_of"] == day
        hits = reply["provenance"]["statutory_hits"]
        assert any(doc["doc_id"] == "BLLD2019_D98" for doc in hits) == (day == OLD)
        search = candidate.get("/api/v1/search", params={"q": BOTH, "as_of": day}).json()
        assert search["as_of"] == day
        assert any(doc["doc_id"] == "BLLD2019_D98" for doc in search["results"]) == (day == OLD)


@pytest.mark.parametrize("query, day", [
    (f"{BEFORE} {BEFORE}", OLD),
    ("Ngày 28/02/2027 A thực hiện hành vi.", OLD),
    ("A sinh ngày 12/03/2000. A phạm tội ngày 28/02/2027.", OLD),
    ("A sinh ngày 05/02/2004, hành vi xảy ra ngày 01/03/2027.", NEW),
    ("Ngày 29/02/2028 xảy ra hành vi.", "2028-02-29"),
    ("A lập di chúc ngày 01/01/2019. A chết ngày 05/06/2023. Chia di sản của A.", "2023-06-05"),
    ("Ông A qua đời ngày 15/10/2021. Chia thừa kế.", "2021-10-15"),
])
def test_unambiguous_event_beats_history(candidate, query, day):
    retriever = candidate.app.state.unified_rag
    assert retriever.resolve_as_of(query, inherited=date(2025, 1, 1)).isoformat() == day


def test_numbered_parts_keep_independent_days(candidate):
    query = f"Câu 1. {BEFORE} {QUERY}\nCâu 2. {AFTER} {QUERY}"
    p = candidate.post("/api/v1/chat", json=body(query)).json()["provenance"]
    first, second = p["exam"]["parts"]
    assert first["as_of"] == OLD and second["as_of"] == NEW
    assert "BLLD2019_D98" in first["source_ids"] and "BLLD2019_D98" not in second["source_ids"]
    assert {hit["as_of"] for hit in p["statutory_hits"] if hit["doc_id"] == "BLLD2019_D98"} == {OLD}

@pytest.mark.asyncio
@pytest.mark.parametrize("resolved", [False, True])
async def test_paired_clarification_always_preserves_empty_hits(candidate, resolved):
    from types import SimpleNamespace
    from VietLawAssist_Cloud_V2.backend.exam_chat import _paired

    part = SimpleNamespace(label="a", start=0, end=10, mode="CIVIL_INHERIT",
                           depends_on=(), requires_results=())
    trace = SimpleNamespace(exam=SimpleNamespace(parts=[part]))
    req = SimpleNamespace(query="A chết ngày 01/01/2024. B chết ngày 01/01/2025.", as_of=None)
    result = {"status": "answer" if resolved else "clarify", "answer": "Cần bổ sung dữ kiện."}
    answer, rows, meta, stats = await _paired(candidate.app, req, trace, result, None)
    assert not meta["statutory_hits"] and not stats and not rows[0]["as_of"]
    assert rows[0]["status"] == "clarification"
    if resolved:
        assert "01/01/2024" in answer and "01/01/2025" in answer
    else:
        assert answer == result["answer"]
