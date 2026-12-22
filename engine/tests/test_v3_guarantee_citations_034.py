"""Keep both verified Article 339 paragraphs in a guarantee answer and its source links."""

import pytest

from engine.tests.test_v3_chat import BAD_DRAFT, body, server
from engine.tests.test_v3_qhpl_033 import GUARANTEE, corpus


@pytest.fixture(scope="module")
def db(corpus):
    return corpus


def test_guarantee_fallback_links_both_article_339_clauses(server):
    client, worker = server
    query = GUARANTEE.replace("vay tiền Nhung", "vay Nhung 50 triệu đồng")
    worker.drafts = [BAD_DRAFT, BAD_DRAFT]

    response = client.post("/api/v1/chat", json=body(query, as_of="2026-12-14", archetype_mode="QHPL_STRUCTURE"))
    assert response.status_code == 200
    result = response.json()
    assert result["mode"] == "QHPL_STRUCTURE"
    assert result["telemetry"]["answer_source"] == "evidence_rule"
    assert len(worker.calls) == 2
    assert "50 triệu đồng" in result["answer"]
    assert "mười hai triệu đồng" in result["answer"]
    assert "Điều 340" in result["answer"]

    links = {
        link["clause_number"]: link["quote"]
        for link in result["provenance"]["claim_links"]
        if link["source_id"] == "BLDS2015_D339"
    }
    assert set(links) == {1, 2}
    assert "không thực hiện hoặc thực hiện không đúng nghĩa vụ" in links[1]
    assert "chưa đến hạn" in links[2]
