"""Regressions for the V3 chat and P18 acceptance boundaries."""
from datetime import date

import pytest

from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle
from engine.tests.test_cloud_v2_inheritance_conditional_estate import GROSS, PREFIX, QUESTION, ROSTER, WILL
from engine.tests.test_v3_chat import body, db, server
from engine.tests.test_v3_understanding import ESTATE
from research.v3.unified import p18_baseline


@pytest.mark.parametrize("query, expected", [
    (
        "Hành vi xảy ra ngày 10/06/2025. Điều 54 Luật Ban hành văn bản quy phạm pháp luật 2025 quy định gì?",
        date(2025, 6, 10),
    ),
    (
        "A sinh ngày 02/01/2010, phạm tội ngày 01/01/2025. A có chịu TNHS theo Điều 12 BLHS 2015 không?",
        date(2025, 1, 1),
    ),
])
def test_chat_uses_unambiguous_incident_date(server, query, expected):
    client, _ = server
    response = client.post("/api/v1/chat", json=body(query))
    assert response.status_code == 200
    result = response.json()
    assert result["provenance"]["as_of"] == result["telemetry"]["as_of"] == expected.isoformat()


def test_conditional_solver_cannot_apply_law_from_future(server):
    client, worker = server
    response = client.post(
        "/api/v1/chat",
        json=body(PREFIX + GROSS + ROSTER + WILL + QUESTION, as_of="1980-01-01"),
    )
    assert response.status_code == 200
    reply = response.json()
    assert reply["symbolic_anchor"] is None
    assert reply["provenance"]["verified_parts"] == {
        "source_ids": [], "symbolic_calculation": "none",
    }
    assert "276.666.667" not in reply["answer"]
    assert not worker.calls


def test_p18_does_not_accept_observations_with_unfinished_cases():
    cases = [
        p18_baseline.Case(f"case-{mode}-{i}", f"family-{mode}-{i}", mode, "Đề giả")
        for mode in p18_baseline.MODES for i in range(10)
    ]
    predictions = [
        {"id": case.id, "status": "budget_skip", "rpc_calls": 0, "rpc_completed": 0}
        for case in cases
    ]
    predictions[0].update(status="complete", rpc_calls=1, rpc_completed=1, history_saved=True)
    report = p18_baseline.summarize(cases, predictions, fixture=False)
    assert report["real_model_rpc_observed"]
    assert not report["acceptance_evidence"]


def test_draft_cannot_cite_clause_absent_from_packed_edition(server, monkeypatch):
    """The static corpus has clause 2, but the dated passage contains only clause 1."""
    client, worker = server
    retriever = client.app.state.unified_rag
    full_article = client.app.state.corpus_store.exact_article_lookup("BLDS2015", 317)[0]
    passage = full_article.model_copy(update={
        "content": "1. Bên thế chấp không giao tài sản cho bên nhận thế chấp.",
        "exact_match": True,
    })
    draft = "Theo khoản 2 Điều 317 BLDS 2015, các bên có thể thỏa thuận giao cho người thứ ba giữ tài sản."
    worker.drafts = [draft, draft]

    def retrieve(query, *, mode, as_of, **kwargs):
        return EvidenceBundle(
            query=query,
            mode=mode,
            evidence=[passage],
            corpus_sha256=retriever.store.corpus_sha256,
            abstain=AbstainDecision(
                should_abstain=False,
                reason=AbstainReason.PASS_EVIDENCE,
                message_vi="Có nguồn.",
                has_exact_hit=True,
            ),
        )

    monkeypatch.setattr(retriever, "retrieve", retrieve)
    query = "Phân tích điều kiện của hợp đồng thế chấp tài sản có liên quan tới bên thứ ba."
    response = client.post("/api/v1/chat", json=body(query, as_of="2026-12-14"))
    assert response.status_code == 200
    reply = response.json()
    assert worker.calls
    assert reply["answer"] != draft
    assert reply["telemetry"]["answer_source"] not in {"llm", "llm_repaired"}


def test_inheritance_followup_inherits_incident_date(server):
    client, worker = server
    # Both complete turns must now reach the writer and allow one repair each.
    worker.drafts *= 2
    incident = "2025-06-10"
    original = client.post("/api/v1/chat", json=body(ESTATE, as_of=incident))
    assert original.status_code == 200
    prior = original.json()
    assert prior["provenance"]["as_of"] == incident
    follow = client.post(
        "/api/v1/chat",
        json=body("Nếu ông A còn nợ 150 triệu thì sao?", session_id=prior["session_id"]),
    )
    assert follow.status_code == 200
    answer = follow.json()
    assert answer["provenance"]["interpretation"]["previous_used"], (prior["answer"], answer["answer"])
    assert answer["provenance"]["as_of"] == incident
    assert prior["telemetry"]["model_attempted"] and answer["telemetry"]["model_attempted"]
    assert len(worker.calls) == 4


def test_draft_must_address_both_explicit_legal_sources(server):
    client, worker = server
    draft = (
        "Điều 309 BLDS 2015 quy định bên cầm cố giao tài sản thuộc quyền sở hữu của mình "
        "để bảo đảm thực hiện nghĩa vụ."
    )
    worker.drafts = [draft, draft]
    question = (
        "Hãy giải thích Điều 309 BLDS 2015 và Điều 317 BLDS 2015. "
        "Với từng điều, nêu cách giao tài sản và trường hợp người thứ ba giữ xe."
    )
    response = client.post("/api/v1/chat", json=body(question, as_of="2026-12-14"))
    assert response.status_code == 200
    reply = response.json()
    assert worker.calls
    assert reply["answer"] != draft
    assert reply["telemetry"]["answer_source"] not in {"llm", "llm_repaired"}


def test_future_as_of_stops_before_legal_lookup(tmp_path, db, server):
    """A dated corpus has a known horizon. Reject dates beyond it without lookup."""
    import shutil
    import sqlite3
    from contextlib import closing

    from VietLawAssist_Cloud_V2.backend.app import create_app
    from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
    from fastapi.testclient import TestClient

    legal_db = tmp_path / "legal.db"
    shutil.copy2(db, legal_db)
    with closing(sqlite3.connect(legal_db)) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS corpus_metadata (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO corpus_metadata VALUES ('legal_checked_through', '2026-12-14')")
        conn.commit()
    _, worker = server
    app = create_app(settings=CloudV2Settings(
        corpus_db_path=db,
        sessions_db_path=tmp_path / "dated-state.db",
        v3_enabled=True,
        v3_tokenizer_path=tmp_path,
        v3_legal_db=legal_db,
    ), llm_client=worker)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/chat", json=body("Điều 309 BLDS 2015 quy định gì?", as_of="2030-01-01"),
        )
    assert response.status_code in (200, 422)
    assert not worker.calls
    if response.status_code == 200:
        assert response.json()["provenance"]["abstain"]["should_abstain"]
