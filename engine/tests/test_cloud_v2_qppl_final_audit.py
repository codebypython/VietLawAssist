"""The answer visible on JSON/SSE must match the persisted QPPL audit."""
from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

import VietLawAssist_Cloud_V2.backend.app as chat_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


QUERY = "Xác định giả định, quy định và chế tài của khoản 1 Điều 132 BLHS 2015."
BAD_DRAFT = "Theo khoản 99 Điều 132 BLHS 2015, bài phân tích đã hoàn tất."


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("qppl-audit") / "corpus.db"
    assert build_vietlaw_db(path)["corpus_sha256"] == "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"
    return path


def fixture_provider(calls, model_error=False, replies=(BAD_DRAFT,)):
    def upstream(request):
        calls.append(request)
        if model_error:
            return httpx.Response(503, text="fixture offline")
        reply = replies[min(len(calls) - 1, len(replies) - 1)]
        chunks = [
            {"choices": [{"delta": {"content": reply}, "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ]
        wire = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=wire)
    return CloudLLMClient("http://mock.invalid/v1", "fixture", transport=httpx.MockTransport(upstream))


def exchange(corpus, session_db, *, query=QUERY, stream=False, model_error=False, replies=(BAD_DRAFT,)):
    config = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=session_db, load_neural_models=False)
    calls = []
    llm_client = fixture_provider(calls, model_error, replies)
    with TestClient(chat_app.create_app(settings=config, llm_client=llm_client)) as cli:
        r = cli.post("/api/v1/chat", json={
            "query": query, "session_id": "visible-audit", "stream": stream, "archetype_mode": "QPPL_STRUCTURE",
        })
    if stream:
        assert r.status_code == 200
        assert "data: [DONE]" in r.text
        events = [json.loads(line[6:]) for line in r.text.splitlines()
                  if line.startswith("data: ") and line != "data: [DONE]"]
        visible = {
            "answer": next(e["content"] for e in events if e["type"] == "answer"),
            "telemetry": next(e["data"] for e in events if e["type"] == "telemetry"),
            "provenance": [e["data"] for e in events if e["type"] == "provenance"][-1],
        }
    else:
        assert r.status_code == (503 if model_error else 200)
        visible = r.json()
    with TestClient(chat_app.create_app(settings=config, llm_client=fixture_provider([]))) as reopened:
        last = reopened.app.state.session_store.get_session_turns("visible-audit")[-1]
    assert last["role"] == "assistant"
    assert visible["answer"] == last["content"]
    return visible, last, len(calls)


@pytest.mark.parametrize("stream", [False, True])
def test_fallback_audits_visible_rule_instead_of_rejected_draft(corpus, tmp_path, stream):
    visible, stored, calls = exchange(corpus, tmp_path / "sessions.db", stream=stream)
    telemetry = visible["telemetry"]
    guard = telemetry["guardrail"]
    assert telemetry["answer_source"] == visible["provenance"]["answer_source"] == "evidence_rule"
    assert calls == 2
    assert "Khoản 1 Điều 132 BLHS 2015" in visible["answer"]
    assert "Khoản 99" not in visible["answer"]
    assert guard["status"] == "REFERENCE_EXISTS"
    assert guard["total_citations"] == guard["verified_count"] == 1
    assert guard["claim_entailment"] == "NOT_CHECKED"
    assert guard["citation_scope"] == "corpus_references"
    assert guard["audit_target"] == "final_answer"
    assert guard["citations"][0]["clause_number"] == 1
    assert guard["citations"][0]["source_verification_status"] == "curated_unverified"
    assert [entry["stage"] for entry in telemetry["rejected_draft_audits"]] == ["draft", "repair"]
    assert all(entry["verified_count"] == 0 for entry in telemetry["rejected_draft_audits"])
    assert guard == json.loads(stored["telemetry_json"])["guardrail"]
    assert json.loads(stored["provenance_json"]) == visible["provenance"]


@pytest.mark.parametrize("extra", [
    "Theo khoản 99 Điều 132 BLHS 2015.",
    "Trong mọi trường hợp, người phạm tội phải bị phạt tù chung thân.",
])
def test_rule_with_valid_reference_and_unsupported_addition_is_rejected(corpus, tmp_path, monkeypatch, extra):
    original = chat_app.inspect_qppl

    def bad_rule(*args, **kwargs):
        rule = original(*args, **kwargs)
        return replace(rule, answer=rule.answer + "\n\n" + extra)

    monkeypatch.setattr(chat_app, "inspect_qppl", bad_rule)
    visible, stored, _ = exchange(corpus, tmp_path / "sessions.db")
    assert visible["telemetry"]["answer_source"] != "evidence_rule"
    assert extra not in visible["answer"]
    assert visible["telemetry"]["guardrail"]["claim_entailment"] == "NOT_CHECKED"
    assert visible["telemetry"]["guardrail"] == json.loads(stored["telemetry_json"])["guardrail"]


@pytest.mark.parametrize("stream", [False, True])
def test_upstream_failure_or_missing_source_do_not_claim_entailment(corpus, tmp_path, stream):
    offline, stored, calls = exchange(corpus, tmp_path / "offline.db", stream=stream, model_error=True)
    assert offline["telemetry"]["outcome"] == "error"
    assert offline["telemetry"]["answer_source"] == "unavailable"
    assert offline["telemetry"]["guardrail"]["claim_entailment"] == "NOT_CHECKED"
    assert "**Giả định**" not in offline["answer"]
    assert calls == 1
    assert offline["telemetry"]["guardrail"] == json.loads(stored["telemetry_json"])["guardrail"]

    missing, stored, calls = exchange(corpus, tmp_path / "missing.db", stream=stream,
                                     query=QUERY.replace("khoản 1", "khoản 99"))
    assert missing["telemetry"]["outcome"] == "abstain"
    assert missing["telemetry"]["guardrail"]["verified_count"] == 0
    assert "**Chế tài**" not in missing["answer"]
    assert missing["telemetry"]["guardrail"] == json.loads(stored["telemetry_json"])["guardrail"]
    assert calls == 0


@pytest.mark.parametrize("stream", [False, True])
def test_accepted_repair_keeps_only_its_own_expansion_and_provenance(corpus, tmp_path, stream):
    accepted = (
        "Khoản 1 Điều 132 BLHS 2015 quy định hành vi không cứu giúp người đang nguy hiểm tính mạng. "
        "Nếu xem xét bồi thường thiệt hại ngoài hợp đồng, tham khảo Điều 584 BLDS 2015."
    )
    visible, stored, calls = exchange(
        corpus, tmp_path / "sessions.db", stream=stream, replies=(BAD_DRAFT, accepted),
    )
    guard = visible["telemetry"]["guardrail"]
    provenance = visible["provenance"]
    assert calls == 2
    assert visible["answer"] == accepted
    assert provenance["answer_source"] == "llm_repaired"
    assert guard["audit_target"] == "final_answer"
    assert guard["total_citations"] == guard["verified_count"] == 2
    assert guard["expanded_count"] == 1
    assert [d["doc_id"] for d in provenance["expanded_evidence"]] == ["BLDS2015_D584"]
    assert [row["stage"] for row in visible["telemetry"]["rejected_draft_audits"]] == ["draft"]
    assert json.loads(stored["telemetry_json"])["guardrail"] == guard
    assert json.loads(stored["provenance_json"]) == provenance
