import asyncio
import time
from pathlib import Path

from starlette.testclient import TestClient

from VietLawAssist_Cloud_V2.deploy.dashboard import Portal

ORIGIN = "https://vietlaw.test"
H = {"origin": ORIGIN}
CREDS={"username":"TuanA","password":"not-a-real-password"}


class Backing:
    def __init__(self):
        self.data={}
    async def get(self,k):
        return self.data.get(k)
    async def put(self,k,v):
        self.data[k]=v


def make(tmp_path, persistence):
    import sqlite3
    from contextlib import closing
    frontend=tmp_path/"VietLawAssist_Cloud_V2/frontend/dist"
    frontend.mkdir(parents=True,exist_ok=True)
    (frontend/"index.html").write_text('<div id="root"></div>')
    db=tmp_path/"civil.db"
    if not db.exists():
        from VietLawAssist_Cloud_V2.data.build_databases import load_schema_sections
        with closing(sqlite3.connect(db)) as c, c:
            c.executescript(load_schema_sections()[0])
            c.execute("INSERT INTO corpus_metadata(key,value) VALUES('corpus_sha256','synthetic')")
    app=Portal(tmp_path,ORIGIN,None,int(time.time())+350,persistence)
    return TestClient(app,base_url=ORIGIN)


def test_registration_session_and_legacy_invites(tmp_path):
    db=Backing()
    with make(tmp_path,db) as c:
        assert c.get("/").url.path=="/login"
        assert c.get("/pilot").url.path=="/login"
        assert c.get("/auth/logout").status_code in (404,405)
        assert c.get("/api/v1/search").status_code==401
        assert c.post("/pilot/login",headers=H,data={"code":"invalid"}).status_code in (401,404,410)
        assert c.post("/auth/register",data=CREDS).status_code==403
        assert c.post("/auth/register",headers=H,data=CREDS).status_code==422
        result=c.post("/auth/register",headers=H,data={**CREDS,"confirm":CREDS["password"]})
        assert result.url.path=="/dashboard" and "TuanA" in result.text
        assert "Đăng xuất" in result.text and "Mã truy cập" not in result.text
        assert all(CREDS["password"].encode() not in v for v in db.data.values())
        cookie=c.cookies.get("__Host-vietlaw-user")
        assert cookie
        assert c.get("/pilot").url.path=="/dashboard"
        assert c.post("/auth/logout",headers=H).url.path=="/login"
        assert c.get("/dashboard",headers={"cookie":"__Host-vietlaw-user="+cookie}).url.path=="/login"
    with make(tmp_path,db) as c:
        assert c.post("/auth/login",headers=H,data={**CREDS,"password":"wrongpass"}).status_code==401
        assert c.post("/auth/login",headers=H,data=CREDS).url.path=="/dashboard"
        assert c.get("/health").status_code==200
        assert c.get("/v1/models").status_code==404
        assert c.get("/api/v1/corpus/articles").json()["total"]==0
        assert c.post("/auth/logout",headers=H).url.path=="/login"


def test_form_errors(tmp_path):
    with make(tmp_path,Backing()) as c:
        assert c.post("/auth/login",headers=H,content="x"*6000).status_code==413
        assert c.post("/auth/login",headers=H,data={"username":"<script>alert(0)</script>","password":"something"}).status_code==401
        assert '<script>alert(0)</script>' not in c.get("/login").text
        assert "no-store" in c.get("/login").headers["cache-control"]


def test_history_is_private_and_durable_for_first_and_tenth_accounts(tmp_path):
    db = Backing()
    tenth_creds = {**CREDS, "username": "Guest10"}
    tenth_question = QUESTION.replace("Ông Mã", "Ông Phúc").replace("ông Mã", "ông Phúc")
    with make(tmp_path, db) as c:
        first_token = sign_up(c)
        reply = c.post("/api/v1/chat", headers=H, json={"query": QUESTION, "stream": True})
        assert reply.status_code == 200 and reply.text.count("data: [DONE]") == 1
        assert QUESTION in c.get("/review/1").text

        for slot in range(2, 10):
            c.cookies.clear()
            creds = {**CREDS, "username": f"Guest{slot}", "confirm": CREDS["password"]}
            response = c.post("/auth/register", headers=H, data=creds)
            assert response.url.path == "/dashboard" and creds["username"] in response.text

        c.cookies.clear()
        response = c.post(
            "/auth/register", headers=H, data={**tenth_creds, "confirm": CREDS["password"]}
        )
        assert response.url.path == "/dashboard" and "Guest10" in response.text
        tenth_token = c.cookies.get("__Host-vietlaw-user")
        assert tenth_token and tenth_token != first_token
        assert c.get("/review/1").status_code == 404
        assert QUESTION not in c.get("/dashboard", headers={"x-vietlaw-pilot-login": "pilot1"}).text

        reply = c.post("/api/v1/chat", headers=H, json={"query": tenth_question, "stream": True})
        assert reply.status_code == 200 and reply.text.count("data: [DONE]") == 1
        assert tenth_question in c.get("/review/1").text

    with make(tmp_path, db) as c:
        c.cookies.set("__Host-vietlaw-user", tenth_token)
        review = c.get("/review/1")
        assert review.status_code == 200
        assert tenth_question in review.text and QUESTION not in review.text
        assert "Guest10" in c.get("/dashboard").text

        c.cookies.clear()
        c.cookies.set("__Host-vietlaw-user", first_token)
        review = c.get("/review/1")
        assert review.status_code == 200
        assert QUESTION in review.text and tenth_question not in review.text
        assert "TuanA" in c.get("/dashboard").text


def test_deployment_registers_only_password_flows():
    import inspect
    from VietLawAssist_Cloud_V2.deploy.modal_pilot import build_modal
    definition=inspect.getsource(build_modal)
    assert "VIETLAW_GUEST_HASHES" not in definition
    assert "Portal(" in definition
    assert "account_pages.py" in definition


class UnstableBacking(Backing):
    def __init__(self):
        super().__init__()
        self.outage = False
        self.writes = 0
        self.lost_ack = False

    async def put(self, key, value):
        if key != "accounts":
            self.writes += 1
            if self.outage:
                raise OSError("unpublished internal storage detail")
        await super().put(key, value)
        if self.lost_ack:
            raise TimeoutError("storage accepted data before timeout")


QUESTION = "Ông Mã mất, không để lại di chúc. Di sản ròng 840 triệu. Vợ là Gấm. Oanh và Quyên đều là con gái còn sống của ông Mã. Chia di sản của ông Mã."


def sign_up(c):
    result = c.post("/auth/register", headers=H, data={**CREDS, "confirm": CREDS["password"]})
    assert result.url.path == "/dashboard"
    return c.cookies.get("__Host-vietlaw-user")


def test_commit_before_delivery_and_recovery_after_missing_ack(tmp_path):
    db = UnstableBacking()
    with make(tmp_path, db) as c:
        db.lost_ack = True
        token = sign_up(c)
        seen = []
        original = c.app.inner

        async def observe(scope, receive, send):
            async def observe_send(event):
                await send(event)
                if b'"type": "answer"' in event.get("body", b""):
                    seen.append("pilot1" in db.data)
            await original(scope, receive, observe_send)

        c.app.inner = observe
        result = c.post("/api/v1/chat", headers=H, json={"query": QUESTION, "stream": True})
        assert result.status_code == 200 and result.text.count("data: [DONE]") == 1
        assert seen == [True] and db.writes <= 2
        assert "HISTORY_UNCONFIRMED" not in result.text
    with make(tmp_path, db) as c:
        c.cookies.set("__Host-vietlaw-user", token)
        assert QUESTION in c.get("/review/1").text


def test_failed_sse_snapshot_warns_without_replaying_chat(tmp_path):
    import json
    import hashlib
    db = UnstableBacking()
    key = "c"*64
    sid = "sess_" + hashlib.sha256(key.encode()).hexdigest()
    state = f"/api/v1/chat/session/{sid}/status"
    proof = {"X-VietLaw-Session-Key":key}
    with make(tmp_path, db) as c:
        token = sign_up(c)
        db.outage = True
        reply = c.post("/api/v1/chat", headers=H, json={"session_id":sid,"query":QUESTION,"stream":True})
        assert reply.status_code == 200
        assert "internal storage detail" not in reply.text
        frames = [ln[6:] for ln in reply.text.splitlines() if ln.startswith("data: ")]
        assert frames[-1] == "[DONE]" and frames.count("[DONE]") == 1
        events = [json.loads(s) for s in frames[:-1]]
        assert [e["type"] for e in events][-3:] == ["error","answer","telemetry"]
        assert events[-3]["code"] == "HISTORY_UNCONFIRMED" and events[-3]["retryable"] is False
        assert events[-2]["content"].strip()
        assert db.writes <= 3
        assert c.get(state,headers=proof).status_code == 503
        assert c.get("/review/1").status_code == 503
        db.outage = False
        assert c.get(state,headers=proof).json()["state"] == "complete"
    with make(tmp_path, db) as c:
        c.cookies.set("__Host-vietlaw-user", token)
        assert c.get("/review/1").text.count(QUESTION) == 1


def test_json_and_delete_require_durable_ack(tmp_path):
    db = UnstableBacking()
    sid = "sess_" + "d"*64
    with make(tmp_path, db) as c:
        token = sign_up(c)
        db.outage = True
        reply = c.post("/api/v1/chat",headers=H,json={"session_id":sid,"query":QUESTION,"stream":False})
        assert reply.status_code == 503
        assert "internal storage detail" not in reply.text
        db.outage = False
        assert QUESTION in c.get("/review/1").text
        db.outage = True
        res = c.delete("/api/v1/chat/session/"+sid,headers=H)
        assert res.status_code == 503 and "internal storage detail" not in res.text
        db.outage = False
        assert c.get("/review/1").status_code == 404
    with make(tmp_path, db) as c:
        c.cookies.set("__Host-vietlaw-user", token)
        assert c.get("/review/1").status_code == 404


def test_pending_during_slow_put_other_accounts_are_independent(tmp_path):
    import hashlib
    import httpx

    class Delayed(Backing):
        async def put(self, key, blob):
            if key == "pilot1":
                self.entered.set()
                await self.release.wait()
            await super().put(key, blob)

    db = Delayed()
    with make(tmp_path, db) as c:
        first = sign_up(c)
        c.cookies.clear()
        second_creds = {**CREDS, "username": "Independent", "confirm": CREDS["password"]}
        assert c.post("/auth/register", headers=H, data=second_creds).status_code == 200
        second = c.cookies.get("__Host-vietlaw-user")

        async def exercise():
            db.entered = asyncio.Event()
            db.release = asyncio.Event()
            proof = "e" * 64
            sid = "sess_" + hashlib.sha256(proof.encode()).hexdigest()
            route = "/api/v1/chat/session/" + sid
            headers = {**H, "X-VietLaw-Session-Key":proof}
            def client(cookie):
                return httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url=ORIGIN,
                                         cookies={"__Host-vietlaw-user": cookie}, headers=headers)
            async with client(first) as owner, client(second) as other:
                post = asyncio.create_task(owner.post("/api/v1/chat", json={
                    "session_id":sid, "stream":True, "query":QUESTION,
                }))
                try:
                    await asyncio.wait_for(db.entered.wait(), 3)
                    assert not post.done()
                    assert (await other.get("/dashboard")).status_code == 200
                    assert (await other.get("/review/1")).status_code == 404
                    assert (await owner.get("/health")).status_code == 200
                    status = await asyncio.wait_for(owner.get(route + "/status"), 1)
                    assert status.status_code == 200 and status.json()["state"] == "pending"
                    assert (await owner.delete(route)).status_code == 409
                finally:
                    db.release.set()
                    result = await post
                assert result.status_code == 200
                assert (await owner.get(route + "/status")).json()["state"] == "complete"
        c.portal.call(exercise)


def test_session_storage_timeout_is_bounded_and_no_repeated_user_turn(tmp_path, monkeypatch):
    from VietLawAssist_Cloud_V2.deploy import dashboard

    class Hang(Backing):
        offline = True
        async def put(self, key, blob):
            if key == "pilot1" and self.offline:
                await asyncio.sleep(30)
            await super().put(key, blob)

    db = Hang()
    with make(tmp_path, db) as c:
        sign_up(c)
        monkeypatch.setattr(dashboard, "SNAPSHOT_TIMEOUT", 0.03)
        start = time.monotonic()
        result = c.post("/api/v1/chat",headers=H,json={"stream":True,"query":QUESTION})
        assert time.monotonic() - start < 3
        assert result.text.count("HISTORY_UNCONFIRMED") == 1
        assert result.text.count("data: [DONE]") == 1
        db.offline = False
        assert c.get("/review/1").text.count(QUESTION) == 1
