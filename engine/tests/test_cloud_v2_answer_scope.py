"""Exercise legal citation repair through AUTO, with real FTS and fake model text."""
import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


REQUEST = "Giải thích khoản 2 Điều 21 Bộ luật Dân sự 2015 và cho ví dụ."
OTHER = "Khoản 3 Điều 21 BLDS 2015 quy định về người từ đủ sáu tuổi đến chưa đủ mười lăm tuổi."
CORRECT = (
    "Khoản 2 Điều 21 BLDS 2015 quy định nguyên văn: “Giao dịch dân sự của người chưa đủ sáu tuổi "
    "do người đại diện theo pháp luật của người đó xác lập, thực hiện.” "
    "Ví dụ, cha hoặc mẹ đại diện con năm tuổi giao kết hợp đồng."
)
ALTERED = CORRECT.replace("sáu tuổi", "bảy tuổi")
INVENTED = "Theo điểm z khoản 2 Điều 21 BLDS 2015, việc này do người đại diện thực hiện."


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("clause_target") / "corpus.db"
    build_vietlaw_db(path)
    return path


def ask(corpus, tmp_path, drafts, stream=False, query=REQUEST):
    messages = []

    def reply(request):
        text = drafts[len(messages)]
        messages.append(json.loads(request.content)["messages"])
        chunk = {"choices": [{"delta": {"content": text}, "finish_reason": "stop"}]}
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    sessions = tmp_path / "sessions.db"
    app = create_app(
        settings=CloudV2Settings(corpus_db_path=corpus, sessions_db_path=sessions, load_neural_models=False),
        llm_client=CloudLLMClient("https://fixture.invalid/v1", "fixture", transport=httpx.MockTransport(reply)),
    )
    with TestClient(app) as client:
        response = client.post("/api/v1/chat", json={"query": query, "stream": stream, "archetype_mode": "AUTO"})
    assert response.status_code == 200
    if stream:
        lines = [s.removeprefix("data: ") for s in response.text.splitlines() if s]
        assert lines[-1] == "[DONE]"
        events = [json.loads(s) for s in lines[:-1]]
        assert [e["type"] for e in events] == ["provenance", "answer", "telemetry"]
        answer, telemetry = events[1]["content"], events[-1]["data"]
    else:
        answer, telemetry = response.json()["answer"], response.json()["telemetry"]
    with sqlite3.connect(sessions) as db:
        assert db.execute("SELECT content FROM turns WHERE role='assistant'").fetchall() == [(answer,)]
    return answer, telemetry["answer_source"], messages


@pytest.mark.parametrize("invalid", [OTHER, ALTERED, INVENTED])
@pytest.mark.parametrize("stream", [True, False])
def test_repair_checks_requested_clause_and_direct_quote(corpus, tmp_path, invalid, stream):
    answer, source, calls = ask(corpus, tmp_path, [invalid, CORRECT], stream)
    assert (len(calls), source, answer) == (2, "llm_repaired", CORRECT)
    assert invalid not in answer


def test_repair_cannot_change_scope_again(corpus, tmp_path):
    answer, source, calls = ask(corpus, tmp_path, [ALTERED, OTHER], True)
    assert len(calls) == 2
    assert source == "evidence_only"
    assert ALTERED not in answer and OTHER not in answer


@pytest.mark.parametrize("text", [CORRECT, OTHER + " " + CORRECT])
def test_inline_comparison_still_allowed(corpus, tmp_path, text):
    answer, source, calls = ask(corpus, tmp_path, [text])
    assert (len(calls), source, answer) == (1, "llm", text)


@pytest.mark.parametrize("question", [
    "Giải thích nội dung của khoản 2 Điều 21 BLDS 2015.",
    "Hãy phân tích quy định tại khoản 2 Điều 21 Bộ luật Dân sự năm 2015.",
])
def test_only_requested_provision_can_satisfy_target(question):
    from types import SimpleNamespace
    from VietLawAssist_Cloud_V2.backend.requested_clause import requested_clause_issue

    article = SimpleNamespace(doc_type="article", law_code="BLDS2015", article_number=21)
    ref = dict(verified=True, law_code="BLDS2015", article_number=21, clause_number=2)
    assert requested_clause_issue(question, [article], [dict(ref, law_code="BLHS2015")])
    assert requested_clause_issue(question, [article], [dict(ref, verified=False)])
    assert requested_clause_issue(question, [article], [ref]) is None
    assert requested_clause_issue(question, [], []) is None
    for prompt in (
        "Khoản 2 Điều 21 BLDS 2015 có liên quan gì đến đại diện?",
        "Giải thích khoản 2 Điều 21 BLDS 2015 và khoản 3 Điều 21 BLDS 2015.",
        "Giải thích khoản 2 Điều 21.",
    ):
        assert requested_clause_issue(prompt, [article], []) is None
