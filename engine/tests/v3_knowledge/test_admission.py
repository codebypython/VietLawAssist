"""Synthetic approvals exist only in these temporary test fixtures."""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import sqlite3

import pytest

from research.v3.knowledge import admission as api
from research.v3.knowledge.evidence_lookup import (
    Citation, Version, Permission, Proof, Request, claim_sha256,
)
from research.v3.knowledge.legal import parse_structure
from research.v3.knowledge.recovery import digest


def h(s):
    return sha256(s.encode()).hexdigest()


def fixture(tmp_path, action="read"):
    db_path = tmp_path/"catalog.sqlite"
    db = sqlite3.connect(db_path)
    db.executescript("""
    create table source(id text primary key, sha256 text);
    create table article_version(id text primary key,source_id text,law_code text,
        article_number text,raw_sha256 text,locator text,codepoints integer);
    create table source_span(article_id text,unit_kind text,clause text,point text,
        start_cp integer,end_cp integer,raw_sha256 text,canonical_sha256 text);
    create table comparison(law_code text,article_number text,scope text);
    insert into comparison values ('SYN','81a','fixture');
    """)
    versions, grants, reviews, trusted, texts = [], [], {}, set(), {}
    for edition, word, start, end in (
            ("FIRST","cam","2020-01-01","2025-05-04"),
            ("SECOND","quýt","2025-05-04",None)):
        body="1. Chỉ dẫn.\n   d) Nhánh riêng.\n   đ) Màu "+word+".\n2. Nội dung ngoài đích."
        texts[edition]=body
        db.execute("insert into source values (?,?)",(edition,h(edition)))
        db.execute("insert into article_version values(?,?,?,?,?,?,?)",
                   (edition,edition,"SYN","81a",h(body),"/articles/0",len(body)))
        for s in parse_structure(body):
            db.execute("insert into source_span values (?,?,?,?,?,?,?,?)",
                       (edition,s.kind,s.clause,s.point,s.start,s.end,s.raw_sha256,s.canonical_sha256))
            if s.point=="đ":
                point=s
        c=Citation("legal","SYN","fixture",edition,("article","81a","clause","1","point","đ"),
                   h(edition),point.raw_sha256)
        v=Version(c,start,end,False,"WRITER")
        versions.append(v)
        reviews[c]=tuple(Proof(w,h(edition+w)) for w in ("TEST_A","TEST_B"))
        trusted.update(("review",i,claim_sha256("review",v)) for i in reviews[c])
        for use in ("read","store","distribute","train"):
            grant=Permission(c,use,"demo","offline","2025-01-01","2027-01-01","ALLOWED")
            proof=Proof("TEST_RIGHTS",h(edition+use))
            trusted.add(("rights",proof,claim_sha256("rights",grant)))
            grants.append((grant,proof))
    db.commit()
    db.close()
    catalogue=Proof("TEST_CATALOGUE",h("list"))
    trusted.add(("catalogue",catalogue,claim_sha256("catalogue",versions)))
    evidence=api.Evidence(tuple(versions),tuple(grants),reviews,catalogue,
                          lambda k,p,d: (k,p,d) in trusted)
    req=Request(versions[1].citation,"2025-05-04","2026-12-14",action,"demo","offline")
    return db_path, texts, req, evidence


@pytest.mark.parametrize("day,idx,word",[
    ("2025-05-03",0,"cam"),("2025-05-04",1,"quýt"),("2025-05-05",1,"quýt")
])
def test_signed_point_and_boundaries(tmp_path,day,idx,word):
    db, texts, req, evidence=fixture(tmp_path)
    out=tmp_path/"test.sqlite"
    q=replace(req,citation=evidence.versions[idx].citation,as_of=day)
    pin=api.compile_slice(out,db,digest(db),(q,),evidence,texts.__getitem__)
    assert pin==digest(out)
    rows=api.search(out,pin,word,(q,),evidence)
    assert len(rows)==1 and rows[0]["text"].strip()=="đ) Màu "+word+"."
    assert rows[0]["edition"]==q.citation.edition_id
    assert not api.search(out,pin,"riêng",(q,),evidence)
    assert not api.search(out,pin,"ngoài",(q,),evidence)
    with pytest.raises(FileExistsError):
        api.compile_slice(out,db,digest(db),(q,),evidence,texts.__getitem__)
    for altered in [replace(q,as_of="2025-05-02"),replace(q,use_on="2027-01-01"),
                    replace(q,purpose="other"),replace(q,action="distribute")]:
        with pytest.raises(ValueError):
            api.search(out,pin,word,(altered,),evidence)
    for missing in [replace(evidence,authenticate=None),replace(evidence,reviews={}),
                    replace(evidence,grants=()),replace(evidence,catalogue=None)]:
        with pytest.raises(ValueError):
            api.search(out,pin,word,(q,),missing)
    with pytest.raises((ValueError,RuntimeError)):
        api.search(out,h("wrong"),word,(q,),evidence)


@pytest.mark.parametrize("problem",[
    "no_review","one_reviewer","no_auth","changed_signature","no_read","no_store",
    "no_distribution","no_train","wrong_day","expired","dirty_catalogue","wrong_scope",
    "wrong_point","wrong_edition","wrong_file","wrong_purpose","wrong_destination",
    "shifted_span","wrong_path","incomplete","duplicate","unknown_transition","different_author"
])
def test_deny_before_materializing(tmp_path, problem):
    db, texts, q, ev=fixture(tmp_path,"train" if problem=="no_train" else "distribute")
    pin=digest(db)
    calls=[]
    if problem in ("no_read","no_store","no_distribution","no_train"):
        attr="distribute" if problem=="no_distribution" else problem[3:]
        ev=replace(ev,grants=tuple(pair for pair in ev.grants if pair[0].action!=attr))
    if problem=="no_review":
        ev=replace(ev,reviews={})
    if problem=="one_reviewer":
        ev=replace(ev,reviews={q.citation:ev.reviews[q.citation][:1]})
    if problem=="no_auth":
        ev=replace(ev,authenticate=None)
    if problem=="changed_signature":
        ev=replace(ev,catalogue=Proof("TEST_CATALOGUE",h("replayed")))
    if problem=="wrong_day":
        q=replace(q,as_of="2025-05-03")
    if problem=="expired":
        q=replace(q,use_on="2027-01-01")
    if problem=="dirty_catalogue":
        pin=h("different")
    if problem=="wrong_scope":
        q=replace(q,citation=replace(q.citation,scope="wrong"))
    if problem=="wrong_point":
        q=replace(q,citation=replace(q.citation,path=q.citation.path[:-1]+("d",)))
    if problem=="wrong_edition":
        q=replace(q,citation=replace(q.citation,edition_id="FIRST"))
    if problem=="wrong_file":
        q=replace(q,citation=replace(q.citation,file_sha256=h("other")))
    if problem=="wrong_purpose":
        q=replace(q,purpose="public")
    if problem=="wrong_destination":
        q=replace(q,destination="other")
    if problem=="incomplete":
        ev=replace(ev,versions=ev.versions[1:])
    if problem=="unknown_transition":
        ev=replace(ev,versions=(ev.versions[0],replace(ev.versions[1],transition_required=True)))
    if problem=="different_author":
        ev=replace(ev,versions=(ev.versions[0],replace(ev.versions[1],author_id="TEST_A")))
    if problem in ("shifted_span","wrong_path"):
        with sqlite3.connect(db) as conn:
            if problem=="shifted_span":
                conn.execute("update source_span set end_cp=999 where point='đ'")
            else:
                conn.execute("update article_version set locator=''")
        conn.close()
        pin=digest(db)
    out=tmp_path/"test.sqlite"
    with pytest.raises((ValueError,RuntimeError)):
        api.compile_slice(out,db,pin,(q,q) if problem=="duplicate" else (q,),ev,
                          lambda k: calls.append(k) or texts[k])
    assert calls==[] and not out.exists()


def test_mismatched_body_is_never_published(tmp_path):
    db,texts,q,ev=fixture(tmp_path)
    out=tmp_path/"test.sqlite"
    with pytest.raises(ValueError):
        api.compile_slice(out,db,digest(db),(q,),ev,lambda k:texts[k].replace("riêng","đổi"))
    assert not out.exists()


def test_recheck_while_materializing(tmp_path):
    db,texts,q,ev=fixture(tmp_path)
    out=tmp_path/"test.sqlite"
    def revoke(key):
        ev.reviews.clear()
        return texts[key]
    with pytest.raises(ValueError):
        api.compile_slice(out,db,digest(db),(q,),ev,revoke)
    assert not out.exists()


def test_live_metadata_only():
    home=Path(os.environ["VLA_K05_HOME"])
    report=api.inspect(home)
    assert report["counts"]["academic_pointers"]==85
    assert report["counts"]["draft_pointers"]==11
    assert report["counts"]["legal_versions"]==1596
    assert report["counts"]["academic_nodes"]==346
    assert report["counts"]["admitted"]==0
    assert not report["release_eligible"]
    assert report["ocr_metadata"]["spans"]==1534
    assert report["ocr_metadata"]["pages"]==298
    assert not any(report["ocr_metadata"]["errors"].values())
    assert len(report["links"])==96
    assert report["verified_extents"]=={"article":1596,"clause":3410,"point":1420}
    assert report["ambiguous_structure"]==["F-STATUTES:BLLD2019:112"]
    assert len(report["review_order"])==16
    assert report["counts"]["direct_or_indirect_notes"]==2
    assert all(x["target"] in report["reverse"] for x in report["links"])
    assert report["counts"]["denied_without_evidence"]==6426
    assert all(not item["eligible"] for item in report["links"])
    assert not any("text" in r for r in report["links"])


def test_previous():
    from research.v3.knowledge.checkpoint_audit import previous_014
    assert previous_014(Path(os.environ["VLA_K05_HOME"]).parent)==99
