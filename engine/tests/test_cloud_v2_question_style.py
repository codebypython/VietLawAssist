"""Verify question styles on the Cloud V2 AUTO chat request sent to the model."""

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle


COURSE_EXCERPT = (
    "Giáo trình thử nghiệm — Mục Quy tắc xử sự: Quy phạm pháp luật đặt ra "
    "quy tắc xử sự chung, áp dụng nhiều lần khi có đủ điều kiện."
)
MOCK_ANSWER = "Quy tắc xử sự được áp dụng nhiều lần khi có đủ điều kiện."


def evidence_bundle(query, mode):
    return EvidenceBundle(
        query=query,
        mode=mode,
        corpus_sha256="fixture",
        formatted_context=COURSE_EXCERPT,
        abstain=AbstainDecision(
            should_abstain=False,
            reason=AbstainReason.PASS_EVIDENCE,
            message_vi="Căn cứ giáo trình dùng trong kiểm thử.",
        ),
    )


@pytest.fixture
def chat_with_model_capture(tmp_path):
    sent = []

    def handle(request):
        assert request.url.path == "/v1/chat/completions"
        sent.append(json.loads(request.content))
        chunk = {"choices": [{"delta": {"content": MOCK_ANSWER}, "finish_reason": "stop"}]}
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: [DONE]\n\n",
        )

    corpus = tmp_path / "corpus.db"
    build_vietlaw_db(corpus)
    app = create_app(
        settings=CloudV2Settings(
            corpus_db_path=corpus,
            sessions_db_path=tmp_path / "sessions.db",
            load_neural_models=False,
        ),
        rag_pipeline=SimpleNamespace(retrieve=evidence_bundle),
        llm_client=CloudLLMClient("https://fixture.invalid/v1", "fixture", transport=httpx.MockTransport(handle)),
    )
    with TestClient(app) as client:
        yield client, sent


@pytest.mark.parametrize(
    ("query", "style", "guidance"),
    [
        (
            "Chọn nhận định đúng về quy phạm pháp luật và giải thích vì sao loại các phương án còn lại.\n"
            "A. Là quy tắc xử sự chung.\nB. Chỉ dùng đúng một lần.\nC. Chỉ dành cho một người.",
            "Câu hỏi chọn đáp án",
            ("ký hiệu và nội dung phương án", "từng phương án bị loại", "không đoán đáp án"),
        ),
        (
            "Giải thích ngắn gọn quy tắc xử sự trong pháp luật là gì?",
            "Câu hỏi lý thuyết ngắn",
            ("Trả lời trực tiếp", "mục giáo trình hoặc điều khoản", "không suy diễn"),
        ),
    ],
)
def test_auto_sends_grounded_question_style_to_model(chat_with_model_capture, query, style, guidance):
    client, sent = chat_with_model_capture

    response = client.post("/api/v1/chat", json={"query": query, "archetype_mode": "AUTO"})

    assert response.status_code == 200
    assert len(sent) == 1
    payload = sent[0]
    assert payload["temperature"] == 0.4
    instruction = payload["messages"][0]["content"]
    assert f"CHẾ ĐỘ FREE_CHAT ({style})" in instruction
    assert all(item in instruction for item in guidance)
    assert "căn cứ trực tiếp được cung cấp" in instruction
    assert instruction.count(COURSE_EXCERPT) == 1
    assert len(instruction.split("\n\n")[1]) <= 560
    assert payload["messages"][-1] == {"role": "user", "content": query}


def test_auto_recognizes_inline_binary_choices():
    query = "Phát biểu nào sai về quy phạm pháp luật? (a) Áp dụng nhiều lần (b) Áp dụng một lần"
    assert detect_archetype_mode(query) == ArchetypeMode.FREE_CHAT
    messages = build_messages(
        query=query,
        mode=ArchetypeMode.FREE_CHAT,
        evidence_bundle=evidence_bundle(query, ArchetypeMode.FREE_CHAT),
        symbolic_anchor=None,
    )
    assert "chọn phương án sai" in messages[0]["content"]


@pytest.mark.parametrize(
    ("query", "requested_mode", "expected_mode"),
    [
        (
            "Nhận định sau đây đúng hay sai? Quy phạm pháp luật đặt ra quy tắc xử sự chung.",
            "AUTO",
            ArchetypeMode.TRUE_FALSE,
        ),
        (
            "Phân tích cơ cấu quy phạm pháp luật.\nA. Giả định\nB. Quy định\nC. Chế tài",
            "AUTO",
            ArchetypeMode.QPPL_STRUCTURE,
        ),
        (
            "Chọn nhận định đúng. A. Áp dụng nhiều lần B. Áp dụng một lần",
            "GENERAL_THEORY",
            ArchetypeMode.GENERAL_THEORY,
        ),
        ("Cho tôi mẹo ôn môn pháp luật.", "AUTO", ArchetypeMode.FREE_CHAT),
    ],
)
def test_question_styles_leave_other_rubrics_alone(query, requested_mode, expected_mode):
    mode = detect_archetype_mode(query, requested_mode)
    assert mode == expected_mode
    messages = build_messages(
        query=query,
        mode=mode,
        evidence_bundle=evidence_bundle(query, mode),
        symbolic_anchor=None,
    )
    instruction = messages[0]["content"]
    assert "Câu hỏi chọn đáp án" not in instruction
    assert "Câu hỏi lý thuyết ngắn" not in instruction
