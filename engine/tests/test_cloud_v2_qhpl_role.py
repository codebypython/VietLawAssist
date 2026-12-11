"""Exercise production QHPL retrieval, prompt, and repair with a scripted CPU upstream."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture(scope="module")
def qhpl_db(tmp_path_factory):
    db = tmp_path_factory.mktemp("qhpl-role") / "corpus.db"
    build_vietlaw_db(db)
    return db


class ScriptedModel:
    def __init__(self, *outputs):
        self.outputs = iter(outputs)
        self.calls = []

    async def stream_chat(self, *, messages, temperature, max_tokens=2048):
        self.calls.append(messages)
        yield {"type": "delta", "content": next(self.outputs)}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


def request(qhpl_db, tmp_path, query, *answers):
    model = ScriptedModel(*answers)
    settings = CloudV2Settings(
        corpus_db_path=qhpl_db, sessions_db_path=tmp_path / "sessions.db", load_neural_models=False,
    )
    with TestClient(create_app(settings=settings, llm_client=model)) as client:
        response = client.post("/api/v1/chat", json={"query": query, "archetype_mode": "AUTO", "stream": False})
    assert response.status_code == 200
    return response.json(), model


def evidence_ids(payload):
    return {hit["doc_id"] for kind in ("statutory_hits", "textbook_hits") for hit in payload["provenance"][kind]}


MINOR_PURCHASE = (
    "Bé Phong (12 tuổi) tự mua bộ linh kiện điện tử của Siêu thị Mặt Trời. "
    "Mẹ Phong là bà Hoa không đồng ý. Người bán đã giao hàng. "
    "Phân tích cơ cấu quan hệ pháp luật dân sự của giao dịch."
)
WRONG_PARTY = "Bên mua: Phong.\nBên bán: Bà Hoa."
CORRECT_PARTY = (
    "Bên mua: Phong.\nBên bán: Siêu thị Mặt Trời.\n"
    "Bà Hoa không đồng ý. Giao dịch không đương nhiên vô hiệu; xem xét khoản 1 Điều 125 BLDS 2015."
)


@pytest.mark.parametrize("draft", (
    WRONG_PARTY,
    "Bên mua: Phong.\nBên bán: Siêu thị Mặt Trời.\nGiao dịch đương nhiên vô hiệu.",
    "Bên mua: Phong.\nBên bán: Siêu thị Mặt Trời.\nGiao dịch vô hiệu đương nhiên.",
))
def test_minor_purchase_anchors_prompt_and_repairs_contradiction(qhpl_db, tmp_path, draft):
    payload, model = request(qhpl_db, tmp_path, MINOR_PURCHASE, draft, CORRECT_PARTY)
    assert payload["provenance"]["mode"] == "QHPL_STRUCTURE"
    assert {"BLDS2015_D21", "BLDS2015_D125", "TH_CH04_SEC03_QHPL_ELEMENTS"} <= evidence_ids(payload)
    assert all(not ref.startswith("BLHS2015_") for ref in evidence_ids(payload))
    assert len(model.calls) == 2
    first = "\n".join(m["content"] for m in model.calls[0])
    assert "Bên mua: Phong" in first
    assert "Bên bán: Siêu thị Mặt Trời" in first
    assert "Mẹ Phong là bà Hoa không đồng ý" in first
    assert "Điều 125" in first and "không đương nhiên vô hiệu" in first
    assert payload["telemetry"]["answer_source"] == "llm_repaired"
    assert payload["answer"] == CORRECT_PARTY


def test_second_wrong_assignment_yields_sources(qhpl_db, tmp_path):
    payload, model = request(qhpl_db, tmp_path, MINOR_PURCHASE, WRONG_PARTY, WRONG_PARTY)
    assert len(model.calls) == 2
    assert payload["telemetry"]["outcome"] == "fallback"
    assert "Bên bán: Bà Hoa" not in payload["answer"]


def test_purchase_for_child_keeps_adult_parties(qhpl_db, tmp_path):
    query = (
        "Bà Lý mua thiết bị phát sóng tại Cửa hàng Long Vân để tặng Hợi (9 tuổi). "
        "Phân tích cơ cấu quan hệ pháp luật của việc mua hàng."
    )
    payload, model = request(qhpl_db, tmp_path, query, "Bên mua: Lý.\nBên bán: Cửa hàng Long Vân.")
    assert all(not ref.startswith("BLHS2015_") for ref in evidence_ids(payload))
    prompt = "\n".join(m["content"] for m in model.calls[0])
    assert "Bên mua: Lý" in prompt and "Bên bán: Cửa hàng Long Vân" in prompt
    assert "BLDS2015_D21" not in evidence_ids(payload)
    assert len(model.calls) == 1


def test_role_anchor_does_not_guess_seller(qhpl_db, tmp_path):
    query = (
        "Bé Lê (9 tuổi) tự mua bộ điện trở. Chưa biết người bán và văn bản đồng ý. "
        "Phân tích cơ cấu quan hệ pháp luật dân sự."
    )
    _, model = request(qhpl_db, tmp_path, query, "Bên mua: Lê.\nBên bán: chưa xác định theo đề.")
    prompt = "\n".join(m["content"] for m in model.calls[0])
    assert "Bên mua: Lê" in prompt and "Bên bán: chưa xác định theo đề" in prompt


def test_missing_explicit_clause_keeps_abstention(qhpl_db, tmp_path):
    query = (
        "Bé An (9 tuổi) mua loa tại Cửa hàng Hạ. "
        "Phân tích cơ cấu quan hệ pháp luật theo khoản 99 Điều 21 BLDS 2015."
    )
    payload, model = request(qhpl_db, tmp_path, query)
    assert payload["telemetry"]["outcome"] == "abstain"
    assert not model.calls
