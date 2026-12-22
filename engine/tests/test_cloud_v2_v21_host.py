"""Contract tests for the isolated Modal candidate and queue accounting."""
import asyncio
import hashlib
from types import SimpleNamespace

import pytest

from engine.tests.test_cloud_v2_v21_portal import (
    ADMIN, API, Backing, CONTROL, LIST, login, portal, post, student,
)


def test_history_preserves_telemetry_and_admin_starts_empty(tmp_path):
    with portal(tmp_path, Backing()) as c:
        assert login(c, ADMIN).status_code == 200
        assert c.get(CONTROL).json()["accounts"] == []
        assert student(c).status_code == 200
        live = post(c, {"stream": False}).json()
        past = c.get(LIST + "/1").json()["turns"][0]
        assert past["telemetry"] == live["telemetry"]
        assert past["telemetry"]["model_queue_ms"] == 0
        assert past["answer"] == live["answer"]


def test_private_app_staging_fails_closed(tmp_path):
    from VietLawAssist_Cloud_V2.deploy.modal_campus import validate_stage
    (tmp_path / "civil.db").write_bytes(b"test")
    files = {"civil.db": hashlib.sha256(b"test").hexdigest()}
    with pytest.raises(ValueError):
        validate_stage(tmp_path, files)
    (tmp_path / "unexpected.key").write_bytes(b"test")
    files["unexpected.key"] = files["civil.db"]
    with pytest.raises(ValueError):
        validate_stage(tmp_path, files)


def test_single_worker_queue_and_timeout():
    from VietLawAssist_Cloud_V2.deploy.modal_web import CampusLLM, model_wait
    from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError

    async def run():
        active = peak = 0
        async def generate(data):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            try:
                await asyncio.sleep(.06)
                yield "ok"
            finally:
                active -= 1

        worker = SimpleNamespace(generate=SimpleNamespace(remote_gen=SimpleNamespace(aio=generate)))
        client = CampusLLM(worker)
        async def request():
            current = model_wait.set([0.0])
            try:
                chunks = [c async for c in client.stream_chat(messages=[], temperature=0)]
                assert chunks[-1]["done"]
                return client.queue_ms()
            finally:
                model_wait.reset(current)

        times = await asyncio.gather(*(request() for _ in range(10)))
        assert peak == 4 and active == 0
        assert min(times[4:]) > 35
        client = CampusLLM(worker, budget=.01)
        with pytest.raises(CloudLLMError) as fail:
            await request()
        assert fail.value.code == "LLM_TIMEOUT"
        assert active == 0

    asyncio.run(run())


def test_allow_bundled_math_fonts_only_under_assets():
    from VietLawAssist_Cloud_V2.deploy.modal_campus import ASSET, STATIC
    assert ASSET.fullmatch(STATIC + "assets/KaTeX_Main-Regular-ypZvNtVU.ttf")
    assert not ASSET.fullmatch(STATIC + "assets/../data/a.ttf")
    assert not ASSET.fullmatch(STATIC + "assets/source.js.map")



def test_asgi_registration_uses_sdk_default_retry_policy(monkeypatch):
    from VietLawAssist_Cloud_V2.deploy import modal_campus
    import time
    monkeypatch.setattr(modal_campus, "validate_stage", lambda *args: None)
    class Image:
        def __getattr__(self, name):
            return lambda *a, **k: self
    class App:
        def function(self, **kw):
            assert "retries" not in kw
            assert kw["max_containers"] == 1 and kw["min_containers"] == 0
            assert kw["scaledown_window"] == 20
            return lambda f: f
    mock = SimpleNamespace(Image=Image(), concurrent=lambda **kw: lambda f: f, asgi_app=lambda **kw: lambda f: f)
    assert callable(modal_campus.register_trial(App(),mock,None,{"civil.db":"dummy"},object(),object(),{},
                                                "vl-campus-feda123123",time.time()+60))


def test_time_waiting_for_capacity_is_counted_when_request_times_out():
    from VietLawAssist_Cloud_V2.deploy.modal_web import CampusLLM, model_wait
    from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
    async def exercise():
        client = CampusLLM(None, budget=.04)
        for _ in range(4):
            await client.capacity.acquire()
        token = model_wait.set([0.0])
        try:
            with pytest.raises(CloudLLMError) as fail:
                async for _ in client.stream_chat(messages=[], temperature=0):
                    pytest.fail("Full model queue must not produce response chunks")
            assert fail.value.code == "LLM_TIMEOUT"
            assert client.queue_ms() >= 25.0
            assert client.capacity.locked()
        finally:
            model_wait.reset(token)
    asyncio.run(exercise())
