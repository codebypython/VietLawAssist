"""Cutoff crossed during credential checks and remote snapshot acknowledgement."""
import time
from types import SimpleNamespace
import pytest
from engine.tests.test_cloud_v2_pilot_dashboard import make, H, CREDS, Backing
from VietLawAssist_Cloud_V2.deploy import dashboard as gw, pilot_accounts as accounts
NOON = 1797138000

@pytest.fixture
def boundary(monkeypatch):
    clock = SimpleNamespace(now=NOON-30)
    fake = SimpleNamespace(time=lambda:clock.now,monotonic=time.monotonic)
    for mod in (gw,accounts):
        monkeypatch.setattr(mod, "time",fake)
    return clock

@pytest.mark.parametrize("op", ["register","login"])
def test_finishing_password_hash_at_cutoff(tmp_path,monkeypatch,boundary,op):
    store=Backing()
    reg={**CREDS,"confirm":CREDS["password"]}
    client=make(tmp_path,store)
    client.app.expires=NOON
    with client as c:
        if op=="login":
            assert c.post("/auth/register",data=reg,headers=H,follow_redirects=False).status_code==303
            assert c.post("/auth/logout",headers=H,follow_redirects=False).status_code==303
            c.cookies.clear()
        before=store.data.copy()
        count=c.app.store.count()
        method = "authenticate" if op=="login" else "register"
        real=getattr(accounts.AccountStore,method)
        def slow(*args,**kw):
            rv=real(*args,**kw)
            boundary.now=NOON
            return rv
        monkeypatch.setattr(accounts.AccountStore,method,slow)
        reply=c.post("/auth/"+op,data=reg,headers=H,follow_redirects=False)
        assert reply.status_code==410 and "no-store" in reply.headers["cache-control"]
        assert "set-cookie" not in reply.headers and "location" not in reply.headers
        assert store.data==before and c.app.store.count()==count

def test_snapshot_completes_after_deadline(tmp_path,boundary):
    class Delay(Backing):
        async def put(self,key,value):
            await super().put(key,value)
            if key=="accounts":
                boundary.now=NOON+1
    store=Delay()
    client=make(tmp_path,store)
    client.app.expires=NOON
    with client as c:
        reply=c.post("/auth/register",data={**CREDS,"confirm":CREDS["password"]},headers=H,follow_redirects=False)
        assert reply.status_code==410
        assert "set-cookie" not in reply.headers and "location" not in reply.headers
        assert "no-store" in reply.headers["cache-control"]

def test_cookie_limit_when_less_than_one_second(tmp_path,boundary):
    client=make(tmp_path,Backing())
    client.app.expires=NOON
    with client as c:
        boundary.now=NOON-.4
        reply=c.post("/auth/register",data={**CREDS,"confirm":CREDS["password"]},headers=H,follow_redirects=False)
        assert reply.status_code==410
        assert "set-cookie" not in reply.headers and "location" not in reply.headers
        assert c.app.store.count()==0


def test_clock_changes_inside_new_session(tmp_path,boundary,monkeypatch):
    original=accounts.AccountStore.new_session
    def crossing(self,*args,**kwargs):
        boundary.now=NOON
        return original(self,*args,**kwargs)
    monkeypatch.setattr(accounts.AccountStore,"new_session",crossing)
    client=make(tmp_path,Backing())
    client.app.expires=NOON
    with client as c:
        r=c.post("/auth/register",data={**CREDS,"confirm":CREDS["password"]},headers=H,follow_redirects=False)
        assert r.status_code==410 and "set-cookie" not in r.headers
        assert not c.app.store.count()


def test_slow_upload_ends_after_cutoff(tmp_path,boundary,monkeypatch):
    client=make(tmp_path,Backing())
    client.app.expires=NOON
    calls=[]
    orig=accounts.AccountStore.register
    def tracked(*args,**kwargs):
        calls.append(1)
        return orig(*args,**kwargs)
    monkeypatch.setattr(accounts.AccountStore,"register",tracked)
    with client as c:
        def chunks():
            from urllib.parse import urlencode
            yield urlencode({**CREDS,"confirm":CREDS["password"]}).encode()
            boundary.now=NOON
        response=c.post("/auth/register",headers={**H,"content-type":"application/x-www-form-urlencoded"},
                        content=chunks(),follow_redirects=False)
        assert response.status_code==410
        assert "set-cookie" not in response.headers and not calls


def test_normal_slow_registration_uses_time_left_after_ack(tmp_path,boundary):
    class Delay(Backing):
        async def put(self,key,value):
            await super().put(key,value)
            if key=="accounts":
                boundary.now=NOON-3.25
    client=make(tmp_path,Delay())
    client.app.expires=NOON
    with client as c:
        r=c.post("/auth/register",data={**CREDS,"confirm":CREDS["password"]},headers=H,follow_redirects=False)
        assert r.status_code==303
        assert any("Max-Age=3;" in text for text in r.headers.get_list("set-cookie"))
        assert c.get("/dashboard").status_code==200


@pytest.mark.parametrize("phase", ["reconcile", "register", "login"])
def test_expiry_takes_priority_over_stale_form_errors(tmp_path, boundary, monkeypatch, phase):
    client = make(tmp_path, Backing())
    client.app.expires = NOON
    with client as c:
        if phase == "reconcile":
            async def reconcile():
                boundary.now = NOON
                return False
            monkeypatch.setattr(c.app, "reconcile_accounts", reconcile)
        elif phase == "register":
            def taken(*args):
                boundary.now = NOON
                raise accounts.AccountError("taken")
            monkeypatch.setattr(accounts.AccountStore, "register", taken)
        else:
            def invalid(*args):
                boundary.now = NOON
                return None
            monkeypatch.setattr(accounts.AccountStore, "authenticate", invalid)
        form = {**CREDS, "confirm":CREDS["password"]}
        path = "/auth/register" if phase == "register" else "/auth/login"
        r = c.post(path, headers=H, data=form, follow_redirects=False)
        assert r.status_code == 410 and "set-cookie" not in r.headers
        assert c.app.store.count() == 0
