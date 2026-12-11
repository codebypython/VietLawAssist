"""Preserve explicit direct children and parent-owned children through /api/v1/chat."""
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


OPENING = "Ông Viễn qua đời, không để lại di chúc. Di sản ròng 840 triệu đồng. Vợ là Bích. "
QUESTION = " Chia di sản theo pháp luật."
ORDERS = [
    "Trọng qua đời trước ông Viễn.",
    "Trọng qua đời cùng thời điểm với ông Viễn.",
]


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("The inheritance route must reach a deterministic result")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("representation-owner") / "corpus.db"
    assert build_vietlaw_db(path)["corpus_sha256"] == "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"
    return path


@pytest.fixture(params=[False, True])
def client(corpus, tmp_path, request):
    settings = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db",
                               load_neural_models=False, inheritance_follow_up=request.param)
    with TestClient(create_app(settings=settings, llm_client=NoModel())) as api:
        yield api


def ask(client, text):
    response = client.post("/api/v1/chat", json={
        "query": OPENING + text + QUESTION,
        "archetype_mode": "AUTO", "stream": False,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "CIVIL_INHERIT"
    return body


def allocations(body):
    assert body["telemetry"]["answer_source"] == "symbolic", body["answer"]
    table = body["symbolic_anchor"]["structured_table"]
    shares = {row["heir_name"]: (row["amount_vnd"], row["exact_fraction"]) for row in table if row["amount_vnd"]}
    assert sum(amount for amount, _ in shares.values()) == 840_000_000
    return shares


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("first_order", [
    "Viễn có một con trai là Trọng. Con gái Uyên.",
    "Con gái Uyên. Viễn có một con trai là Trọng.",
])
def test_counted_sons_do_not_drop_a_stated_daughter_and_her_sibling_branch(client, order, first_order):
    body = ask(client, f"{first_order} Trọng có hai con là Hiền và Văn. {order}")
    assert allocations(body) == {
        "Bích": (280_000_000, "1/3"), "Uyên": (280_000_000, "1/3"),
        "Hiền": (140_000_000, "1/6"), "Văn": (140_000_000, "1/6"),
    }
    assert any("652" in cite for cite in body["symbolic_anchor"]["citations"])


@pytest.mark.parametrize("order", ORDERS)
def test_uncounted_children_take_only_their_deceased_parents_share(client, order):
    body = ask(client, f"Con trai Trọng. Trọng có con là Hiền và Văn. {order}")
    assert allocations(body) == {"Bích": (420_000_000, "1/2"), "Hiền": (210_000_000, "1/4"),
                                 "Văn": (210_000_000, "1/4")}
    assert any("652" in cite for cite in body["symbolic_anchor"]["citations"])


def test_uncounted_child_of_a_living_child_is_not_a_direct_heir(client):
    body = ask(client, "Con trai Trọng. Trọng còn sống lúc mở thừa kế. Trọng có con là Hiền.")
    assert allocations(body) == {"Bích": (420_000_000, "1/2"), "Trọng": (420_000_000, "1/2")}
    assert all("652" not in cite for cite in body["symbolic_anchor"]["citations"])


def test_unknown_opening_order_stops_without_award(client):
    body = ask(client, "Con trai Trọng. Trọng có con là Hiền. Trọng qua đời.")
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None
    assert all(word in body["answer"] for word in ("Trọng", "trước", "cùng", "sau"))


def test_inconsistent_total_count_stops_without_award(client):
    body = ask(client, "Viễn có một con là Trọng. Con gái Uyên. Trọng có hai con là Hiền và Văn. " + ORDERS[0])
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None
    assert "số lượng" in body["answer"]


def test_unbound_parent_does_not_create_a_direct_heir(client):
    body = ask(client, "Con trai Trọng. Trọng còn sống lúc mở thừa kế. Ông Tần có con là Hiền.")
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None
    assert "quan hệ" in body["answer"] or "cha hoặc mẹ" in body["answer"]



def test_explicitly_other_owned_daughter_is_not_a_direct_child(client):
    body = ask(client, "Viễn có một con trai là Trọng. Trọng có hai con là Hiền và Văn. "
                       "Con gái Hiền của Trọng. " + ORDERS[0])
    assert allocations(body) == {"Bích": (420_000_000, "1/2"), "Hiền": (210_000_000, "1/4"),
                                 "Văn": (210_000_000, "1/4")}
