"""Check source selection for property damage without assigning legal liability."""
import hashlib
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.legal_topics import property_damage_scope
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@pytest.fixture(scope="module")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("damage") / "vietlaw_v2.db"
    build_vietlaw_db(target)
    return target


@pytest.mark.parametrize(("query", "scope", "pinned"), [
    ("Do cẩu thả làm hư hỏng tài sản của người khác, thiệt hại 124 triệu đồng. "
     "Có thể xem xét căn cứ hình sự nào?",
     "negligent", ("BLHS2015_D180", "BLHS2015_D11")),
    ("Một người thấy trước hậu quả hư hỏng tài sản của người khác nhưng tin rằng có thể ngăn được. "
     "Chưa rõ thiệt hại. Hỏi trách nhiệm hình sự?",
     "negligent", ("BLHS2015_D180", "BLHS2015_D11")),
    ("Một người cố ý làm hư hỏng tài sản của người khác với thiệt hại 86 triệu đồng. "
     "Phân tích cấu thành vi phạm pháp luật.",
     "intentional", ("BLHS2015_D178", "BLHS2015_D10")),
    ("Tài sản của người khác bị hư hỏng, thiệt hại 143 triệu đồng. Chưa rõ lỗi và hành vi. "
     "Có thể kết luận tội danh chưa?",
     "undetermined", ("BLHS2015_D180", "BLHS2015_D178")),
    ("Người này nói mình không cố ý làm hư hỏng tài sản của người khác. Hỏi trách nhiệm hình sự?",
     "undetermined", ("BLHS2015_D180", "BLHS2015_D178")),
    ("Tài sản bị hư hỏng do sơ suất. Tôi chỉ hỏi bồi thường dân sự. Cần chứng minh gì?",
     "civil_only", ("BLDS2015_D584", "BLDS2015_D589")),
    ("Một người do vô ý gây thương tích cho người khác. Hãy phân tích cấu thành vi phạm pháp luật.",
     None, ("BLHS2015_D138", "BLHS2015_D11")),
    ("Theo khoản 2 Điều 178 BLHS 2015, dấu hiệu lỗi khi làm hư hỏng tài sản là gì?",
     None, ("BLHS2015_D178",)),
    ("Theo khoản 1 Điều 180 BLHS 2015, cần biết gì khi tài sản người khác bị hư hỏng?",
     None, ("BLHS2015_D180",)),
])
def test_topic_retrieves_sources_and_limits_prompt(corpus, query, scope, pinned):
    mode = detect_archetype_mode(query)
    with CorpusStore(corpus) as store:
        bundle = RAGPipelineV2(store).retrieve(query, mode=mode)
    assert bundle.telemetry.get("property_damage_scope") == scope
    assert tuple(doc.doc_id for doc in bundle.evidence[:len(pinned)]) == pinned
    prompt = build_messages(query=query, mode=mode, evidence_bundle=bundle, symbolic_anchor=None)[0]["content"]
    if scope == "civil_only":
        assert "[PHẠM VI YÊU CẦU]" in prompt and "Chỉ phân tích căn cứ bồi thường dân sự" in prompt
        assert all(doc.law_code != "BLHS2015" for doc in bundle.evidence)
    elif scope:
        assert "Không suy ra tội danh từ từ khóa hoặc số tiền" in prompt
        assert "quan hệ nhân quả và ngưỡng" in prompt
        if "BLHS2015_D180" in pinned:
            assert "100.000.000 đồng" in bundle.formatted_context
    else:
        assert "[PHẠM VI YÊU CẦU]" not in prompt


def test_loss_of_money_is_not_physical_property_damage(corpus):
    query = "Bên mua chưa trả tiền nên bên bán báo thiệt hại tài sản. Hỏi quyền và nghĩa vụ hợp đồng mua bán?"
    with CorpusStore(corpus) as store:
        bundle = RAGPipelineV2(store).retrieve(query, mode=detect_archetype_mode(query))
    assert "property_damage_scope" not in bundle.telemetry
    assert not {"BLHS2015_D178", "BLHS2015_D180"} & set(bundle.telemetry["rubric_context_ids"])


@pytest.mark.parametrize(("query", "scope", "expected", "excluded"), [
    pytest.param(
        "Ông Bình (40 tuổi, nhận thức bình thường) đốt cỏ khô sát kho gỗ của hàng xóm; "
        "ông Bình thấy trước có thể cháy lan nhưng chủ quan cho rằng mình kiểm soát được nên vẫn đốt, "
        "hậu quả làm cháy rụi kho gỗ thiệt hại 150 triệu đồng. "
        "Hãy phân tích cấu thành vi phạm pháp luật của ông Bình.",
        "negligent", (180, 11), (), id="exposed-vppl",
    ),
    pytest.param(
        "Người trông coi do sơ suất khi vận hành bếp, để lửa thiêu rụi nhà kho của bên cho thuê. "
        "Thiệt hại 530 triệu đồng. Hãy phân tích cấu thành vi phạm pháp luật.",
        "negligent", (180, 11), (), id="different-asset-and-fault",
    ),
    pytest.param(
        "Một người cố ý phóng hỏa làm cháy rụi nhà kho của người khác. Thiệt hại 150 triệu đồng. "
        "Hãy phân tích cấu thành vi phạm pháp luật.",
        "intentional", (178, 10), (), id="same-loss-intentional",
    ),
    pytest.param(
        "Lửa thiêu rụi kho hàng của người khác, thiệt hại 150 triệu đồng. "
        "Chưa rõ ai gây cháy và chưa xác định lỗi. Hãy phân tích cấu thành vi phạm pháp luật.",
        "undetermined", (180, 178), (), id="same-loss-unknown",
    ),
    pytest.param(
        "Một người thấy trước lửa có thể lan nhưng tin mình không kiểm soát được. "
        "Sau đó lửa thiêu rụi kho hàng của bên khác, chưa đủ dữ kiện về ý chí của người này. "
        "Hãy phân tích cấu thành vi phạm pháp luật.",
        "undetermined", (180, 178), (), id="belief-negated",
    ),
    pytest.param(
        "Người trông coi thấy trước hậu quả nhưng tin rằng hậu quả sẽ không xảy ra. "
        "Lửa thiêu rụi nhà kho, làm hư hỏng tài sản của người khác với thiệt hại 150 triệu đồng. "
        "Hãy phân tích cấu thành vi phạm pháp luật.",
        "negligent", (180, 11), (), id="forecast-harm-will-not-occur",
    ),
    pytest.param(
        "Người trông coi thấy trước hậu quả nhưng không tin rằng mình kiểm soát được. "
        "Lửa thiêu rụi nhà kho, làm hư hỏng tài sản của người khác với thiệt hại 150 triệu đồng. "
        "Hãy phân tích cấu thành vi phạm pháp luật.",
        "undetermined", (180, 178), (), id="forecast-belief-is-negated",
    ),
    pytest.param(
        "Người trông coi thấy trước hậu quả nhưng tin rằng hậu quả sẽ không xảy ra. "
        "Nhà kho đã cháy rụi. Hãy phân tích cấu thành vi phạm pháp luật.",
        None, (), (180,), id="subject-first-coverage-control",
    ),
    pytest.param(
        "Người trông coi thấy trước hậu quả nhưng tin rằng hậu quả sẽ không xảy ra. "
        "Nhà kho của người hàng xóm đã cháy rụi, thiệt hại 150 triệu đồng. "
        "Hãy phân tích cấu thành vi phạm pháp luật.",
        "negligent", (180, 11), (), id="subject-first-neighbors-property",
    ),
    pytest.param(
        "Sau đó, xưởng của bên cho thuê đã bị thiêu rụi. "
        "Biên bản chưa xác định lỗi và giá trị thiệt hại. Hãy phân tích cấu thành vi phạm pháp luật.",
        "undetermined", (180, 178), (), id="subject-first-passive-loss-not-quantified",
    ),
    pytest.param(
        "Người trông coi sơ suất khi vận hành bếp. Nhà kho của chính người trông coi đã cháy rụi. "
        "Hãy phân tích cấu thành vi phạm pháp luật.",
        None, (), (180,), id="subject-first-self-owned-property",
    ),
    pytest.param(
        "Người trông coi bất cẩn khi vận hành bếp. Nhà kho của người hàng xóm không bị cháy rụi. "
        "Hãy phân tích cấu thành vi phạm pháp luật.",
        None, (), (180,), id="subject-first-negated-loss",
    ),
    pytest.param(
        "Nếu nhà kho của người hàng xóm đã cháy rụi thì cần xác minh nguyên nhân. "
        "Hiện chưa có thiệt hại. Hãy phân tích cấu thành vi phạm pháp luật.",
        None, (), (180,), id="subject-first-hypothetical-loss",
    ),
    pytest.param(
        "Nhà kho của người hàng xóm đã cháy rụi. Một người do vô ý gây thương tích cho người khác. "
        "Chỉ phân tích cấu thành vi phạm pháp luật liên quan đến thương tích.",
        None, (138, 11), (180,), id="subject-first-focus-on-injury",
    ),
    pytest.param(
        "Người trông coi sơ suất, người còn lại có hành vi chưa xác định rõ. "
        "Sau đó lửa thiêu rụi kho hàng của người khác. Hãy phân tích cấu thành vi phạm pháp luật của từng người.",
        "undetermined", (180, 178), (), id="multiple-parties-no-shared-fault",
    ),
    pytest.param(
        "Đám cháy do sơ suất thiêu rụi kho hàng của bên cho thuê. Thiệt hại 150 triệu đồng. "
        "Bài tập phân tích cấu thành vi phạm pháp luật này chỉ hỏi nghĩa vụ bồi thường dân sự.",
        "civil_only", (584, 589), (178, 180), id="same-loss-civil-only",
    ),
    pytest.param(
        "Một người do vô ý gây thương tích cho người khác, chi phí điều trị 150 triệu đồng. "
        "Hãy phân tích cấu thành vi phạm pháp luật.",
        None, (138, 11), (180,), id="same-cost-bodily-injury",
    ),
    pytest.param(
        "Bên mua chậm trả tiền nên bên bán báo thiệt hại tài sản 150 triệu đồng. "
        "Hãy phân tích cấu thành vi phạm pháp luật và nghĩa vụ thanh toán.",
        None, (), (180,), id="same-loss-debt-without-physical-damage",
    ),
])
def test_auto_property_damage_at_http_boundary(corpus, tmp_path, query, scope, expected, excluded):
    """Check ordered provenance and the POST body with the real client and mock transport."""
    evidence_marker = "[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]"
    post_hashes = []
    system_prompts = []

    def upstream(request):
        assert request.method == "POST" and request.url.path == "/v1/chat/completions"
        post_hashes.append(hashlib.sha256(request.content).hexdigest())
        system_prompt = json.loads(request.content)["messages"][0]
        assert system_prompt["role"] == "system"
        system_prompts.append(system_prompt["content"])
        response_chunk = {
            "choices": [{
                "delta": {"content": "Phân tích tình huống cần căn cứ về hành vi, lỗi và hậu quả."},
                "finish_reason": "stop",
            }],
        }
        return httpx.Response(200, text=f"data: {json.dumps(response_chunk)}\n\ndata: [DONE]\n\n")

    llm = CloudLLMClient("http://fixture.invalid/v1", "fixture", transport=httpx.MockTransport(upstream))
    settings = CloudV2Settings(
        corpus_db_path=corpus,
        sessions_db_path=tmp_path / "sessions.db",
        load_neural_models=False,
    )
    with TestClient(create_app(settings=settings, llm_client=llm)) as client:
        response = client.post("/api/v1/chat", json={"query": query, "mode": "AUTO", "stream": False})

    assert response.status_code == 200, response.text
    provenance = response.json()["provenance"]
    assert provenance["mode"] == "VPPL_ELEMENTS"
    assert system_prompts and all(evidence_marker in prompt for prompt in system_prompts)
    excerpts = [prompt.split(evidence_marker, 1)[1] for prompt in system_prompts]
    hits = [hit["doc_id"] for hit in provenance["statutory_hits"]]
    actual_scope = provenance["retrieval_telemetry"].get("property_damage_scope")
    parsed = parse_legal_query(query, mode=detect_archetype_mode(query))
    selector_scope = property_damage_scope(parsed)
    observed_articles = [
        [number for number in (10, 11, 138, 178, 180, 584, 589) if f"Điều {number}." in excerpt]
        for excerpt in excerpts
    ]
    print(f"selector={selector_scope!r} scope={actual_scope!r} top={hits} "
          f"post_sha256={post_hashes} excerpt_articles={observed_articles}")
    assert selector_scope == actual_scope == scope, (selector_scope, actual_scope, scope)

    law_code = "BLDS2015" if scope == "civil_only" else "BLHS2015"
    assert hits[:len(expected)] == [f"{law_code}_D{number}" for number in expected]
    for number in expected:
        assert all(f"Điều {number}." in excerpt for excerpt in excerpts)
    for number in excluded:
        assert f"BLHS2015_D{number}" not in hits
        assert all(f"Điều {number}." not in excerpt for excerpt in excerpts)

    if scope == "civil_only":
        assert all(not doc_id.startswith("BLHS2015_") for doc_id in hits)
        assert "Chỉ phân tích căn cứ bồi thường dân sự" in system_prompts[0]
    elif scope:
        assert "Không suy ra tội danh từ từ khóa hoặc số tiền" in system_prompts[0]
        if 180 in expected:
            assert all("100.000.000 đồng" in excerpt and "tài sản của người khác" in excerpt for excerpt in excerpts)
    else:
        assert "BLHS2015_D180" not in provenance["retrieval_telemetry"]["rubric_context_ids"]
