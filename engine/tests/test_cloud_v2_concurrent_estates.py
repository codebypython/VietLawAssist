"""Separate estates of spouses under Articles 619 and 654."""
import json

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import ArchetypeMode, resolve_symbolic_reply
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


CASE = (
    "Hai vợ chồng bà Loan và ông Phát qua đời cùng lúc năm 2022. "
    "Phát có 1,2 tỷ đồng tài sản riêng, Loan có 630 triệu đồng tài sản riêng. "
    "Không có tài sản chung, nợ và chi phí. Cả hai không để lại di chúc. "
    "Cha mẹ của cả hai đều đã mất. Ông Phát có hai con riêng Bình và Như. "
    "Bà Loan có một con riêng Tú. Không có con chung hay quan hệ chăm sóc, "
    "nuôi dưỡng với bố dượng hoặc mẹ kế. Hãy chia di sản thừa kế của mỗi người."
)


def solve(q):
    return resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, q)


@pytest.mark.parametrize("query", [
    CASE,
    CASE.replace("qua đời cùng lúc", "mất cùng ngày, không thể xác định được ai chết trước"),
    CASE.replace("hai con riêng Bình và Như", "2 con riêng Bình, Như"),
    CASE.replace("Phát có 1,2 tỷ đồng tài sản riêng", "Phát có tài sản riêng là 1200 triệu"),
])
def test_distribute_only_within_each_estate(query):
    reply = solve(query)
    assert reply.source == "symbolic", reply.answer
    assert len(reply.anchor["arithmetic_steps"]) == 5
    assert reply.anchor["estate_conservation"]["net_estate_vnd"] == 1_830_000_000
    assert all(f"Điều {n}" in reply.answer for n in [611, 612, 619, 644, 650, 651, 652, 654])
    rows = reply.anchor["structured_table"]
    assert {(v["estate_owner"], v["heir_name"]): v["amount_vnd"] for v in rows} == {
        ("Phát", "Như"): 600_000_000, ("Phát", "Bình"): 600_000_000, ("Loan", "Tú"): 630_000_000,
    }
    assert "1,830,000,000" in reply.answer and "thế vị" in reply.answer


def test_ownership_not_list_position():
    swapped = CASE.replace("Phát có 1,2", "Loan có 1,2").replace("Loan có 630", "Phát có 630")
    result = solve(swapped)
    assert result.source == "symbolic"
    assert {r["heir_name"]: r["amount_vnd"] for r in result.anchor["structured_table"]} == {
        "Tú": 1_200_000_000, "Như": 315_000_000, "Bình": 315_000_000,
    }


@pytest.mark.parametrize(("old", "new", "need"), [
    ("cùng lúc", "cùng ngày", "thời điểm"),
    ("cùng lúc", "cùng ngày, chưa rõ ai chết trước", "thời điểm"),
    ("cùng lúc", "cùng ngày, Loan chết trước Phát", "thứ tự"),
    ("năm 2022", "năm 2013", "luật"),
    ("nợ và chi phí", "chi phí", "nghĩa vụ"),
    ("nợ và chi phí", "nợ và chi phí. Loan còn nợ 30 triệu", "nghĩa vụ"),
    ("Không có con chung hay", "Có một con chung Hoài. Không có", "con chung"),
    ("hay quan hệ", "và có quan hệ", "nuôi dưỡng"),
    ("hai con riêng", "ba con riêng", "con riêng"),
    ("Như", "Tú", "con riêng"),
    ("Cha mẹ của cả hai đều đã mất", "Mẹ của Loan còn sống", "cha mẹ"),
    ("không để lại di chúc", "để lại di chúc", "di chúc"),
    ("Tú.", "Tú. Tú đã mất trước Loan.", "thế vị"),
    ("Loan có 630", "Phát có 630", "tài sản riêng"),
    ("630 triệu", "-630 triệu", "tài sản riêng"),
    ("năm 2022", "ngày 03-01-2014", "luật"),
    ("năm 2022", "trong một tai nạn", "thời điểm"),
    ("đều đã mất", "đều đã mất sau hai người", "cha mẹ"),
    ("Tú.", "Tú. Loan còn có con gái Duyên.", "con riêng"),
    ("Tú.", "Tú. Phát còn có một căn nhà.", "tài sản riêng"),
    ("Hai vợ chồng", "Vợ chồng đã ly hôn.", "vợ chồng"),
    ("Không có con chung", "Chưa biết có con chung", "con chung"),
])
def test_do_not_guess_omitted_facts(old, new, need):
    result = solve(CASE.replace(old, new))
    assert result.source == "clarification" and need in result.answer.lower(), result.answer


def test_auto_and_persisted_sse_agree(tmp_path):
    class NoPost:
        async def stream_chat(self, **kwargs):
            raise AssertionError("No generation expected")
            yield

    db = tmp_path / "corpus.db"
    build_vietlaw_db(db)
    settings = CloudV2Settings(corpus_db_path=db, sessions_db_path=tmp_path / "history.db",
                               load_neural_models=False)
    with TestClient(create_app(settings=settings, llm_client=NoPost())) as cli:
        data = dict(query=CASE, archetype_mode="AUTO", stream=False, session_id="pair-direct")
        response = cli.post("/api/v1/chat", json=data).json()
        assert response["telemetry"]["answer_source"] == "symbolic"
        data.update(stream=True, session_id="pair-events")
        stream = cli.post("/api/v1/chat", json=data).text
        assert "data: [DONE]" in stream
        events = [json.loads(t[6:]) for t in stream.splitlines() if t.startswith("data: {")]
        final = [e["content"] for e in events if e["type"] in {"answer", "answer_replace"}][-1]
        turns = cli.app.state.session_store.get_session_turns("pair-events")
        assert turns[-1]["content"] == final == response["answer"] == solve(CASE).answer
