"""Route closed intestate rosters through the verified solver in AUTO."""

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


class UnexpectedLLM:
    async def stream_chat(self, **kwargs):
        raise AssertionError("AUTO should route this inheritance exercise to the solver")
        yield


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("auto-roster-corpus") / "verified.sqlite3"
    build_vietlaw_db(path)
    return path


@pytest.fixture
def chat(corpus, tmp_path):
    settings = CloudV2Settings(
        corpus_db_path=corpus,
        sessions_db_path=tmp_path / "sessions.sqlite3",
        load_neural_models=False,
    )
    with TestClient(create_app(settings=settings, llm_client=UnexpectedLLM())) as client:
        yield client


def solve(chat, roster):
    question = (
        "Bà Uyên qua đời không để lại di chúc. Di sản ròng đã xác định là 960 triệu đồng. "
        f"{roster} Hãy chia thừa kế theo pháp luật."
    )
    response = chat.post("/api/v1/chat", json={
        "query": question, "archetype_mode": "AUTO", "stream": False,
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(("roster", "count", "share"), [
    ("Hàng thừa kế thứ nhất chỉ có hai người con. Cả hai đều đủ điều kiện nhận di sản.", 2, 480_000_000),
    ("Hàng thừa kế thứ nhất chỉ gồm ba con đẻ; tất cả đều đủ điều kiện hưởng thừa kế.", 3, 320_000_000),
])
def test_auto_solves_roster_with_separate_verified_eligibility(chat, roster, count, share):
    result = solve(chat, roster)

    assert result["telemetry"]["answer_source"] == "symbolic", result["answer"]
    anchor = result["symbolic_anchor"]
    assert [row["exact_fraction"] for row in anchor["structured_table"]] == [f"1/{count}"] * count
    assert [row["amount_vnd"] for row in anchor["structured_table"]] == [share] * count
    assert "Điều 651 BLDS 2015" in anchor["citations"]
    assert len(anchor["arithmetic_steps"]) == 5


@pytest.mark.parametrize("roster", [
    "Hàng thừa kế thứ nhất chỉ có hai người con.",
    "Hàng thừa kế thứ nhất chỉ có hai người con. Cả ba đều đủ điều kiện nhận di sản.",
    "Hàng thừa kế thứ nhất chỉ có hai người con. Nếu cả hai đều đủ điều kiện nhận di sản thì chia thế nào?",
    "Hàng thừa kế thứ nhất chỉ có hai người con. Cả hai đều đủ điều kiện nhận di sản. Một người con là An.",
    "Hàng thừa kế thứ nhất chỉ có hai người con. Cả hai đều đủ điều kiện nhận di sản. Chưa rõ còn con khác hay không.",
])
def test_auto_preserves_clarification_for_open_or_conflicting_roster(chat, roster):
    result = solve(chat, roster)

    assert result["telemetry"]["answer_source"] == "clarification", result["answer"]
    assert result["symbolic_anchor"] is None
