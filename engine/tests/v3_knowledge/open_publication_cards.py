"""Exercise the isolated application, never the student's main account."""
import os
from pathlib import Path
import runpy
import pytest
from fastapi.testclient import TestClient
from research.v3.knowledge.course_chat import create_local_app
from research.v3.knowledge.course_sheet import GAP
from research.v3.knowledge import publication, gazette

ask=runpy.run_path(str(Path(__file__).with_name("open_inheritance.py")))["ask"]
DAY="Ngày công bố Luật 59/2024/QH15 là ngày 30/12/2024. Đúng hay sai?"
MISSING="Theo Điều 179 Luật 59/2024/QH15, việc này có trái luật không?"
OTHER="Nhà nước chỉ có tính giai cấp."


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    app=create_local_app(Path(os.environ["VLA_K05_HOME"]),tmp_path_factory.mktemp("cards")/"test.db")
    with TestClient(app) as cl:
        yield cl
    assert not app.state.llm_client.calls


@pytest.mark.parametrize("stream",[True,False])
@pytest.mark.parametrize("query,numbers,missing",[
    (DAY,[1],False),
    ("1. "+DAY+"\n2. "+OTHER,[1],False),
    ("1. "+OTHER+"\n2. "+DAY,[2],False),
    ("1. "+DAY+"\n2. "+DAY,[1,2],False),
    ("1. "+DAY+"\n2. "+MISSING,[1],True)])
def test_bound_metadata(client,query,numbers,missing,stream):
    a,p,t=ask(client,query,"AUTO",stream)
    assert t["outcome"]=="answer" and not t["raw_llm_used"]
    assert not p["statutory_hits"] and not p["claim_links"]
    card=p["publication_record"]
    assert card["sha256"]==publication.REFERENCE_SHA and card["legal_conclusion"] is False
    assert card["statement_numbers"]==numbers
    assert len(card["statement_bodies"])==len(numbers)
    assert all(body in a for body in card["statement_bodies"])
    assert card["order"] in a and card["index"] in a and "02/12/2024" in a
    assert ("Chưa đủ căn cứ cho câu 2." in p["warnings"])==missing
    assert not any("Chưa xác nhận được nguồn trực tiếp" in s for s in p["warnings"])
    assert t["warnings"]==p["warnings"]
    assert (GAP in a)==missing


def test_no_evidence_on_unsupported_claim(client):
    a,p,t=ask(client,MISSING,"AUTO",False)
    assert a.startswith(GAP) and not p.get("publication_record")
    assert t["outcome"]=="abstain" and not p["statutory_hits"] and p["warnings"]


def test_no_substitution(tmp_path,monkeypatch):
    monkeypatch.setattr(gazette,"card",lambda home:None)
    app=create_local_app(Path(os.environ["VLA_K05_HOME"]),tmp_path/"qa.db")
    with TestClient(app) as cl:
        a,p,t=ask(cl,DAY,"TRUE_FALSE",False)
        assert a.startswith(GAP) and not p.get("publication_record") and t["outcome"]=="abstain"


def test_served_index(client):
    from research.v3.knowledge import evidence_web, holiday_web, labor_web
    home=Path(os.environ["VLA_K05_HOME"])
    prior=evidence_web.runtime(home)/"index.html"
    expected=home/"runtime-028/dist/index.html"
    assert expected.parent==holiday_web.runtime(home)
    assert expected.read_bytes()!=prior.read_bytes()
    current=home/"runtime-029/dist/index.html"
    assert current.parent==labor_web.runtime(home)
    assert current.read_bytes()!=expected.read_bytes()
    reply=client.get("/")
    assert reply.status_code==200
    from research.v3.knowledge import scope_web
    latest=home/"runtime-030/dist/index.html"
    assert latest.parent==scope_web.runtime(home)
    assert latest.read_bytes()!=current.read_bytes()
    assert reply.content==latest.read_bytes()


NATURE="TH_CH01_SEC02_STATE_NATURE"
TRUE="Bản chất của Nhà nước không chỉ có tính giai cấp{join} mà còn có tính xã hội."
FALSE="Nhà nước chỉ có tính giai cấp{join} không có tính xã hội."


@pytest.mark.parametrize("join",[","," –"," —"])
@pytest.mark.parametrize("stream",[False,True])
def test_punctuation(client,join,stream):
    q=TRUE.format(join=join)
    a,p,t=ask(client,q,"TRUE_FALSE",stream)
    assert a.startswith("ĐÚNG.") and [x["doc_id"] for x in p["textbook_hits"]]==[NATURE]
    assert not p["statutory_hits"] and not t["raw_llm_used"]
    mixed="1. "+q+"\n2. "+FALSE.format(join=join)
    a,p,t=ask(client,mixed,"AUTO",stream)
    assert [v["verdict"] for v in p["statement_results"]]==["ĐÚNG.","SAI."],a
    assert [v["source_id"] for v in p["statement_results"]]==[NATURE,NATURE]
    assert not p["statutory_hits"] and not t["raw_llm_used"]


@pytest.mark.parametrize("date,expected",[("02/12/2024","ĐÚNG."),("02-12-2024","ĐÚNG."),("30-12-2024","SAI.")])
@pytest.mark.parametrize("suffix",["Đúng/sai?","Đúng hay sai?"])
def test_date_forms(client,date,expected,suffix):
    q=f"Ngày công bố Luật 59/2024/QH15 là ngày {date}. {suffix}"
    a,p,t=ask(client,q,"AUTO",False)
    assert a.startswith(expected),a
    assert p["publication_record"]["statement_bodies"]==[a]
    assert not p["statutory_hits"] and not t["raw_llm_used"]


@pytest.mark.parametrize("body",["02-12/2024","02-12-2024 đến ngày 30-12-2024","31-02-2024",
                                "02-12-2024, mọi điều khoản có hiệu lực ngay"])
def test_malformed(client,body):
    q=f"Ngày công bố Luật 59/2024/QH15 là ngày {body}. Đúng/sai?"
    a,p,t=ask(client,q,"AUTO",False)
    assert not p.get("publication_record") and not p["statutory_hits"]
    assert t["outcome"]=="abstain" and a.startswith(GAP)
