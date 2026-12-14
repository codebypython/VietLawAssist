from concurrent.futures import ThreadPoolExecutor
import asyncio
import threading
import pytest
from research.v3.unified.dev_trace import TraceWorker

@pytest.mark.parametrize("bad", [False, True])
def test_cancelled_request_drains_outstanding_receipt_without_overwriting_portal_response(bad):
    started, release, finished = (threading.Event() for _ in range(3))
    def slow(*_):
        started.set()
        assert release.wait(5)
        finished.set()
        if bad:
            raise ValueError("identity changed")
        return "late answer", "stop"
    messages = [{"role":"system","content":"s"}, {"role":"user","content":
        '{"cau_hoi":"q","can_cu_truy_xuat":"x","ket_qua_bo_giai":null,"du_kien_doi_chieu":null}'}]
    async def run(pool):
        worker = TraceWorker(slow, None, 2048, pool=pool)
        worker.begin("request-1")
        task = asyncio.create_task(anext(worker.stream_chat(messages=messages, temperature=0)))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
            assert not finished.is_set()
            assert worker.attempts[0]["error"]=="LLM_TIMEOUT"
        finally:
            release.set()
        if bad:
            with pytest.raises(ValueError, match="identity changed"):
                worker.settle()
        else:
            worker.settle()
        assert finished.is_set()
        assert worker.attempts[0]["text"] is None
        assert worker.attempts[0]["finish_reason"] is None
    with ThreadPoolExecutor(max_workers=1) as pool:
        asyncio.run(run(pool))
