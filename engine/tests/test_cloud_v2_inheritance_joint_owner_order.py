"""AUTO regression for ownership order in declared matrimonial property."""

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


class NoModel:
    async def stream_chat(self, **kwargs):
        pytest.fail("This AUTO route must resolve from the supplied facts")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("joint-owner-order") / "vietlaw_v2.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture
def client(corpus, tmp_path):
    settings = CloudV2Settings(
        corpus_db_path=corpus,
        sessions_db_path=tmp_path / "sessions.db",
        load_neural_models=False,
        inheritance_follow_up=True,
        inheritance_slot_pilot=False,
    )
    with TestClient(create_app(settings=settings, llm_client=NoModel())) as api:
        yield api


def ask(client, holders, extra=""):
    query = (
        f"{holders} có tài sản chung hợp nhất trị giá 1,56 tỷ đồng. "
        "Ông Vũ qua đời không để lại di chúc. Ông Vũ có vợ là bà Quyên. "
        "Ông Vũ có hai con là Phương và Duy. "
        f"{extra}Hãy chia di sản của ông Vũ."
    )
    response = client.post("/api/v1/chat", json={"query": query, "archetype_mode": "AUTO", "stream": False})
    assert response.status_code == 200
    result = response.json()
    assert result["mode"] == "CIVIL_INHERIT"
    return result


@pytest.mark.parametrize("holders", ["Ông Vũ và bà Quyên", "Bà Quyên và ông Vũ"])
def test_same_owners_and_shares_either_order(client, holders):
    result = ask(client, holders)
    assert result["telemetry"]["answer_source"] == "symbolic", result["answer"]
    shares = {row["heir_name"]: (row["amount_vnd"], row["exact_fraction"])
              for row in result["symbolic_anchor"]["structured_table"]}
    assert shares == {"Quyên": (260_000_000, "1/3"), "Phương": (260_000_000, "1/3"), "Duy": (260_000_000, "1/3")}


def test_third_party_instead_of_spouse_requires_ownership_clarification(client):
    result = ask(client, "Ông Vũ và bà Hảo")
    assert result["telemetry"]["outcome"] == "clarification"
    assert result["symbolic_anchor"] is None
    assert "tài sản chung hợp nhất có thuộc" in result["answer"]


def test_stated_but_unknown_ownership_agreement_requires_share_clarification(client):
    result = ask(client, "Bà Quyên và ông Vũ", "Hai vợ chồng có thỏa thuận về tỷ lệ nhưng đề chưa cho tỷ lệ cụ thể. ")
    assert result["telemetry"]["outcome"] == "clarification"
    assert result["symbolic_anchor"] is None
    assert "phần quyền sở hữu" in result["answer"]
