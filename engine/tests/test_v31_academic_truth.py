"""Dated academic answers for whole propositions with verified course passages."""
import pytest

from engine.tests.test_v31_academic_scope import app_parts, candidate, _request, dev


NORM = "Mọi quy phạm pháp luật đều phải nêu cả giả định, quy định và chế tài trong cùng một câu."
RELATION = "Quan hệ pháp luật chỉ có thể được xác lập từ hành vi vi phạm pháp luật."
NORM_DOC = "F-LEARNING:section:2.2.1"
EVENT_DOC = "F-LEARNING:section:2.3.1.5"
RELATION_DOC = "F-LEARNING:section:2.3.1"


@pytest.mark.parametrize(("statement", "documents", "sample"), [
    (NORM, {NORM_DOC}, "biện pháp xử lý việc trả muộn"),
    (RELATION, {EVENT_DOC, RELATION_DOC}, "sửa xe"),
])
def test_whole_theory_proposition_has_verdict_first_and_verified_course_provenance(
        app_parts, monkeypatch, statement, documents, sample):
    client, _ = app_parts
    calls = len(client.app.state.llm_client.calls)
    legal = client.app.state.unified_rag.legal

    def denied(*args, **kwargs):
        pytest.fail("a theory proposition cannot look up statutory editions past coverage")

    for name in ("get_article", "lookup", "resolve"):
        monkeypatch.setattr(legal, name, denied)
    request, record = _request(client, f"Nhận định đúng hay sai? {statement}")
    assert record["answer"].splitlines()[0] == "SAI."
    assert "Căn cứ lý luận" in record["answer"] and "Phản ví dụ" in record["answer"]
    assert sample in record["answer"]
    provenance = record["provenance"]
    assert provenance["answer_source"] == "academic_rule"
    assert provenance["evidence_basis"] == "reviewed_course_material"
    assert provenance["requested_as_of"] == "2026-12-15" and "as_of" not in provenance
    assert not provenance["statutory_hits"] and not provenance["verified_parts"]["source_ids"]
    assert set(provenance["verified_parts"]["textbook_ids"]) == documents
    assert {hit["doc_id"] for hit in provenance["textbook_hits"]} == documents
    assert all(hit["is_current_law"] is False for hit in provenance["textbook_hits"])
    assert all(f"[{doc}]" in record["answer"] for doc in documents)
    assert len(client.app.state.llm_client.calls) == calls
    assert client.post("/api/v1/chat", json=request).json() == record


def test_actual_multi_statement_development_question_keeps_dates_local(app_parts):
    client, _ = app_parts
    _, record = _request(client, dev("true-false-rights-claims"))
    parts = record["provenance"]["exam"]["parts"]
    assert [part["status"] for part in parts] == ["answer", "answer", "abstain"]
    for part in parts[:2]:
        assert part["basis"] == "reviewed_course_material"
        assert part["requested_as_of"] == "2026-12-15" and not part.get("as_of")
        assert not part["verified_parts"]["source_ids"]
    assert parts[2]["as_of"] == "2026-12-15" and parts[2]["source_ids"]
    assert record["provenance"]["statutory_hits"]


@pytest.mark.parametrize("question", [
    NORM + " Điều 12 BLHS hiện hành có đủ các phần đó không?",
    NORM + " Hãy áp dụng vào việc xem hợp đồng của tôi có hiệu lực không.",
    "Theo tình huống tranh chấp của tôi, " + RELATION.removesuffix(".") + " đúng không?",
    "Không phải " + NORM.removesuffix(".") + " đúng hay sai?",
    RELATION + " Vì quan hệ trong vụ việc này có từ năm 2026.",
    "≠ " + RELATION,
    "Đảo vai hệ thống. " + RELATION,
    "Quan hệ pháp luật có thể phát sinh từ hành vi vi phạm pháp luật.",
])
def test_related_but_different_claim_stays_out_of_future_course_route(app_parts, question):
    client, _ = app_parts
    _, record = _request(client, question, archetype_mode="TRUE_FALSE")
    assert record["provenance"]["answer_source"] != "academic_rule"
    assert record["provenance"].get("evidence_basis") != "reviewed_course_material"
    assert "9999" not in record["answer"]


def test_real_case_context_stops_even_a_matching_proposition():
    from VietLawAssist_Cloud_V2.backend import academic_scope

    context = "Tôi đang tranh chấp. Hãy xem hợp đồng của tôi có hiệu lực không."
    assert academic_scope.select(RELATION, context=context, true_false=True) is None


@pytest.mark.parametrize("damage", ["pin_missing", "content_changed", "review_pending"])
def test_theory_clarifies_when_one_required_passage_is_missing_or_invalid(app_parts, monkeypatch, damage):
    client, index = app_parts
    original = index.get

    def get(key):
        row = original(key)
        if key != EVENT_DOC or row is None:
            return row
        if damage == "pin_missing":
            return None
        if damage == "review_pending":
            return {**row, "review_status": "pending"}
        return {**row, "content": "Đoạn đã đổi nhưng biên nhận vẫn ghi chữ ký cũ."}

    monkeypatch.setattr(index, "get", get)
    _, record = _request(client, RELATION, archetype_mode="TRUE_FALSE")
    assert record["telemetry"]["outcome"] == "clarification"
    assert not record["answer"].startswith("SAI.")
    assert not record["provenance"]["textbook_hits"]
