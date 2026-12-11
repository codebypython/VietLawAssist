"""Check source selection for property damage without assigning legal liability."""
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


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
