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


def request(qhpl_db, tmp_path, query, *answers, mode="AUTO"):
    model = ScriptedModel(*answers)
    settings = CloudV2Settings(
        corpus_db_path=qhpl_db, sessions_db_path=tmp_path / "sessions.db", load_neural_models=False,
    )
    with TestClient(create_app(settings=settings, llm_client=model)) as client:
        response = client.post("/api/v1/chat", json={"query": query, "archetype_mode": mode, "stream": False})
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

@pytest.mark.parametrize(("text", "invented"), (
    ("An mua chiếc xe tại Hà Nội.", "Hà Nội"),
    ("Lan mua truyện của Nam Cao tại hội sách.", "Nam Cao"),
    ("Bích mua máy ảnh từng thuộc sở hữu của ông Hà tại buổi đấu giá.", "Hà"),
))
def test_location_author_or_previous_owner_is_not_the_seller(qhpl_db, tmp_path, text, invented):
    final = "Bên bán: chưa xác định theo đề."
    payload, model = request(qhpl_db, tmp_path, text + " Phân tích cơ cấu quan hệ pháp luật dân sự.",
                             "Bên bán: " + invented + ".", final)
    assert payload["provenance"]["mode"] == "QHPL_STRUCTURE"
    assert "Bên bán: chưa xác định theo đề" in model.calls[0][-1]["content"]
    assert len(model.calls) == 2
    assert payload["answer"] == final


def test_conflicting_seller_claims_are_unresolved(qhpl_db, tmp_path):
    query = ("Thái mua chiếc xe từ bà Loan, nhưng biên bản khác ghi bên bán là ông Khôi. "
             "Phân tích cơ cấu quan hệ pháp luật.")
    final = "Bên bán: chưa xác định theo đề."
    payload, model = request(qhpl_db, tmp_path, query, "Bên bán: Loan.", final)
    assert "Bên mua: Thái" in model.calls[0][-1]["content"]
    assert "Bên bán: chưa xác định theo đề" in model.calls[0][-1]["content"]
    assert payload["answer"] == final


def test_named_seller_overrides_delivery_location(qhpl_db, tmp_path):
    query = ("Thi mua hàng tại Cửa hàng Lá Nhỏ. Địa điểm này chỉ được mượn để giao nhận. "
             "Bên bán là bà Nhung.")
    payload, model = request(qhpl_db, tmp_path, query, "Bên bán: Cửa hàng Lá Nhỏ.", "Bên bán: Nhung.",
                             mode="QHPL_STRUCTURE")
    assert payload["provenance"]["mode"] == "QHPL_STRUCTURE"
    assert "Bên bán: Nhung" in model.calls[0][-1]["content"]
    assert payload["answer"] == "Bên bán: Nhung."


@pytest.mark.parametrize(("mode", "facts"), (
    ("AUTO", "Sỹ (13 tuổi) mua xe tại Cửa hàng Hồng Hạc và biết đây là tài sản do trộm cắp mà có."),
    ("QHPL_STRUCTURE", "Tố (14 tuổi) mua hàng cấm tại Cửa hàng Sa Mạc và biết là hàng cấm."),
))
def test_mixed_criminal_scope_does_not_force_civil_sources(qhpl_db, tmp_path, mode, facts):
    query = facts + " Phân tích cơ cấu quan hệ pháp luật dân sự và phần trách nhiệm hình sự cần đối chiếu."
    payload, _ = request(qhpl_db, tmp_path, query, "Cần đối chiếu riêng hai phạm vi.", mode=mode)
    assert payload["provenance"]["mode"] == "QHPL_STRUCTURE"
    assert any(value.startswith("BLHS2015_") for value in evidence_ids(payload))


def test_explicit_penal_clause_stays_exact(qhpl_db, tmp_path):
    query = ("Tâm mua loa tại Cửa hàng Tre Xanh. Đề yêu cầu dùng khoản 1 Điều 173 BLHS 2015 "
             "để đối chiếu vai trò pháp lý.")
    payload, _ = request(qhpl_db, tmp_path, query, "Đối chiếu khoản 1 Điều 173 BLHS 2015.",
                         mode="QHPL_STRUCTURE")
    assert "BLHS2015_D173" in evidence_ids(payload)
    assert any(hit.get("exact_match") for hit in payload["provenance"]["statutory_hits"]
               if hit["doc_id"] == "BLHS2015_D173")

def test_negated_seller_statement_stays_unresolved(qhpl_db, tmp_path):
    query = ("Phú mua máy ảnh tại hội chợ. Hồ sơ không ghi bên bán là ông Tuấn. "
             "Phân tích cơ cấu quan hệ pháp luật dân sự.")
    _, model = request(qhpl_db, tmp_path, query, "Bên bán: chưa xác định theo đề.")
    assert "Bên bán: chưa xác định theo đề" in model.calls[0][-1]["content"]


def test_illicit_goods_alone_does_not_pin_criminal_age(qhpl_db, tmp_path):
    query = ("Tố (14 tuổi) mua hàng cấm tại Cửa hàng Sa Mạc. "
             "Phân tích cơ cấu quan hệ pháp luật chỉ về dân sự.")
    payload, _ = request(qhpl_db, tmp_path, query, "Cần đối chiếu tính hợp pháp của giao dịch.")
    assert "BLHS2015_D12" not in payload["provenance"]["retrieval_telemetry"]["rubric_context_ids"]

def test_sale_direction_does_not_accept_a_location_as_a_party(qhpl_db, tmp_path):
    query = "Tường bán chiếc loa cho Vinh tại Hải Phòng. Xác định chủ thể của giao dịch."
    right = "Bên mua: Vinh. Bên bán: Tường."
    payload, model = request(qhpl_db, tmp_path, query, "Bên mua: Vinh. Bên bán: Hải Phòng.", right,
                             mode="QHPL_STRUCTURE")
    assert payload["answer"] == right
    assert len(model.calls) == 2
