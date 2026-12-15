"""Check both the statutory basis and the allocations for the compulsory share."""

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.contracts.solver_models import HeirNode, InheritanceCaseState
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance


class NoModel:
    async def stream_chat(self, **kwargs):
        pytest.fail("The test should use the symbolic solution")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def estate_corpus(tmp_path_factory):
    db = tmp_path_factory.mktemp("estate-sources") / "civil.db"
    build_vietlaw_db(db)
    return db


def test_testamentary_gift_with_only_adult_work_capable_children_cites_644(estate_corpus, tmp_path):
    cfg = CloudV2Settings(
        corpus_db_path=estate_corpus,
        sessions_db_path=tmp_path / "turns.db",
        load_neural_models=False,
        inheritance_slot_pilot=False,
        prefer_verified_civil=True,
    )
    query = (
        "Bà Hạnh có 960 triệu đồng di sản ròng. "
        "Di chúc hợp pháp chỉ dành 240 triệu di tặng bạn Nghĩa. "
        "Hai con Hoa và Minh đều đủ điều kiện, đã thành niên, có khả năng lao động "
        "và là toàn bộ hàng thứ nhất. Chia di sản."
    )
    with TestClient(create_app(settings=cfg, llm_client=NoModel())) as client:
        response = client.post("/api/v1/chat", json={
            "session_id": "estate-sources", "archetype_mode": "AUTO", "query": query, "stream": False,
        })
    assert response.status_code == 200
    payload = response.json()
    assert payload["telemetry"]["answer_source"] == "symbolic"
    check = payload["answer"].split("Bước 3", 1)[1].split("Bước 4", 1)[0]
    assert "không có người thuộc diện hưởng bắt buộc" in check
    assert "Điều 644 BLDS 2015" in check
    assert "Điều 644 BLDS 2015" in payload["symbolic_anchor"]["citations"]
    assert "BLDS2015_D644" in payload["provenance"]["verified_parts"]["source_ids"]
    assert {r["heir_name"]: r["amount_vnd"] for r in payload["symbolic_anchor"]["structured_table"]} == {
        "Nghĩa": 240_000_000, "Hoa": 360_000_000, "Minh": 360_000_000,
    }


@pytest.mark.parametrize(("spouse_share", "applied", "spouse_award"), [
    ("3/4", False, 675_000_000),
    ("0", True, 600_000_000),
])
def test_positive_bequest_preserves_threshold_and_topup(spouse_share, applied, spouse_award):
    spouse = HeirNode(id="spouse", name="Duyên", relation="SPOUSE", will_share_fraction=spouse_share)
    friend = HeirNode(id="friend", name="Bảo", relation="OTHER_WILL_BENEFICIARY",
                      will_share_fraction={"3/4": "1/4", "0": "1"}[spouse_share])
    result = solve_inheritance(InheritanceCaseState(
        deceased_name="Mẫn", stated_net_estate_vnd=900_000_000, has_valid_will=True, heirs=[spouse, friend],
    ))
    assert result.art_644_applied is applied
    assert "Điều 644 BLDS 2015" in result.citations
    check = next(s for s in result.steps if s.startswith("Bước 4 "))
    assert "Điều 644" in check and "600,000,000" in check
    assert ("không phải trích bù" in check) is (not applied)
    assert {r.heir_id: r.amount_vnd for r in result.allocations} == {
        "spouse": spouse_award, "friend": 900_000_000 - spouse_award,
    }
    assert result.conservation_verified


def test_will_to_friend_with_no_statutory_heirs_keeps_testamentary_method():
    friend = HeirNode(id="friend", name="Bảo", relation="OTHER_WILL_BENEFICIARY", will_share_fraction="1")
    result = solve_inheritance(InheritanceCaseState(
        deceased_name="Mẫn", stated_net_estate_vnd=900_000_000, has_valid_will=True, heirs=[friend],
    ))
    check = next(s for s in result.steps if s.startswith("Bước 4 "))
    assert "không có người thuộc diện hưởng bắt buộc" in check
    assert "Điều 644 BLDS 2015" in result.citations
    assert result.art_644_applied is False
    assert result.allocations[0].amount_vnd == 900_000_000
    assert result.conservation_verified


@pytest.mark.parametrize("valid_but_ineffective", [False, True])
def test_pure_intestacy_has_no_compulsory_share_citation(valid_but_ineffective):
    child = HeirNode(id="child", name="Vân", relation="CHILD", age=12)
    earlier = HeirNode(id="earlier", name="Sơn", relation="OTHER_WILL_BENEFICIARY",
                        status="PREDECEASED", will_share_fraction="1")
    result = solve_inheritance(InheritanceCaseState(
        deceased_name="Tuyết", stated_net_estate_vnd=900_000_000, has_valid_will=valid_but_ineffective,
        heirs=[child, earlier] if valid_but_ineffective else [child],
    ))
    check = next(s for s in result.steps if s.startswith("Bước 4 "))
    assert "Chia thuần theo pháp luật" in check
    assert "Điều 644 BLDS 2015" not in result.citations
    assert result.art_644_applied is False
    assert result.allocations[0].amount_vnd == 900_000_000
    assert result.conservation_verified


def test_explicit_disinheritance_still_triggers_compulsory_topup_without_a_bequest():
    spouse = HeirNode(id="spouse", name="Duyên", relation="SPOUSE", status="DISINHERITED")
    child = HeirNode(id="child", name="Bảo", relation="CHILD", age=25)
    result = solve_inheritance(InheritanceCaseState(
        deceased_name="Mẫn", stated_net_estate_vnd=900_000_000, has_valid_will=True, heirs=[spouse, child],
    ))
    assert result.art_644_applied
    assert "Điều 644 BLDS 2015" in result.citations
    assert {r.heir_id: r.amount_vnd for r in result.allocations} == {"spouse": 300_000_000, "child": 600_000_000}
    assert result.conservation_verified
