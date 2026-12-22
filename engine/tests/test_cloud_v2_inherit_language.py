"""Public synthetic wording controls for one-beneficiary inheritance wills."""
from contextlib import closing
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("These inheritance exercises must use the deterministic path")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("inheritance-language") / "corpus.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture
def api(corpus, tmp_path):
    path = tmp_path / "sessions.db"
    settings = CloudV2Settings(
        corpus_db_path=corpus,
        sessions_db_path=path,
        load_neural_models=False,
    )
    with TestClient(create_app(settings=settings, llm_client=NoModel())) as client:
        yield client, path


def ask(api, query, stream):
    client, path = api
    session_id = "inheritance-language"
    response = client.post("/api/v1/chat", json={
        "session_id": session_id,
        "query": query,
        "archetype_mode": "AUTO",
        "stream": stream,
    })
    assert response.status_code == 200
    if stream:
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.text.rstrip().endswith("data: [DONE]")
        events = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith("data: ") and line != "data: [DONE]"]
        answer = next(event["content"] for event in events if event["type"] == "answer")
        anchor = next(({key: value for key, value in event.items() if key != "type"}
                       for event in events if event["type"] == "symbolic_anchor"), None)
        telemetry = next(event["data"] for event in events if event["type"] == "telemetry")
    else:
        body = response.json()
        assert body["mode"] == "CIVIL_INHERIT"
        answer, anchor, telemetry = body["answer"], body["symbolic_anchor"], body["telemetry"]

    with closing(sqlite3.connect(path)) as connection:
        stored = connection.execute(
            "SELECT role, content, provenance_json, mode FROM turns WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()
    assert [(role, content) for role, content, _, _ in stored] == [
        ("user", query),
        ("assistant", answer),
    ]
    assert stored[-1][3] == "CIVIL_INHERIT"
    history_provenance = json.loads(stored[-1][2])
    assert history_provenance["mode"] == "CIVIL_INHERIT"
    if anchor is not None:
        assert history_provenance["verified_parts"]["symbolic_calculation"] == "complete"
    assert telemetry["raw_llm_used"] is False
    return answer, anchor, telemetry


@pytest.mark.parametrize(("query", "expected"), [
    pytest.param(
        "Bà Nhị mất. Di sản ròng 870 triệu đồng. Hàng thừa kế thứ nhất chỉ còn chồng là Hòa. "
        "Bà Nhị có di chúc hợp pháp, chỉ định bà Phương hưởng toàn bộ di sản. Chia di sản của bà Nhị.",
        {"Hòa": 580_000_000, "Phương": 290_000_000}, id="designation",
    ),
    pytest.param(
        "Ông Đàm qua đời. Hàng thừa kế thứ nhất chỉ còn vợ là Lụa. "
        "Ông Đàm lập di chúc hợp pháp, theo đó anh Sơn được nhận toàn bộ di sản. "
        "Di sản ròng của ông Đàm là 786 triệu đồng. Hãy chia di sản thừa kế.",
        {"Lụa": 524_000_000, "Sơn": 262_000_000}, id="recipient-first",
    ),
    pytest.param(
        "Di sản ròng là 912 triệu đồng. Bà San qua đời. "
        "Bà San lập di chúc hợp pháp cho ông Tuyền toàn bộ di sản. "
        "Hàng thừa kế thứ nhất chỉ còn chồng là Kiệm. Chia di sản của bà San.",
        {"Kiệm": 608_000_000, "Tuyền": 304_000_000}, id="recipient-before-estate",
    ),
])
@pytest.mark.parametrize("stream", [False, True], ids=["json", "sse"])
def test_explicit_single_whole_estate_bequest(api, query, expected, stream):
    answer, anchor, telemetry = ask(api, query, stream)
    assert telemetry["answer_source"] == "symbolic", answer
    assert anchor["status"] == "VERIFIED"
    assert {item["heir_name"]: item["amount_vnd"] for item in anchor["structured_table"]
            if item["amount_vnd"]} == expected
    assert anchor["estate_input"]["amount_vnd"] == sum(expected.values())
    assert "Bảo toàn di sản: ĐẠT" in anchor["arithmetic_steps"][-1]
    assert any("644" in citation for citation in anchor["citations"])
    assert all(name in answer for name in expected)


@pytest.mark.parametrize(("clause", "stream"), [
    pytest.param("chỉ định bà Phương hưởng di sản.", True, id="missing-share"),
    pytest.param("chỉ định bà Phương và bà Cẩm hưởng toàn bộ di sản.", False, id="two-recipients"),
    pytest.param("chỉ định bà Phương hưởng toàn bộ di sản nếu bà Cẩm đồng ý.", True, id="conditional"),
    pytest.param("theo đó bà Phương được nhận toàn bộ di sản hoặc 1/2 di sản.", False, id="alternatives"),
])
def test_missing_or_qualified_bequest_stays_in_clarification(api, clause, stream):
    query = (
        "Bà Nhị mất. Di sản ròng 870 triệu đồng. Hàng thừa kế thứ nhất chỉ còn chồng là Hòa. "
        f"Bà Nhị có di chúc hợp pháp, {clause} Chia di sản của bà Nhị."
    )
    answer, anchor, telemetry = ask(api, query, stream)
    assert anchor is None
    assert telemetry["outcome"] == "clarification"
    assert "phần tài sản được định đoạt" in answer


@pytest.mark.parametrize("with_death_order", [True, False], ids=["proved-order", "missing-order"])
def test_represented_branch_requires_a_proved_death_order(api, with_death_order):
    timing = "Học mất trước bà Trì. " if with_death_order else "Học đã mất. "
    query = (
        "Bà Trì mất không lập di chúc. Di sản ròng 702 triệu. "
        "Chồng là Thuận, con trai Học, con gái Cúc. "
        f"{timing}Học có hai con là Mai và Sầm. Chia di sản."
    )
    answer, anchor, telemetry = ask(api, query, stream=True)
    if with_death_order:
        assert telemetry["answer_source"] == "symbolic", answer
        assert {item["heir_name"]: item["amount_vnd"] for item in anchor["structured_table"]
                if item["amount_vnd"]} == {
                    "Thuận": 234_000_000,
                    "Cúc": 234_000_000,
                    "Mai": 117_000_000,
                    "Sầm": 117_000_000,
                }
        assert any("652" in citation for citation in anchor["citations"])
    else:
        assert anchor is None
        assert telemetry["outcome"] == "clarification"
        assert all(term in answer for term in ("Học", "trước", "cùng", "sau"))




@pytest.mark.parametrize(("query", "expected", "citation"), [
    pytest.param(
        "Ông Mã mất, không để lại di chúc. Di sản ròng 840 triệu. Vợ là Gấm. "
        "Oanh và Quyên đều là con gái còn sống của ông Mã. Chia di sản của ông Mã.",
        {"Gấm": 280_000_000, "Oanh": 280_000_000, "Quyên": 280_000_000},
        "651", id="two-direct-heirs",
    ),
    pytest.param(
        "Thảo, bé Ngà và Triệu là các con đẻ của bà Ngọc. Con trai Lực còn sống. "
        "Di sản ròng là 925 triệu. Bà Ngọc qua đời mà không lập di chúc. "
        "Chồng là Tân. Hãy chia di sản của bà Ngọc.",
        {"Tân": 185_000_000, "Thảo": 185_000_000, "Ngà": 185_000_000,
         "Triệu": 185_000_000, "Lực": 185_000_000},
        "651", id="three-names-and-one-additional-heir",
    ),
    pytest.param(
        "Ông Mã mất, không để lại di chúc. Di sản ròng 840 triệu. Vợ là Gấm. "
        "Con gái Oanh (16 tuổi). Oanh và Quyên đều là con gái của ông Mã. Chia di sản.",
        {"Gấm": 280_000_000, "Oanh": 280_000_000, "Quyên": 280_000_000},
        "651", id="already-listed-heir-with-age",
    ),
    pytest.param(
        "Bà Tài mất không lập di chúc. Di sản ròng 708 triệu đồng. "
        "Chồng là Hộ, con trai Hữu, con gái Tâm. Hữu mất trước bà Tài. "
        "Mai và Sầm đều là con của anh Hữu. Chia di sản.",
        {"Hộ": 236_000_000, "Tâm": 236_000_000, "Mai": 118_000_000, "Sầm": 118_000_000},
        "652", id="same-subject-represented-branch",
    ),
    pytest.param(
        "Ông Mã mất, không để lại di chúc. Di sản ròng 840 triệu. Vợ là Gấm. "
        "Oanh và Quyên đều không phải là con gái của ông Mã. "
        "Hòa và Phương đều là con dâu của ông Mã. Chia di sản.",
        {"Gấm": 840_000_000}, "651", id="denial-and-daughters-in-law",
    ),
])
@pytest.mark.parametrize("stream", [False, True], ids=["json", "sse"])
def test_coordinated_subjects_only_add_proved_child_relations(api, query, expected, citation, stream):
    answer, anchor, telemetry = ask(api, query, stream)
    assert telemetry["answer_source"] == "symbolic", answer
    assert anchor["status"] == "VERIFIED"
    assert {row["heir_name"]: row["amount_vnd"] for row in anchor["structured_table"]
            if row["amount_vnd"]} == expected
    assert any(citation in source for source in anchor["citations"])


@pytest.mark.parametrize(("clause", "term"), [
    pytest.param("Oanh và Quyên đều là con gái của ông Phát.", "nhánh", id="other-parent"),
    pytest.param("Oanh và Quyên đều là con gái còn sống.", "quan hệ", id="unstated-parent"),
    pytest.param("Oanh và Quyên có thể là con gái của ông Mã.", "quan hệ", id="uncertain"),
    pytest.param("Oanh và Quyên không phải đều là con gái của ông Mã.", "quan hệ", id="mixed-denial"),
    pytest.param("Nghe nói Oanh và Quyên đều là con gái của ông Mã.", "quan hệ", id="reported"),
    pytest.param("Oanh và Quyên đều là con gái của ông Mã?", "quan hệ", id="question"),
    pytest.param(
        "Oanh (16 tuổi) và Quyên (20 tuổi) đều là con gái của ông Mã.",
        "quan hệ", id="annotated-roster",
    ),
    pytest.param(
        "Ông Mã không có con. Oanh và Quyên đều là con gái của ông Mã.",
        "quan hệ", id="owner-denies-having-any-child",
    ),
    pytest.param(
        "Ông Mã có hai con là Oanh và Quyên. Oanh, Quyên và Thảo đều là con gái của ông Mã.",
        "danh sách", id="contradicts-a-numbered-roster",
    ),
    pytest.param(
        "Oanh và Quyên đều là con gái của ông Mã. Oanh và Quyên đều không phải là con gái của ông Mã.",
        "quan hệ", id="contradictory-relations",
    ),
    pytest.param(
        "Oanh và Quyên đều là con gái còn sống của ông Mã. Quyên mất trước ông Mã. Quyên không có con.",
        "còn sống", id="contradictory-survival",
    ),
])
def test_unresolved_coordinated_child_claim_never_produces_a_partial_award(api, clause, term):
    query = (
        "Ông Mã mất, không để lại di chúc. Di sản ròng 840 triệu. Vợ là Gấm. "
        f"{clause} Chia di sản của ông Mã."
    )
    answer, anchor, telemetry = ask(api, query, stream=True)
    assert anchor is None, answer
    assert telemetry["outcome"] == "clarification"
    assert term in answer
