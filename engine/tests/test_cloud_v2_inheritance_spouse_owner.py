"""Keep the spouse relation anchored to the estate owner through AUTO."""
from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("This estate must stay on the deterministic path")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("inheritance-spouse-owner") / "corpus.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture(params=[False, True])
def client(corpus, tmp_path, request):
    settings = CloudV2Settings(corpus_db_path=corpus,
                               sessions_db_path=tmp_path / "sessions.db",
                               load_neural_models=False, inheritance_follow_up=request.param)
    with TestClient(create_app(settings=settings, llm_client=NoModel())) as client:
        yield client


def ask(client, spouse_detail):
    query = ("Ông Giáp qua đời, không để lại di chúc. Di sản ròng 915 triệu đồng. "
             f"Giáp có hai con là Khoa và Lệ. {spouse_detail} Chia di sản theo pháp luật.")
    response = client.post("/api/v1/chat", json={
        "query": query, "stream": False, "archetype_mode": "AUTO",
    })
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "CIVIL_INHERIT"
    assert body["telemetry"]["answer_source"] == "symbolic", body["answer"]
    return {row["heir_name"]: (row["amount_vnd"], row["exact_fraction"])
            for row in body["symbolic_anchor"]["structured_table"]}


@pytest.mark.parametrize("spouse", ["Vợ ông là Mơ.", "Vợ là Mơ."])
def test_living_wife_of_the_decedent_keeps_her_first_order_share(client, spouse):
    shares = ask(client, f"{spouse} Mơ còn sống lúc mở thừa kế.")
    assert shares == {name: (305_000_000, "1/3") for name in ("Mơ", "Khoa", "Lệ")}


def test_predeceased_wife_does_not_receive_a_share(client):
    shares = ask(client, "Vợ ông là Mơ. Mơ qua đời trước ông Giáp.")
    assert shares == {"Mơ": (0, "0"), "Khoa": (457_500_000, "1/2"), "Lệ": (457_500_000, "1/2")}


def test_wife_of_a_son_is_not_the_decedents_wife(client):
    shares = ask(client, "Khoa có vợ là Mơ. Mơ còn sống lúc mở thừa kế.")
    assert shares == {"Khoa": (457_500_000, "1/2"), "Lệ": (457_500_000, "1/2")}
