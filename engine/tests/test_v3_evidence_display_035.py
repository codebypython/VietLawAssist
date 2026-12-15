"""References still guide the reader when neither model attempt passes review."""
import json

import pytest

from engine.tests.test_v3_chat import BAD_DRAFT, body, db, server


WRONG_KIND = (
    "Lan mua 10 quyển vở, người giao đem 10 tập giấy. Hợp đồng ghi rõ loại hàng "
    "và Lan chưa đồng ý thay. Quan hệ nào tồn tại và Lan có những lựa chọn nào?"
)
RENTAL = (
    "Một trung tâm giao phòng học cho nhóm sinh viên dùng bốn buổi có thu tiền. "
    "Người đại diện nhóm ký đúng thẩm quyền. Phân tích chủ thể, khách thể "
    "và quyền nghĩa vụ từ hợp đồng."
)
WRONG_QUANTITY = (
    "Bên mua đặt 12 thùng giấy theo hợp đồng mua bán. Bên giao chỉ đưa 8 thùng "
    "và nói đó là đủ. Phân tích quan hệ pháp luật và cách xử lý khi giao sai số lượng."
)
EXPLICIT = (
    "Điều 439 Bộ luật Dân sự 2015 quy định quyền của bên mua khi bên bán "
    "giao vật sai chủng loại như thế nào?"
)
THEORY = (
    "Phân biệt khách thể của quan hệ pháp luật và đối tượng điều chỉnh "
    "của pháp luật. Cho ví dụ ngắn."
)


@pytest.mark.parametrize(("query", "expected_articles", "times_out"), [
    (WRONG_KIND, (430, 439), True),
    (WRONG_KIND, (430, 439), False),
    (RENTAL, (472, 476, 480, 481), True),
    (WRONG_QUANTITY, (437, 430, 440), False),
    (EXPLICIT, (439,), False),
    (THEORY, (), False),
], ids=["delivery-timeout", "delivery-rejected", "lease", "quantity", "explicit", "theory"])
def test_source_only_prioritizes_governing_references_and_replays(server, query, expected_articles, times_out):
    client, worker = server

    async def stream_chat(*, messages, temperature):
        worker.calls.append(messages)
        if times_out and len(worker.calls) == 2:
            raise TimeoutError("Synthetic timeout during repair")
        yield {"type": "delta", "content": BAD_DRAFT}
        yield {"type": "finish", "done": True, "finish_reason": "stop"}

    worker.stream_chat = stream_chat
    req = body(query, as_of="2026-12-14")
    stream = client.post("/api/v1/chat", json={**req, "stream": True})
    assert stream.status_code == 200
    reply = client.post("/api/v1/chat", json=req).json()
    assert len(worker.calls) == 2
    assert reply["telemetry"]["answer_source"] == "evidence_only"
    assert reply["telemetry"]["outcome"] == "fallback"
    assert all(BAD_DRAFT not in text for text in (stream.text, reply["answer"]))
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: {")]
    assert [event["content"] for event in events if event["type"] == "answer"] == [reply["answer"]]
    sources = reply["answer"].split("\n\nNguồn có thể đối chiếu:\n", 1)[1].splitlines()
    if expected_articles:
        for line, number in zip(sources, expected_articles):
            assert line.startswith(f"- Điều {number}.")
        assert len(sources) >= len(expected_articles)
    else:
        assert not sources[0].startswith("- Điều ")
    hits = reply["provenance"]["statutory_hits"]
    assert [hit["article_number"] for hit in hits[:len(expected_articles)]] == list(expected_articles)
    assert all(hit["as_of_status"] == "active_in_snapshot" for hit in hits[:len(expected_articles)])
    assert reply["provenance"]["verified_parts"]["source_ids"] == []
    turns = client.app.state.session_store.get_session_turns(reply["session_id"])
    assert [turn["role"] for turn in turns] == ["user", "assistant"]
    assert turns[1]["content"] == reply["answer"]
    saved = json.loads(turns[1]["provenance_json"])
    assert saved["statutory_hits"] == hits
    assert saved["answer_source"] == "evidence_only"
