"""AUTO must ground civil applications against the actual database and preserve v1 SSE."""
import json

import pytest
from fastapi.testclient import TestClient

from engine.tests.test_cloud_v2_civil_applications import (
    ABUSE, AFTER, AGREEMENT, CAPACITY, EVENT_PHOTO, EXPLICIT_RISK, NO_WRITING, PHOTO, RETENTION, SILENCE, corpus,
)
from engine.tests.test_cloud_v2_qppl_final_audit import fixture_provider
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings


@pytest.mark.parametrize(("query", "expected", "fragment"), [
    (PHOTO, {32, 34}, "thù lao"),
    (EVENT_PHOTO, {32, 34}, "không cần xin đồng ý"),
    (RETENTION, {331, 333}, "bên mua chịu rủi ro"),
    (EXPLICIT_RISK, {331, 333}, "bên bán chịu rủi ro"),
    (NO_WRITING, {331, 333}, "chưa đáp ứng"),
    (ABUSE, {10}, "ngày hợp đồng"),
    (SILENCE, {393}, "không phải là chấp nhận"),
    (AGREEMENT, {393}, "đã thỏa thuận"),
    (CAPACITY, {128, 132}, "đúng lúc xác lập"),
    (AFTER, {128, 132}, "không đủ để yêu cầu"),
])
def test_auto_commits_only_verified_application(corpus, tmp_path, query, expected, fragment):
    calls = []
    settings = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path/"session.db",
                                load_neural_models=False)
    with TestClient(create_app(settings=settings, llm_client=fixture_provider(calls))) as client:
        response = client.post("/api/v1/chat", json={"query": query})
        assert response.status_code == 200
        assert response.text.endswith("data: [DONE]\n\n")
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
        assert [item["type"] for item in events] == ["provenance", "answer", "telemetry"]
        result = events[-1]["data"]
        assert result["outcome"] == "answer" and result["answer_source"] == "evidence_rule"
        assert not calls
        provenance = result["final_provenance"]
        assert expected <= {hit["article_number"] for hit in provenance["statutory_hits"]}
        assert {f"BLDS2015_D{n}" for n in expected} <= set(provenance["verified_parts"]["source_ids"])
        assert result["guardrail"]["audit_target"] == "final_answer"
        answer = events[-2]["content"]
        assert fragment in answer.casefold()
        assert client.app.state.session_store.get_session_turns(provenance["session_id"])[-1]["content"] == answer
