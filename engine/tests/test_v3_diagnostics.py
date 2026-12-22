"""D80 diagnostics are never model scores."""
from research.v3.unified.chat_diagnostic import DiagnosticWorker, summarize


def test_attempt_denominator_exposes_skipped_answers():
    rows = [
        dict(id="a", mode="M", action="answer", predicted="M", attempted=True,
             source="evidence_rule", packed=2, history=True, outcome="fallback", status=200),
        dict(id="b", mode="M", action="answer", predicted="M", attempted=False,
             source="clarification", packed=0, history=True, outcome="clarification", status=200),
        dict(id="c", mode="M", action="greet", predicted="M", attempted=False,
             source="scope_greeting", packed=0, history=True, outcome="answer", status=200),
    ]
    result = summarize(rows)
    assert result["expected_answers"] == 2 and result["attempted_answers"] == 1
    assert result["missed_attempts"] == ["b"]
    assert result["attempted_other"] == []
    assert result["acceptance_evidence"] is False


def test_diagnostic_never_uses_labels_or_remote_worker():
    import asyncio

    async def exercise():
        worker = DiagnosticWorker()
        return [chunk async for chunk in worker.stream_chat(messages=[])]

    result = asyncio.run(exercise())
    assert not any(part.get("content") for part in result)
    assert result[-1]["type"] == "error"
