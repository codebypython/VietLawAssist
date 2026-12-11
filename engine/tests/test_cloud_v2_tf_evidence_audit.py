"""TF oral-will audit at the AUTO entry point with a scripted HTTP gateway."""
from pathlib import Path
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend import app as backend
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


RELEASED = (
    "Nhận định sau đúng hay sai, giải thích: Di chúc miệng chỉ được coi là hợp pháp nếu người di chúc miệng "
    "thể hiện ý chí cuối cùng trước mặt ít nhất hai người làm chứng và ngay sau khi người di chúc miệng thể "
    "hiện ý chí cuối cùng, người làm chứng ghi chép lại, cùng ký tên hoặc điểm chỉ."
)
WITNESSES = (
    "người lập nói ý chí cuối cùng trước ít nhất hai người làm chứng, "
    "họ ngay sau đó ghi chép và cùng ký tên hoặc điểm chỉ"
)
NECESSARY = "Đúng hay sai: Di chúc bằng lời nói chỉ hợp pháp nếu " + WITNESSES + "."
SUFFICIENT = "Đúng hay sai: Di chúc bằng lời nói chỉ cần " + WITNESSES + "."
ACTS = "Người lập thể hiện ý chí trước ít nhất hai người làm chứng, họ ghi chép ngay và cùng ký tên hoặc điểm chỉ."
CONFIRMATION = (
    "Khoản 5 Điều 630 BLDS còn yêu cầu công chứng viên hoặc cơ quan có thẩm quyền chứng thực xác nhận "
    "chữ ký hoặc điểm chỉ của người làm chứng trong 05 ngày làm việc kể từ ngày thể hiện ý chí cuối cùng."
)
VALID = "ĐÚNG. Đây là điều kiện cần. " + ACTS + " " + CONFIRMATION
VALID_PROSE = "Kết luận: Nhận định này là đúng. " + ACTS + " " + CONFIRMATION
VALID_REFERENCE = "Nhận định đúng. Yêu cầu về người làm chứng nêu trong nhận định là điều kiện cần. " + CONFIRMATION
SUFFICIENT_REJECTED = "SAI. Chỉ thực hiện các điều kiện về người làm chứng nêu trong nhận định thì chưa đủ. " + CONFIRMATION
OMITTED_WITNESSES = "ĐÚNG. " + CONFIRMATION
OMITTED_SIGNING = "ĐÚNG. Người lập nói trước ít nhất hai người làm chứng và họ ghi chép ngay. " + CONFIRMATION
INVERTED_IN_PROSE = VALID + " Chỉ cần đủ người làm chứng và họ ghi chép, ký tên thì di chúc miệng đã hợp pháp."
QUOTED_COUNTEREXAMPLE = VALID + ' Không thể kết luận “chỉ cần đủ người làm chứng thì đã hợp pháp”.'
CALENDAR_QUERY = "Đúng hay sai: Chữ ký người làm chứng di chúc miệng phải được chứng thực trong 5 ngày theo lịch."
CALENDAR_REJECTED = "Nhận định sai. " + CONFIRMATION
WRONG_SIDE = "SAI. " + ACTS + " " + CONFIRMATION
SUPPORTED_WRONG_VERDICT = "ĐÚNG. " + ACTS + " " + CONFIRMATION
BOGUS_REFERENCE = VALID.replace("Khoản 5 Điều 630", "Khoản 99 Điều 630")


@pytest.fixture(scope="module")
def corpus(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("tf-evidence") / "vietlaw_v2.db"
    identity = build_vietlaw_db(path)
    assert identity["corpus_sha256"] == "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"
    return path


@pytest.mark.parametrize(
    ("query", "draft", "revision", "expected_source", "first_reason"),
    [
        pytest.param(RELEASED, VALID, VALID, "llm", None, id="released-exact-valid"),
        pytest.param(NECESSARY, VALID_PROSE, VALID_PROSE, "llm", None, id="valid-verdict-in-prose"),
        pytest.param(NECESSARY, VALID_REFERENCE, VALID_REFERENCE, "llm", None, id="valid-necessary-by-reference"),
        pytest.param(NECESSARY, QUOTED_COUNTEREXAMPLE, VALID, "llm", None, id="quoted-rejected-sufficiency"),
        pytest.param(CALENDAR_QUERY, CALENDAR_REJECTED, VALID, "llm", None, id="calendar-rule-needs-no-witness-repetition"),
        pytest.param(NECESSARY, OMITTED_WITNESSES, VALID, "llm_repaired", "witness", id="missing-witness-rule"),
        pytest.param(NECESSARY, OMITTED_SIGNING, VALID, "llm_repaired", "witness", id="confirmation-does-not-count-as-signing"),
        pytest.param(NECESSARY, INVERTED_IN_PROSE, VALID, "llm_repaired", "polarity", id="sufficiency-asserted-in-reasoning"),
        pytest.param(RELEASED, WRONG_SIDE, VALID, "llm_repaired", "polarity", id="negating-necessary-premise"),
        pytest.param(SUFFICIENT, SUPPORTED_WRONG_VERDICT, SUFFICIENT_REJECTED, "llm_repaired", "polarity", id="endorsing-sufficiency"),
        pytest.param(NECESSARY, BOGUS_REFERENCE, VALID, "llm_repaired", "citation", id="wrong-clause"),
        pytest.param(RELEASED, WRONG_SIDE, WRONG_SIDE, "evidence_only", "polarity", id="both-answers-rejected"),
    ],
)
@pytest.mark.parametrize("stream", [False, True], ids=["json", "sse"])
def test_oral_will_audit_over_auto(corpus, tmp_path, monkeypatch, query, draft, revision, expected_source, first_reason, stream):
    posts, audits = [], []
    replies = iter((draft, revision))
    original_audit = backend.audit_citations_against_corpus

    def observe(text, *args, **kwargs):
        result = original_audit(text, *args, **kwargs)
        audits.append((text, result["guardrail"]))
        return result

    monkeypatch.setattr(backend, "audit_citations_against_corpus", observe)

    def gateway(request):
        assert request.url.path == "/v1/chat/completions"
        posts.append(json.loads(request.content)["messages"])
        reply = next(replies)
        chunks = [
            {"choices": [{"delta": {"content": reply}, "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ]
        body = "".join(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks)
        return httpx.Response(200, text=body + "data: [DONE]\n\n")

    gateway_client = CloudLLMClient("http://scripted-gateway/v1", "fixture",
                                   transport=httpx.MockTransport(gateway))
    settings = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db",
                               load_neural_models=False, true_false_explain_fallback=False)
    session_id = "oral-will-evidence-audit"
    with TestClient(backend.create_app(settings=settings, llm_client=gateway_client)) as api:
        response = api.post("/api/v1/chat", json={"query": query, "archetype_mode": "AUTO",
                                                 "session_id": session_id, "stream": stream})
        assert response.status_code == 200
        if stream:
            lines = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
            assert lines[-1] == "[DONE]"
            events = {event["type"]: event for line in lines[:-1] if (event := json.loads(line))}
            telemetry = events["telemetry"]["data"]
            visible = events["answer"]["content"]
        else:
            payload = response.json()
            telemetry, visible = payload["telemetry"], payload["answer"]

        sessions = SessionStore(settings.sessions_db_path)
        try:
            turns = sessions.get_session_turns(session_id)
        finally:
            sessions.close()
        assert turns[-1]["role"] == "assistant" and turns[-1]["content"] == visible

    assert telemetry["mode"] == "TRUE_FALSE"
    assert 1 <= len(posts) <= 2
    for messages in posts:
        marker = "[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]"
        evidence = messages[0]["content"].split(marker, 1)[1]
        assert "[BLDS2015 | Điều 630 |" in evidence
        assert "05 ngày làm việc" in evidence
        assert "chữ ký hoặc điểm chỉ" in evidence
    if len(posts) == 2:
        assert posts[1][-2] == {"role": "assistant", "content": draft}
        assert audits[1][0] == revision
    assert audits[0][0] == draft
    first = audits[0][1]
    assert telemetry["answer_source"] == expected_source, (visible, first, audits[-1][1])
    assert telemetry["self_repair_attempted"] is (expected_source != "llm")
    assert telemetry["self_repair_succeeded"] is (expected_source == "llm_repaired")
    assert len(posts) == (1 if expected_source == "llm" else 2)
    if first_reason == "polarity":
        assert first["claim_entailment"] == "CONTRADICTED"
    elif first_reason == "citation":
        assert first["status"] == "UNSUPPORTED_REFERENCE" and first["verified_count"] == 0
    elif first_reason == "witness":
        assert first["claim_entailment"] == "NOT_CHECKED" and "làm chứng" in first["grounding_issue"]

    if expected_source == "evidence_only":
        assert telemetry["outcome"] == "fallback" and visible.startswith("Chưa kiểm chứng")
        assert "SAI." not in visible
        assert telemetry["final_provenance"]["verified_parts"]["source_ids"] == []
        assert telemetry["guardrail"]["audit_target"] == "rejected_candidate"
        assert telemetry["guardrail"]["candidate_stage"] == "repair"
    else:
        assert visible == (draft if expected_source == "llm" else revision)
        assert telemetry["guardrail"]["audit_target"] == "final_answer"
        assert telemetry["guardrail"]["candidate_stage"] == ("draft" if expected_source == "llm" else "repair")
        assert telemetry["guardrail"]["status"] == "REFERENCE_EXISTS"
        assert telemetry["guardrail"]["claim_entailment"] == "NOT_CHECKED"
        assert telemetry["guardrail"]["verified_count"] == telemetry["guardrail"]["total_citations"] == 1
        assert telemetry["final_provenance"]["verified_parts"]["source_ids"] == ["BLDS2015_D630"]
