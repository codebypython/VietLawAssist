"""Open technical tests only. No student, private test, or approval data."""
from dataclasses import replace
from datetime import date
import itertools
import json
import os
from pathlib import Path

import pytest

from research.v3.knowledge import civil_transition as ct

HOME=Path(os.environ["VLA_K05_HOME"])
PRE="2016-12-31"
CUT="2017-01-01"
POST="2017-01-02"
BASE=ct.Facts("transaction",POST,formed_on=PRE,stage="pending",content_fits=False,form_fits=False)


def review(f=BASE,**changes):
    result=ct.triage(replace(f,**changes))
    assert not any(result[k] for k in ("citation_allowed","train","release_eligible","human_verified","applicability_verified"))
    assert result["status"]=="PENDING_REVIEW"
    return result


@pytest.mark.parametrize("formed,expected",[(PRE,"OLD_PENDING"),(CUT,"CHECK_2015"),(POST,"CHECK_2015"),(None,"MISSING")])
def test_midnight_and_lookup_day(formed,expected):
    f=replace(BASE,formed_on=formed)
    if formed==PRE:
        f=replace(f,agreement="none")
    else:
        f=ct.Facts("transaction",POST,formed_on=formed)
    assert review(f)["code"]==expected
    assert review(f,searched_on="2026-12-14")==review(f,searched_on="2024-02-29")
    assert review(f,event_on=None)["missing"]==["event_on"]


@pytest.mark.parametrize("v",["","2017","2017-01","2016-02-30","20170101","2017-01-01T00:00:00",False,1,date.today()])
@pytest.mark.parametrize("field",["formed_on","event_on","searched_on"])
def test_no_date_guess(field,v):
    with pytest.raises(ValueError):
        review(**{field:v})


def test_matrix():
    for stage,content,form,agreement in itertools.product(
        ("pending","ongoing"),(None,False,True),(None,False,True),
        (None,"none","unilateral","amend_and_apply","unclear")):
        row=review(stage=stage,content_fits=content,form_fits=form,agreement=agreement)
        if content is None or form is None:
            expected="MISSING"
        elif content!=form:
            expected="MIXED_REVIEW"
        elif content:
            expected="COMPATIBLE"
        elif stage=="ongoing":
            expected="OLD_ONGOING"
            assert "a2" in row["anchors"] and "a1" not in row["anchors"]
        elif agreement in (None,"unclear"):
            expected="MISSING"
        elif agreement=="amend_and_apply":
            expected="EXCEPTION_REVIEW"
        else:
            expected="OLD_PENDING"
        assert row["code"]==expected
        if expected in ("MISSING","MIXED_REVIEW"):
            assert not row["candidate"]
        if expected in ("OLD_PENDING","EXCEPTION_REVIEW"):
            assert "a1" in row["anchors"] and "a2" not in row["anchors"]


def test_done_and_time_limits_are_different_questions():
    done=ct.Facts("transaction",POST,formed_on="2016-01-01",stage="completed",completed_on=PRE)
    assert review(done)["missing"]==["disputed"]
    assert review(done,disputed=False)["code"]=="OUTSIDE_RULE"
    assert review(done,disputed=True)["code"]=="OLD_DISPUTED"
    assert review(done,disputed=True)["candidate"]=="33/2005/QH11"
    assert review(done,completed_on=None)["missing"]==["completed_on"]
    for change in [dict(completed_on=CUT),dict(completed_on="2015-12-30"),dict(stage="ongoing")]:
        with pytest.raises(ValueError):
            review(done,**change)
    limit=ct.Facts("limitation",POST,formed_on=PRE)
    assert review(limit)["candidate"]=="91/2015/QH13"
    assert review(limit)["code"]=="LIMITATION" and "d" in review(limit)["anchors"]
    assert review(limit,formed_on=CUT)["code"]=="CHECK_2015"
    assert review(limit,event_on=PRE)["code"]=="HISTORICAL"


@pytest.mark.parametrize("issue",["cassation","reopening"])
def test_protest_is_not_general_inadmissibility(issue):
    case=ct.Facts(issue,CUT,decided_on=PRE)
    assert review(case)["missing"]==["civil_basis"]
    assert review(case,civil_basis=False)["code"]=="OUTSIDE_RULE"
    result=review(case,civil_basis=True)
    assert result["code"]=="EXCLUDE_2015_BASIS" and result["candidate"] is None and "p2" in result["anchors"]
    assert review(case,decided_on=CUT,civil_basis=True)["code"]=="OUTSIDE_RULE"
    with pytest.raises(ValueError):
        review(case,decided_on=POST)


@pytest.mark.parametrize("change",[dict(formed_on="2017-01-03"),dict(agreement=True),
    dict(stage="done"),dict(content_fits=1),dict(disputed="false"),dict(issue="inheritance"),
    dict(formed_on=CUT),dict(decided_on=PRE),dict(issue="limitation"),dict(issue="cassation")])
def test_wrong_types_inconsistent_and_wrong_scope_rejected(change):
    with pytest.raises(ValueError):
        review(**change)


def test_distinct_source_anchors_and_strict_checks():
    articles=ct.read_bodies(HOME)
    assert len(ct.legal.parse_structure(articles[688]))==7
    with pytest.raises(ValueError):
        ct.evidence(HOME,{**articles,688:ct.legal.normal(articles[688])})
    source=ct.evidence(HOME,articles)
    assert set(source["anchors"])=={"lead","a1","a2","b","c","d","p2","start","end"}
    a1,a2=(source["anchors"][i] for i in ("a1","a2"))
    assert a1["paragraph_id"]==a2["paragraph_id"] and a1["end_cp"]+1==a2["start_cp"]
    assert a1["sha256"]!=a2["sha256"] and len(source["bindings"])==16
    for unit in source["anchors"].values():
        text=ct.legal.normal(articles[unit["article"]])[unit["start_cp"]:unit["end_cp"]]
        assert text and ct.official.evidence_hash(text)==unit["sha256"]
        assert text not in json.dumps(source,ensure_ascii=False)
    for n in (688,689):
        with pytest.raises(ValueError):
            ct.evidence(HOME,{**articles,n:articles[n][:-1]+"?"})


def test_outputs_cannot_verify_themselves():
    packet=ct.compile_review(HOME)
    assert len(packet["items"])==len(set(t["id"] for t in packet["items"]))>=16
    assert packet["received"]==0 and not packet["release_eligible"]
    first=ct.blank_form(packet,"A")
    second=ct.blank_form(packet,"B")
    assert first!=second and first["queue_sha256"]==second["queue_sha256"]
    assert all(row["decision"] is None and row["signature"] is None for row in first["items"])
    assert all("candidate" not in row and "code" not in row for row in first["items"])
    assert "candidate" not in json.dumps(packet["items"])
    assert ct.compile_review(HOME)==packet
    with pytest.raises(ValueError):
        ct.blank_form(packet,"AI")


def test_review_page_is_blind_and_has_no_remote_assets():
    packet=ct.compile_review(HOME)
    html=ct.review_page(packet)
    assert html.count("<details") ==43 and all(html.count('id="'+i["id"]+'"')==1 for i in packet["items"])
    assert "A.json" in html and "B.json" in html and "queue.json" in html
    assert all(x not in html.lower() for x in ("<script","<iframe","<img","<form","technical.json"))
    assert not any(r["code"] in html for r in ct.technical(packet))
    assert "chưa thực hiện" in html and "đang thực hiện" in html
    assert "Không có thỏa thuận" in html


def test_binding_is_not_a_transition_clearance():
    from research.v3.knowledge.legal import ArticleVersion,approved_decision
    example=ArticleVersion("example","BLDS2015","688","1","a",CUT,None,"PENDING_REVIEW",
                          "UNKNOWN","metadata","civil",transition="transition")
    result=approved_decision([example],law_code="BLDS2015",article_number="688",scope="civil",
                            day=POST,clause="1",point="a",facts={"transition":review(agreement="none")})
    assert result.reason=="TRANSITION_FACTS_REQUIRED" and result.version is None


def test_never_resolve_from_unsealed_packet(tmp_path):
    packet=ct.compile_review(HOME)
    assert len(ct.technical(packet))==43
    assert ct.verify_output(HOME,packet,ct.technical(packet),
                            ct.blank_form(packet,"A"),ct.blank_form(packet,"B"))
    from copy import deepcopy
    for field in ("train","release_eligible","human_verified","citation_allowed"):
        changed=deepcopy(packet)
        changed[field]=True
        with pytest.raises(ValueError):
            ct.verify_output(HOME,changed,ct.technical(packet),ct.blank_form(packet,"A"),ct.blank_form(packet,"B"))
    original=ct.technical(packet)
    original[0]["candidate"]="fake"
    with pytest.raises(ValueError):
        ct.verify_output(HOME,packet,original,ct.blank_form(packet,"A"),ct.blank_form(packet,"B"))
    with pytest.raises(ValueError):
        ct.verify_output(HOME,packet,ct.technical(packet),ct.blank_form(packet,"B"),ct.blank_form(packet,"A"))


def test_predecessor_and_actual_queue():
    from research.v3.knowledge.checkpoint_audit import previous_025
    from research.v3.knowledge.recovery import load_json
    assert previous_025(HOME.parent)==95
    folder=HOME/"drafts/transition-026"
    packet=load_json(folder/"queue.json")
    assert ct.verify_output(HOME,packet,load_json(HOME/"evidence/transition-026/technical.json"),
                            load_json(folder/"A.json"),load_json(folder/"B.json"))
    assert (folder/"REVIEW.html").read_bytes()==ct.review_page(packet).encode()
    assert len({i["digest"] for i in packet["items"]})==43
    assert len({ct.civil_scan.identity(i["facts"]) for i in packet["items"]})==43
