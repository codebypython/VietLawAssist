"""Released T04 and authored variants of first-opening family ownership."""
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


T04 = (
    "Khi ông Thiện mất, cả hai người con Bình và Hạ đều còn sống. "
    "Hạ qua đời ba tháng sau ông Thiện và có con là Châu. "
    "Ông Thiện không có di chúc, di sản ròng là 860 triệu đồng, "
    "hai người con là những người duy nhất thuộc hàng thừa kế thứ nhất. "
    "Chỉ tính phần của mỗi người tại thời điểm mở thừa kế của ông Thiện."
)


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("Use deterministic solver or ask about missing facts")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("inh-group-opening") / "corpus.db"
    assert build_vietlaw_db(path)["corpus_sha256"] == "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"
    return path


@pytest.fixture(params=[False, True])
def client(corpus, tmp_path, request):
    cfg = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "session.db",
                          load_neural_models=False, inheritance_follow_up=request.param)
    with TestClient(create_app(settings=cfg, llm_client=NoModel())) as instance:
        yield instance


def ask(client, text):
    response = client.post("/api/v1/chat", json={"query": text, "stream": False})
    assert response.status_code == 200
    return response.json()


def positive_awards(body):
    assert body["telemetry"]["answer_source"] == "symbolic"
    assert body["symbolic_anchor"]["scope"] == "first_estate_only"
    return {
        h["heir_name"]: (h["exact_fraction"], h["amount_vnd"])
        for h in body["symbolic_anchor"]["structured_table"] if h["amount_vnd"]
    }


def test_released_t04_group_and_later_child_are_bound_to_different_parents(client):
    body = ask(client, T04)
    assert positive_awards(body) == {"Bình": ("1/2", 430_000_000), "Hạ": ("1/2", 430_000_000)}
    assert not any("652" in c for c in body["symbolic_anchor"]["citations"])
    assert "di sản thứ hai" in body["answer"]


def test_order_and_money_position_can_change_without_rebinding_roster(client):
    q = (
        "Lan mất hai tháng sau bà Ngà và có một người con là Trọng. "
        "Vào thời điểm bà Ngà qua đời, cả hai người con Lan và Nghi đều còn sống. "
        "Bà Ngà không có di chúc, 926 triệu đồng di sản ròng, chỉ có hai người con ở hàng thứ nhất. "
        "Chỉ xác định phần hưởng của mỗi người tại thời điểm mở thừa kế của bà Ngà."
    )
    assert positive_awards(ask(client, q)) == {"Lan": ("1/2", 463_000_000), "Nghi": ("1/2", 463_000_000)}


def test_later_owner_of_descendant_list_must_be_in_the_first_roster(client):
    q = (
        "Khi ông Triết mất, hai người có mặt Dung và Hòa đều còn sống. "
        "Hòa qua đời ba tháng sau ông Triết và có con là Nguyệt. "
        "Ông Triết không có di chúc, di sản ròng 650 triệu đồng. "
        "Chỉ chia di sản của ông Triết."
    )
    body = ask(client, q)
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None
    assert "quan hệ" in body["answer"] or "cha hoặc mẹ" in body["answer"]


def test_final_recipient_request_stays_partial_with_group_roster(client):
    first_three = T04.rsplit("Chỉ tính", 1)[0]
    body = ask(client, first_three + "Cuối cùng ai nhận cả hai di sản?")
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None
    progress = body["provenance"]["inheritance_progress"]
    assert progress["pending_second_estates"] == ["Hạ"]
    assert {r["heir_name"]: r["amount_vnd"] for r in progress["first_estate_shares"]} == {
        "Bình": 430_000_000, "Hạ": 430_000_000,
    }
    assert "Châu:" not in body["answer"]
