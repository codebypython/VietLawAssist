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


def test_history_is_private_and_durable(tmp_path):
    db=Backing()
    sid="sess_"+"c"*64
    with make(tmp_path,db) as c:
        c.post("/auth/register",headers=H,data={**CREDS,"confirm":CREDS["password"]})
        token=c.cookies.get("__Host-vietlaw-user")
        got=c.post("/api/v1/chat",headers=H,json={
            "session_id":sid,"query":"Ông Mã mất, không để lại di chúc. Di sản ròng 840 triệu. Vợ là Gấm. Oanh và Quyên đều là con gái còn sống của ông Mã. Chia di sản của ông Mã.",
            "stream":True})
        assert got.status_code==200
        assert "Ông Mã" in c.get("/dashboard").text
        assert "Ông Mã" in c.get("/review/1").text
    with make(tmp_path,db) as c:
        c.cookies.set("__Host-vietlaw-user",token)
        assert "Ông Mã" in c.get("/review/1").text
        c.cookies.clear()
        second={**CREDS,"username":"MinhB","confirm":CREDS["password"]}
        assert "MinhB" in c.post("/auth/register",headers=H,data=second).text
        assert "Ông Mã" not in c.get("/dashboard").text
        assert c.get("/review/1").status_code==404
        assert c.get("/dashboard",headers={"x-vietlaw-pilot-login":"pilot1"}).text.find("Ông Mã")==-1


def test_deployment_registers_only_password_flows():
    import inspect
    from VietLawAssist_Cloud_V2.deploy.modal_pilot import build_modal
    definition=inspect.getsource(build_modal)
    assert "VIETLAW_GUEST_HASHES" not in definition
    assert "Portal(" in definition
    assert "account_pages.py" in definition
