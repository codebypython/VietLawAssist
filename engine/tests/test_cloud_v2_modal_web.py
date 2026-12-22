import asyncio
import hashlib
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient
from starlette.responses import JSONResponse

from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
from VietLawAssist_Cloud_V2.deploy.modal_web import (
    LiveGate, PrivateLLM, Restricted, MODEL, request_deadline,
)

ORIGIN = "https://test.example.org"


def mock_worker(mode="ok"):
    async def generate(payload):
        if mode == "wait":
            await asyncio.sleep(1)
        if mode == "error":
            raise RuntimeError("private detail")
        if mode != "empty":
            yield "abc"
    return SimpleNamespace(generate=SimpleNamespace(remote_gen=SimpleNamespace(aio=generate)))


@pytest.mark.parametrize("mode", ["ok", "wait", "error", "empty"])
@pytest.mark.parametrize("timed", [True, False])
def test_live_bridge(mode, timed):
    async def check():
        model = PrivateLLM(mock_worker(mode), time.time()+120 if timed else None)
        assert not (await model.check_ready())["ready"]
        token = request_deadline.set(time.monotonic() + (.04 if mode=="wait" else 4))
        try:
            async def stream():
                return [v async for v in model.stream_chat(messages=[{"role":"user","content":"abc"}],temperature=.05)]
            if mode == "ok":
                assert await stream() == [{"type":"delta","content":"abc"},{"type":"finish","finish_reason":"stop","done":True}]
                assert MODEL in (await model.check_ready())["served_models"]
            else:
                with pytest.raises(CloudLLMError) as error:
                    await stream()
                assert "private detail" not in str(error.value)
        finally:
            request_deadline.reset(token)
    asyncio.run(check())


def test_web_access_lifetime_and_isolation():
    async def reply(scope, receive, send):
        await JSONResponse({"guest":dict(scope["headers"])[b"x-vietlaw-pilot-login"].decode()})(scope, receive, send)
    keys = {hashlib.sha256(str(i).encode()).digest():"pilot"+str(i) for i in range(1,5)}
    gate = LiveGate(Restricted({key:reply for key in keys.values()}),ORIGIN,keys,int(time.time())+7500)
    a,b = (TestClient(gate,base_url=ORIGIN) for _ in range(2))
    def login(c,n):
        return c.post("/pilot/login",data={"code":str(n)},headers={"origin":ORIGIN},follow_redirects=False)
    assert "Qwen" in a.get("/pilot").text
    assert a.get("/api/v1/corpus/codes").status_code==401
    assert login(a,1).status_code==login(b,2).status_code==303
    assert a.get("/").json()["guest"]=="pilot1"
    assert b.get("/").json()["guest"]=="pilot2"
    assert a.get("/api/v1/telemetry").status_code==404
    assert a.post("/api/v1/model/wake",headers={"origin":ORIGIN}).status_code==404
    assert a.post("/api/v1/feedback",headers={"origin":ORIGIN}).status_code==403
    assert a.post("/pilot/logout",headers={"origin":ORIGIN},follow_redirects=False).status_code==303
    assert login(a,1).status_code==303
    assert login(a,2).status_code==409
    for _ in range(8):
        assert a.post("/api/v1/chat",headers={"origin":ORIGIN}).status_code==200
    assert a.post("/api/v1/chat",headers={"origin":ORIGIN}).status_code==429
    assert b.post("/api/v1/chat",headers={"origin":ORIGIN}).status_code==200
    gate.close()
    assert login(a,1).status_code==401
    assert b.get("/api/v1/model/status").status_code==401


def test_scoped_login_discloses_coverage_and_ai_state():
    gate = LiveGate(None,ORIGIN,{hashlib.sha256(str(i).encode()).digest():f"pilot{i}" for i in range(1,5)},int(time.time())+300)
    c = TestClient(gate,base_url=ORIGIN)
    page = c.get("/pilot").text
    assert "713" in page and "Qwen2.5-7B" in page
    assert "chỉ có một số điều" in page and "GMT+7" in page
    assert "một lần" not in page
