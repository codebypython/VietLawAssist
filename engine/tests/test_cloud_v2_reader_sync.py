"""Reader transport, account isolation and recovery with disposable Portal snapshots."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re

import pytest
from starlette.testclient import TestClient

from engine.tests.test_cloud_v2_v21_portal import (
    ADMIN, Backing, CONTROL, CREDS, H, LIST, ORIGIN, Portal, SECOND, login, make, student,
)
from VietLawAssist_Cloud_V2.deploy.public_guide import PDF_SHA


URL = "/api/v1/reader"
HEADER = "X-Reader-Session"
EDITION = PDF_SHA
STATE = {"id":"preface","pdf":6,"marks":["1.1","3.2"],"notes":{"1.1":"ghi chú độc lập"}}
EMPTY = dict(edition=EDITION,revision=0,progress=None)


def candidate(root, backing, *, enabled=True, admin=False):
    make(root,backing)
    app = Portal(root, ORIGIN, None, None, backing, campus=True, public_guide=True,
                 reader_sync=enabled, admin=tuple(ADMIN.values()) if admin else None)
    return TestClient(app,base_url=ORIGIN)


def key(c):
    page = c.get("/solve")
    sid = re.search(r'data-reader-session="([0-9a-f]{24})"',page.text)[1]
    assert c.get(URL).headers[HEADER] == sid
    return sid


def put(c, sid, progress=STATE, rev=0):
    return c.put(URL,json=dict(edition=EDITION,revision=rev,progress=progress),
                 headers={**H,HEADER:sid})


def test_reader_session_switch_logout_restart_and_rollback(tmp_path):
    backing = Backing()
    with candidate(tmp_path,backing,admin=True) as c:
        assert c.get(URL).status_code == 401
        assert put(c,"invalid").status_code == 401
        student(c)
        one = key(c)
        assert one != c.cookies.get("__Host-vietlaw-user")
        assert c.get("/health").json()["features"]["reader_sync"] is True
        assert c.get(URL).json() == EMPTY
        saved = put(c,one)
        assert saved.status_code == 200
        assert saved.headers[HEADER] == one
        assert "no-store" in saved.headers["cache-control"]
        assert saved.json() == dict(edition=EDITION,revision=1,progress=STATE)
        assert c.get(LIST).json() == {"items":[]}
        assert put(c,one,None).status_code == 409
        assert c.get(URL).json() == saved.json()
        assert "storage" in c.post("/auth/logout",headers=H,follow_redirects=False).headers["clear-site-data"]
        assert c.get(URL).status_code == 401
        student(c,SECOND)
        assert c.get(URL).json() == EMPTY
        assert c.get(URL,headers={HEADER:one}).status_code == 403
        assert put(c,one).status_code == 403
        assert put(c,key(c),dict(STATE,pdf=298,notes={})).status_code == 200
        login(c,ADMIN)
        assert c.get(URL).status_code == 403 and put(c,one).status_code == 403
        assert "ghi chú" not in c.get(CONTROL).text
    with candidate(tmp_path,backing,enabled=False,admin=True) as c:
        login(c,CREDS)
        assert c.get(URL).status_code == 404
        assert "data-reader-session" not in c.get("/solve").text
        assert put(c,one).status_code in (404,405)
        assert c.get(LIST).status_code == 200
    with candidate(tmp_path,backing,admin=True) as c:
        login(c,CREDS)
        assert c.get(URL).json() == saved.json()
        assert put(c,one,None,1).status_code == 403
        assert put(c,key(c),None,1).json()==dict(EMPTY,revision=2)
        login(c,SECOND)
        assert c.get(URL).json()["progress"]["pdf"]==298
    with candidate(tmp_path,backing,admin=True) as c:
        login(c,CREDS)
        assert c.get(URL).json()==dict(EMPTY,revision=2)


def test_reader_wire_and_bounds(tmp_path):
    with candidate(tmp_path,Backing()) as c:
        student(c)
        session=key(c)
        h={**H,HEADER:session}
        for extra in ({'id':'9.999'},{'pdf':0},{'pdf':299},{'pdf':True},{'marks':['1','1']},
                      {'marks':['other']},{'marks':['1']*186},{'notes':{'2':'a'*4001}},
                      {'notes':{'33':'x'}},{'notes':{'1':None}},{'notes':[]},{'marks':None},
                      {'extra':'x'},{'id':[]},{'pdf':'1'}):
            assert put(c,session,dict(STATE,**extra)).status_code == 422
        for extra in ({'user':'pilot2'},{'edition':'0'*64},{'revision':True},
                      {'revision':-1},{'revision':1.5},{'progress':[]},{'progress':{}}):
            assert c.put(URL,headers=h,json=dict(EMPTY,**extra)).status_code==422
        assert c.put(URL,headers=H,json=EMPTY).status_code==403
        assert c.put(URL,headers={**h,"X-Reader-Owner":"pilot2"},json=EMPTY).status_code==422
        assert c.put("/api/v1/chat",headers=h,json=EMPTY).status_code==405
        assert c.put(URL,headers={HEADER:session,'origin':'https://else.invalid'},json=EMPTY).status_code==403
        assert c.put(URL,headers=h,content="{}").status_code==415
        assert c.put(URL+"?user=pilot2",headers=h,json=EMPTY).status_code==422
        assert c.put(URL,headers=h,json={'x':'a'*131072}).status_code==413
        assert c.post(URL,headers=h,json=EMPTY).status_code==405
        bad=json.dumps(EMPTY)[:-1]+',"revision":0}'
        assert c.put(URL,headers={**h,'Content-Type':'application/json'},content=bad).status_code==422
        assert c.get(URL).json()==EMPTY
        notes={"1":"đ"*4000}
        assert put(c,session,dict(STATE,pdf=1,notes=notes)).json()['progress']['notes']==notes
        assert put(c,session,None,1).status_code==200


def test_reader_write_conflict_and_failed_ack(tmp_path):
    class Unavailable(Backing):
        fail=False
        async def put(self,k,v):
            if k=="pilot1" and self.fail:
                raise OSError("offline")
            await super().put(k,v)
    backing=Unavailable()
    with candidate(tmp_path,backing) as c:
        student(c)
        sid=key(c)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda n:put(c,sid,dict(STATE,pdf=n)),(5,6)))
        assert sorted(r.status_code for r in results)==[200,409]
        first=next(r.json() for r in results if r.status_code==200)
        assert c.get(URL).json()==first
        backing.fail=True
        assert put(c,sid,dict(STATE,pdf=14),1).status_code==503
        assert c.get(URL).status_code==503
        backing.fail=False
        assert c.get(URL).json()["revision"]==2
        assert put(c,sid,STATE,1).status_code==409
    with candidate(tmp_path,backing) as c:
        login(c,CREDS)
        assert c.get(URL).json()["progress"]["pdf"]==14


def test_reader_ids_match_packaged_edition():
    from VietLawAssist_Cloud_V2.deploy.reader_sync import IDS
    path=Path(__file__).resolve().parents[2]/"VietLawAssist_Cloud_V2/frontend/src/views/learning.json"
    notes=json.loads(path.read_bytes())
    assert IDS=={s['id'] for ch in notes['chapters'] for s in ch['sections']}
    assert len(IDS)==185


def test_reading_progress_is_not_a_chat_or_feedback_record(tmp_path):
    from engine.tests.test_cloud_v2_v21_portal import post

    backing=Backing()
    with candidate(tmp_path,backing) as c:
        student(c)
        sid=key(c)
        first=post(c,{"stream":True})
        assert first.text.count("[DONE]")==1
        detail=LIST+"/"+str(c.get(LIST).json()["items"][0]["id"])
        original=c.get(detail).json()
        assert put(c,sid).status_code==200
        assert c.get(detail).json()==original
        assert c.delete(detail,headers=H).status_code==200
        assert c.get(URL).json()["progress"]==STATE
    with candidate(tmp_path,backing) as c:
        login(c,CREDS)
        assert c.get(URL).json()["progress"]==STATE
        assert not c.get(LIST).json()["items"]
