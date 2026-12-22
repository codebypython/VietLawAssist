"""Test that each compound exam part receives law for its own question."""
import json
import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings


class RejectedDraftWorker:
    def __init__(self):
        self.calls = []

    async def stream_chat(self, **kwargs):
        self.calls.append(kwargs["messages"])
        yield {"type": "delta", "content": "Theo Điều 9918 BLDS 2015."}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    stage = os.environ.get("VLA_STAGE_PACKAGE")
    if not stage:
        pytest.skip("Requires the staged legal edition corpus")
    webroot = Path(stage) / "webroot"
    cfg = CloudV2Settings(
        v3_enabled=True, v3_legal_db=webroot / "civil.db",
        v3_legal_sha256=os.environ["VLA_V31_ESTATE_LEGAL_SHA256"],
        v3_academic_db=webroot / "academic.sqlite",
        v3_academic_sha256="ee35c6323fb90d652e8acfe04552df99bb7ab8cd62173e72754f261ed2d4b09b",
        v3_tokenizer_path=webroot / "VietLawAssist_Cloud_V2/runtime_data/tokenizer",
        sessions_db_path=tmp_path_factory.mktemp("exam-source").joinpath("state.sqlite"),
    )
    worker = RejectedDraftWorker()
    with TestClient(create_app(settings=cfg, llm_client=worker)) as client:
        yield client, worker


def call(client, worker, query, day):
    worker.calls.clear()
    response = client.post("/api/v1/chat", json=dict(query=query, request_id=str(uuid4()), as_of=day, stream=False))
    assert response.status_code == 200, response.text
    obj = response.json()
    parts = obj["provenance"]["exam"]["parts"]
    packed = [json.loads(messages[1]["content"])["can_cu_truy_xuat"] for messages in worker.calls
              if len(messages) == 2 and "can_cu_truy_xuat" in messages[1]["content"]]
    return parts, packed

TIME = (
    "Đề ôn tập pháp luật. Phụ lục kể việc người lái xe đi qua nút giao và nói về phòng chống tham nhũng. "
    "Một văn bản hướng dẫn được ban hành sau khi sự việc đã xảy ra. Hãy cho biết mỗi nhận định đúng hay sai.\n"
    "1) Văn bản mới đương nhiên áp dụng cho mọi sự kiện xảy ra trước ngày có hiệu lực.\n"
    "2) Người điều khiển xe phải chấp hành tín hiệu đèn giao thông theo Điều 11 Luật Trật tự, an toàn giao thông đường bộ 2024."
)
SUPPLY = (
    "An đặt mua máy in của cửa hàng Phương, hẹn trả tiền sau khi nghiệm thu. "
    "Phương giao kết một hợp đồng dịch vụ vận chuyển với Lan và cam kết trả cước vận chuyển khi nhận biên bản giao. "
    "Minh cam kết trả thay An nếu An không thanh toán. Lan đã giao máy in nhưng An chưa nghiệm thu. "
    "Phân tích quan hệ pháp luật trong tình huống.\n"
    "1) Lập bảng các quan hệ pháp luật phát sinh, chủ thể, khách thể và nội dung.\n"
    "2) Giải thích thời điểm phải thanh toán tiền mua máy in và cước vận chuyển.\n"
    "3) Xác định hệ quả của cam kết bảo lãnh nếu An tự thanh toán đầy đủ."
)


@pytest.mark.parametrize(("day", "expected"), [
    ("2026-12-15", ("VBQPPL2025_D55", "VBQPPL2025_D58")),
    ("2027-03-01", ()),
])
def test_temporal_proposition_sources_preserve_dates_and_exclude_unrelated_laws(client, day, expected):
    portal, worker = client
    parts, packed = call(portal, worker, TIME, day)
    assert len(parts) == 2 and all(packed)
    focused = parts[0]
    assert focused["as_of"] == day and focused["source"] == "evidence_only"
    assert {x for x in focused["source_ids"] if "_D" in x} == set(expected), focused
    assert any("F-LEARNING" in x or "TB_" in x for x in focused["source_ids"])
    assert "TTATGTDB2024_D11" in parts[1]["source_ids"]
    assert all(opt in packed[0] or f"Điều {opt.split('_D')[1]}" in packed[0] for opt in expected)


@pytest.mark.parametrize(("index", "expected"), [(0, (430, 530, 335)), (1, (440, 533, 339)), (2, (343, 339))])
def test_distinct_civil_obligations_retrieve_their_own_sources(client, index, expected):
    portal, worker = client
    parts, packed = call(portal, worker, SUPPLY, "2026-12-15")
    assert len(parts) == 3
    assert len(packed) == 3, (parts, worker.calls)
    source_ids = parts[index]["source_ids"]
    assert {f"BLDS2015_D{x}" for x in expected} <= set(source_ids), source_ids
    assert not any("_D" in x and not x.startswith("BLDS2015_") for x in source_ids), source_ids
    for number in expected:
        assert f"Điều {number}" in packed[index] or f"BLDS2015_D{number}" in packed[index]


def test_private_equipment_rules_do_not_introduce_road_law(client):
    from engine.tests.test_v31_integrated_parts import dev

    portal, worker = client
    parts, packed = call(portal, worker, dev("violation-consent-case"), "2026-12-15")
    assert len(parts) == len(packed) == 3
    for part, context in zip(parts, packed, strict=True):
        assert part["mode"] == "VPPL_ELEMENTS" and part["source"] == "evidence_only"
        assert {"PR_GT_PLDC_VPPL_ELEMENTS", "F-LEARNING:section:2.4.1.2"} <= set(part["source_ids"])
        assert not any("_D" in key for key in part["source_ids"]), part["source_ids"]
        assert "TTATGTDB2024" not in context and "giao thông đường bộ" not in context.lower()


def test_internal_policy_does_not_hide_a_real_traffic_signal(client):
    portal, worker = client
    query = (
        "Nội quy công ty yêu cầu giao hàng đúng giờ. Nam, 24 tuổi, có đầy đủ năng lực, "
        "lái xe máy trên đường bộ, thấy đèn đỏ tại ngã tư nhưng cố ý vượt qua để kịp giao hàng.\n"
        "a) Phân tích cấu thành vi phạm pháp luật của Nam.\n"
        "b) Phân tích mặt chủ quan, lý trí và ý chí của Nam."
    )
    parts, packed = call(portal, worker, query, "2026-12-15")
    assert len(parts) == 2 and all(p["mode"] == "VPPL_ELEMENTS" for p in parts)
    for part in parts:
        assert "TTATGTDB2024_D11" in part["source_ids"], part
    assert packed and all("Điều 11" in text or "TTATGTDB2024_D11" in text for text in packed)


def test_combined_authority_and_paid_delivery_do_not_import_incidental_laws(client):
    from engine.tests.test_v31_integrated_parts import dev

    portal, worker = client
    parts, packed = call(portal, worker, dev("mixed-library-exam"), "2026-12-15")
    relationship, violation = parts[0], parts[2]
    assert relationship["mode"] == "QHPL_STRUCTURE" and violation["mode"] == "VPPL_ELEMENTS"
    assert {"BLDS2015_D139", "BLDS2015_D141", "BLDS2015_D530"} <= set(relationship["source_ids"])
    assert not any(key.startswith("TTATGTDB") for p in (relationship, violation) for key in p["source_ids"])
    assert packed and "Điều 530" in packed[0]


def test_internal_rules_preserve_cited_and_statutory_issues():
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
    from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
    from VietLawAssist_Cloud_V2.rag.unified_topics import exam_internal_duty

    def internal(text):
        return exam_internal_duty(parse_legal_query(text, mode=ArchetypeMode.VPPL_ELEMENTS))

    assert internal("Theo nội quy thư viện, phải ghi vào sổ trước khi vào kho.")
    assert not internal("Theo nội quy công ty, xử lý kỷ luật lao động theo Điều 122 Bộ luật Lao động 2019.")
    assert not internal("Nội quy trường cấm vượt đèn đỏ khi tham gia giao thông.")
    assert not internal("Quy định của gia đình về việc chia tài sản sau ly hôn.")
