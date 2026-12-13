"""Exercises the V2.1 release path with real isolated SQLite and loopback ASGI."""
from contextlib import closing
import json
import sqlite3
import zlib

import pytest
from starlette.testclient import TestClient

from engine.tests.test_cloud_v2_pilot_dashboard import Backing, H, ORIGIN, CREDS, QUESTION, make
from VietLawAssist_Cloud_V2.deploy.dashboard import Portal

ADMIN = {"username": "AdminExample", "password": "example-private-login"}
SECOND = {**CREDS, "username": "BanHai"}
API = "/api/v1"
LIST = API + "/conversations"
CONTROL = API + "/admin/overview"
MANAGE = API + "/admin/accounts/pilot1/"
SID = "sess_" + "a" * 64


def student(c, cred=CREDS):
    c.cookies.clear()
    return c.post("/auth/register", data={**cred, "confirm": cred["password"]}, headers=H)


def login(c, cred):
    c.cookies.clear()
    return c.post("/auth/login", data=cred, headers=H)


def portal(tmp_path, backing):
    make(tmp_path, backing)
    app = Portal(tmp_path, ORIGIN, None, None, backing, campus=True,
                 admin=(ADMIN["username"], ADMIN["password"]))
    return TestClient(app, base_url=ORIGIN)


def post(c, payload):
    return c.post(API + "/chat", headers=H, json={"session_id": SID, "query": QUESTION, **payload})


def test_legacy_behavior_to_preserve(tmp_path):
    with make(tmp_path, Backing()) as c:
        assert c.get("/").url.path == "/login"
        student(c)
        assert c.get(API + "/me").status_code == 404
        assert c.post(API + "/feedback", headers=H, json={}).status_code == 403


def test_public_and_roles(tmp_path):
    with portal(tmp_path, Backing()) as c:
        page = c.get("/")
        assert page.status_code == 200 and page.url.path == "/" and 'href="/register"' in page.text
        assert "prefers-color-scheme" in c.get("/login").text
        for path in (CONTROL, LIST, API + "/me"):
            assert c.get(path).status_code == 401
        assert c.post("/auth/register", headers=H, data={**CREDS, "role":"admin"}).status_code == 422
        page = student(c)
        assert page.url.query == b"overview=1" and 'id="account-strip"' in page.text
        assert c.get(API + "/me").json() == dict(username=CREDS["username"], role="student", retention_days=30)
        assert c.get("/solve?admin=1").status_code == 403
        assert c.get("/health").json()["features"]["account_history"]
        assert c.get(CONTROL).status_code == 403
        assert c.post(MANAGE+"lock", headers=H, json={}).status_code == 403
        prior = c.cookies.get("__Host-vietlaw-user")
        assert login(c, ADMIN).url.query == b"admin=1"
        assert c.get(API + "/me").json()["role"] == "admin"
        assert c.get(LIST).status_code == 403
        assert post(c,{}).status_code == 403
        stats = c.get(CONTROL).json()
        assert stats["accounts"] == [dict(id="pilot1", username=CREDS["username"], locked=False)]
        assert c.post(MANAGE+"lock", json={}).status_code == 403
        assert c.post(MANAGE+"lock", headers=H, json={}).json()["ok"]
        assert c.get(API + "/me", headers={"cookie":"__Host-vietlaw-user="+prior}).status_code == 401
        assert login(c, CREDS).status_code == 401
        login(c, ADMIN)
        assert c.post(MANAGE+"unlock", headers=H, json={}).status_code == 200
        assert login(c, CREDS).status_code == 200
        cookie = c.cookies.get("__Host-vietlaw-user")
        login(c, ADMIN)
        assert c.post(MANAGE+"revoke", headers=H, json={}).status_code == 200
        assert c.get(LIST,headers={"cookie":"__Host-vietlaw-user="+cookie}).status_code == 401


def test_history_replay_sharing_deletion(tmp_path):
    backing = Backing()
    with portal(tmp_path, backing) as c:
        student(c)
        response = post(c, {"stream":True})
        assert response.status_code == 200
        events = [json.loads(x[6:]) for x in response.text.splitlines() if x.startswith("data: {")]
        assert [e["type"] for e in events][-2:] == ["answer","telemetry"]
        item = c.get(LIST).json()["items"][0]
        assert item["expires_at"] > item["updated_at"]
        url = LIST + "/" + str(item["id"])
        assert c.get("/review/1").url.query == b"review=1"
        detail = c.get(url).json()
        turn = detail["turns"][0]
        assert turn["query"] == QUESTION and turn["answer"] == events[-2]["content"]
        assert turn["telemetry"] == events[-1]["data"]
        assert detail["session_id"] == SID
        assert c.delete(url).status_code == 403
        assert c.delete(url,headers={"origin":"https://example.org"}).status_code == 403
        student(c, SECOND)
        assert not c.get(LIST).json()["items"]
        assert c.get(url).status_code == 404
        assert c.delete(url,headers=H).status_code == 404
        login(c, ADMIN)
        overview = c.get(CONTROL)
        assert QUESTION not in overview.text and overview.json()["reports"] == []
        assert overview.json()["stats"]["requests"] == 1
        assert overview.json()["research"] and overview.json()["experiments"]
    with portal(tmp_path, backing) as c:
        login(c, CREDS)
        assert c.get(url).json() == detail
        args = {"conversation_id":item["id"], "turn_index":0, "message":"Sai ký hiệu", "share_content":False}
        feedback = API + "/feedback"
        assert c.post(feedback, headers=H,json={**args,"share_content":"false"}).status_code == 422
        assert c.post(feedback, headers=H,json=args).json()["ok"]
        login(c, ADMIN)
        assert not c.get(CONTROL).json()["reports"]
        login(c, CREDS)
        args.update(turn_id=turn["telemetry"]["turn_id"], last_turn_id=detail["last_turn_id"])
        assert c.post(feedback, headers=H,json={**args,"share_content":True,"last_turn_id":0}).status_code == 409
        assert c.post(feedback, headers=H,json={**args,"share_content":True}).json()["ok"]
        login(c, ADMIN)
        assert c.get(CONTROL).json()["reports"][0]["answer"] == turn["answer"]
        login(c, CREDS)
        assert c.delete(url,headers=H).json()["ok"]
        assert c.get(url).status_code == 404
        login(c, ADMIN)
        assert c.get(CONTROL).json()["reports"] == []
    with portal(tmp_path,backing) as c:
        login(c,CREDS)
        assert not c.get(LIST).json()["items"]


def test_admin_counts_only_saved_evidence_only_finals(tmp_path):
    from VietLawAssist_Cloud_V2.backend.session_store import SessionStore

    with portal(tmp_path, Backing()) as c:
        login(c, ADMIN)
        assert c.get(CONTROL).json()["stats"]["evidence_only"] == 0
        student(c)
        private = "private-example-never-shared"
        with closing(SessionStore(c.app.path("pilot1"))) as store:
            for source, outcome in (("evidence_only", "fallback"), ("evidence_rule", "answer")):
                store.append_turn(SID, "user", private, mode="AUTO")
                store.append_turn(SID, "assistant", private, mode="AUTO",
                                  telemetry=dict(answer_source=source, outcome=outcome,
                                                 self_repair_attempted=True, total_ms=12))
        detail = LIST + "/" + str(c.get(LIST).json()["items"][0]["id"])
        for _ in range(2):
            assert len(c.get(detail).json()["turns"]) == 2
        assert c.get(CONTROL).status_code == 403
        student(c, SECOND)
        with closing(SessionStore(c.app.path("pilot2"))) as other:
            other.append_turn(SID, "user", private, mode="AUTO")
            other.append_turn(SID, "assistant", private, mode="AUTO",
                              telemetry=dict(answer_source="llm", outcome="answer", total_ms=22))
        login(c, ADMIN)
        response = c.get(CONTROL)
        assert private not in response.text and SID not in response.text
        stats = response.json()["stats"]
        assert (stats["requests"], stats["evidence_only"], stats["errors"], stats["p95_ms"]) == (3, 1, 0, 22)
        login(c, CREDS)
        assert c.delete(detail, headers=H).status_code == 200
        login(c, ADMIN)
        stats = c.get(CONTROL).json()["stats"]
        assert (stats["requests"], stats["evidence_only"]) == (1, 0)


def test_legacy_restore_and_expiry(tmp_path):
    backing = Backing()
    with make(tmp_path,backing) as c:
        student(c)
        assert post(c,{"stream":False}).status_code == 200
    with portal(tmp_path,backing) as c:
        login(c,CREDS)
        assert c.get(LIST+"/1").json()["turns"][0]["query"] == QUESTION
        with closing(sqlite3.connect(c.app.path("pilot1"))) as db, db:
            db.execute("UPDATE sessions SET updated_at='2001-01-01T00:00:00+00:00'")
        assert c.get(LIST+"/1").status_code == 404
        assert c.get(LIST).json()["items"] == []
    path = tmp_path/"review.db"
    path.write_bytes(zlib.decompress(backing.data["pilot1"]))
    with closing(sqlite3.connect(path)) as db:
        for table in ("turns","sessions","feedback_flywheel","reports"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
