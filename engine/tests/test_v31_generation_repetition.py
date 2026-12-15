"""Reject degenerate answer streams without publishing partial text or inventing usage."""
import pytest

from engine.tests.test_v3_chat import BAD_DRAFT, GOOD_DRAFT, QUESTION, body, db, server
from VietLawAssist_Cloud_V2.backend import v3_chat

SENTENCE = "Dùng một lời giải giống hệt để lấp phần phân tích còn thiếu. "


@pytest.mark.parametrize("width", [1, 15, 3000])
def test_same_decision_across_chunk_boundaries(width):
    checker = v3_chat.AnswerRepetition()
    example = GOOD_DRAFT + "\n" + SENTENCE * 4
    assert any(checker.feed(example[i:i+width]) for i in range(0, len(example), width))


def test_similar_but_distinct_facts_and_short_lines_are_preserved():
    checker = v3_chat.AnswerRepetition()
    assert not checker.feed(SENTENCE * 3 + "Căn cứ pháp lý.\n" * 6 + SENTENCE * 3)
    assert not checker.feed("".join(f"Hàng thừa kế thứ nhất có người con thứ {k} nhận một suất. " for k in range(10)))


@pytest.mark.parametrize("at_repair", [False, True])
def test_v3_closes_repeating_stream_and_keeps_only_verified_fallback(server, at_repair):
    client, worker = server
    closed = []
    sent = []

    async def stream_chat(**kwargs):
        worker.calls.append(kwargs["messages"])
        if at_repair and len(worker.calls) == 1:
            yield {"type": "delta", "content": BAD_DRAFT}
            yield {"type": "usage", "prompt_tokens": 9, "completion_tokens": 4}
            yield {"type": "finish", "finish_reason": "stop", "done": True}
            return
        try:
            for i in range(101):
                sent.append(i)
                yield {"type": "delta", "content": SENTENCE}
        finally:
            closed.append(True)
        yield {"type": "finish", "finish_reason": "stop", "done": True}

    worker.stream_chat = stream_chat
    request = body(QUESTION)
    reply = client.post("/api/v1/chat", json=request)
    assert reply.status_code == 200
    data = reply.json()
    assert closed == [True] and len(sent) < 10
    assert SENTENCE.strip() not in reply.text
    assert data["telemetry"]["fallback_reason"] == "repetition"
    assert data["telemetry"]["answer_source"] == "evidence_rule"
    assert data["telemetry"]["usage_receipts"] == int(at_repair)
    assert data["telemetry"]["completion_tokens"] == (4 if at_repair else 0)
    assert client.post("/api/v1/chat", json=request).json()["answer"] == data["answer"]
    assert len(worker.calls) == 1 + int(at_repair)


def test_v3_single_packet_rpc_retains_verified_terminal_usage(server):
    client, worker = server

    async def stream_chat(**kwargs):
        worker.calls.append(kwargs["messages"])
        yield {"type": "delta", "content": GOOD_DRAFT + "\n" + SENTENCE * 8}
        yield {"type": "usage", "prompt_tokens": 12, "completion_tokens": 211}
        yield {"type": "finish", "finish_reason": "stop", "done": True}

    worker.stream_chat = stream_chat
    reply = client.post("/api/v1/chat", json=body())
    assert reply.status_code == 200
    meta = reply.json()["telemetry"]
    assert SENTENCE.strip() not in reply.text
    assert meta["fallback_reason"] == "repetition"
    assert meta["usage_receipts"] == 1 and meta["completion_tokens"] == 211
    assert len(worker.calls) == 1


def test_v3_does_not_count_hidden_reasoning(server):
    client, worker = server
    worker.drafts = ["<think>" + SENTENCE * 6 + "</think>" + GOOD_DRAFT]
    reply = client.post("/api/v1/chat", json=body())
    assert reply.json()["answer"] == GOOD_DRAFT
    assert reply.json()["telemetry"]["answer_source"] == "llm"
