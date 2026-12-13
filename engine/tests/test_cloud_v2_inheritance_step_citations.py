"""An inheritance step must not refer students to a rule the solver did not apply."""

import re

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    db = tmp_path_factory.mktemp("estate-step") / "civil.db"
    build_vietlaw_db(db)
    return db


@pytest.mark.parametrize("mode", ["AUTO", "CIVIL_INHERIT"])
@pytest.mark.parametrize(("family", "successor", "represented"), [
    ("Con trai Luân.", "Luân", False),
    ("Con trai Luân (Luân có một con là Đan).", None, None),
    ("Con trai Luân (Luân có một con là Đan). Luân còn sống lúc mở thừa kế.", "Luân", False),
    ("Con trai Luân (Luân có một con là Đan). Luân mất trước bà Tường.", "Đan", True),
    ("Con trai Luân (Luân có một con là Đan). Luân qua đời cùng thời điểm với bà Tường.", "Đan", True),
])
def test_step_two_matches_applied_statutes(corpus, tmp_path, mode, family, successor, represented):
    query = (
        "Bà Tường qua đời, không để lại di chúc. Tài sản riêng 654 triệu. "
        f"Chồng là Huy. {family} Chia di sản."
    )
    cfg = CloudV2Settings(
        corpus_db_path=corpus, sessions_db_path=tmp_path / "turns.db",
        prefer_verified_civil=True, strict_study_scope=True, inheritance_follow_up=True,
        load_neural_models=False,
    )
    with TestClient(create_app(settings=cfg, llm_client=object())) as client:
        response = client.post("/api/v1/chat", json={
            "session_id": "estate-step", "archetype_mode": mode, "query": query, "stream": False,
        })
        assert response.status_code == 200
        payload = response.json()
        answer = payload["answer"]
        assert answer == client.app.state.session_store.get_recent_turns("estate-step")[0]["content"]
    if represented is None:
        # A descendant is listed but the parent's status is missing.
        assert payload["telemetry"]["outcome"] == "clarification"
        assert payload["symbolic_anchor"] is None
        assert "Luân" in answer and "trước" in answer and "cùng" in answer and "sau" in answer
        assert "Điều 652" not in answer and "327" not in answer
        return
    assert payload["telemetry"]["answer_source"] == "symbolic"
    anchor = payload["symbolic_anchor"]
    amounts = {r["heir_name"]: r["amount_vnd"] for r in anchor["structured_table"] if r["amount_vnd"]}
    assert amounts == {"Huy": 327_000_000, successor: 327_000_000}
    step = answer.split("Bước 2", 1)[1].split("Bước 3", 1)[0]
    assert ("Điều 652" in step) is represented
    assert ("Điều 652" in answer) is represented
    assert ("Điều 652 BLDS 2015" in anchor["citations"]) is represented
    verified = payload["provenance"]["verified_parts"]["source_ids"]
    assert ("BLDS2015_D652" in verified) is represented
    for number in re.findall(r"Điều\s+(\d+)", answer):
        assert f"BLDS2015_D{number}" in verified
