"""Only K08 open design metadata and synthetic review decisions."""
from copy import deepcopy
from pathlib import Path

import pytest

from research.v3.knowledge.recovery import digest, load_json
from research.v3.knowledge.semantic_queue import (
    assemble, render, packet, inspect_pair, validate, write_bundle, verify_bundle, AUDIT,
)


@pytest.fixture(scope="module")
def book():
    owner = Path.home()/".codex/vietlaw-v3/03-knowledge"
    assert digest(owner/"evidence/leakage-004/open.json") == AUDIT
    return assemble(owner)


def test_pair_index(book):
    assert book["release_eligible"] is False and book["received"] == 0
    assert len(book["designs"]) == 272
    assert len(book["pairs"]) == 218
    assert sum(book["counts"].values()) == 218
    assert set(book["designs"]) == {r[k] for r in book["pairs"] for k in ("left_id","right_id")}
    for r in book["pairs"]:
        left,right = [book["designs"][r[k]] for k in ("left_id","right_id")]
        assert left["split"] != right["split"] and r["cue"]
        assert r["status"] == "PENDING_SEMANTIC_REVIEW"
    assert "danh mục" in book["pairs"][0]["cue"]
    for design in book["designs"].values():
        assert set(design) == {"split","task","issue","graph","source_group","variant_root"}
        assert design["split"] in ("train","validation","development")
    assert "reserve_" not in str(book)


def test_render_is_passive_and_escaped(book):
    copy = deepcopy(book)
    next(iter(copy["designs"].values()))["graph"] = "<script>bad</script>"
    page = render(copy)
    assert "&lt;script&gt;" in page and "<script" not in page and "http:" not in page
    assert "TF-IDF" in page and "0/436" in page and "P218" in page
    for key in book["designs"]:
        assert key in page


@pytest.mark.parametrize("fault",["split","duplicate","extra","id","score","drop","pin"])
def test_fail_closed_on_changes(book,fault):
    copy = deepcopy(book)
    pair = copy["pairs"][0]
    if fault=="split":
        copy["designs"][pair["left_id"]]["split"]="test"
    elif fault=="duplicate":
        copy["pairs"][-1]=deepcopy(pair)
    elif fault=="extra":
        pair["answer"]="untrusted"
    elif fault=="id":
        pair["right_id"]=pair["left_id"]
    elif fault=="score":
        pair["similarity"]=True
    elif fault=="drop":
        copy["pairs"].pop()
    else:
        copy["audit_sha256"]="1"*64
    with pytest.raises(ValueError):
        validate(copy)


def completed(book,slot):
    response=packet(book,slot,1)
    response.update(reviewer="RV01" if slot=="A" else "RV02", evidence_sha256=slot.lower()*64)
    for row in response["items"]:
        row.update(decision="DISTINCT", rationale="Đã đối chiếu dữ kiện quyết định trong thử nghiệm.")
    return response


def test_review_independence_and_no_approval(book):
    a,b=[packet(book,s,1) for s in "AB"]
    assert a["reviewer"] is None and a["items"][0]["decision"] is None
    assert len(a["items"])==16 and len(packet(book,"A",14)["items"])==10
    assert inspect_pair(book,1,a,b)["pending"]==16
    a,b=[completed(book,s) for s in "AB"]
    result=inspect_pair(book,1,a,b)
    assert result["needs_authentication"]==16 and result["release_eligible"] is False
    b["items"][0]["decision"]="RELATED"
    a["items"][1]["decision"]="UNCERTAIN"
    assert inspect_pair(book,1,a,b)["adjudicate"]==2
    b["reviewer"]="rv01"
    with pytest.raises(ValueError):
        inspect_pair(book,1,a,b)


@pytest.mark.parametrize("fault",["mixed","moved","slot","injected","decision","signature","empty"])
def test_packet_tamper(book,fault):
    a,b=[completed(book,s) for s in "AB"]
    if fault=="mixed":
        a["items"][0].update(packet(book,"A",2)["items"][0])
    elif fault=="moved":
        b["items"].reverse()
    elif fault=="slot":
        b["slot"]="A"
    elif fault=="injected":
        b["items"][0]["approved"]=True
    elif fault=="signature":
        a["evidence_sha256"]="invalid"
    elif fault=="empty":
        a["items"][0]["rationale"]=" "
    else:
        a["items"][0]["decision"]="PASS"
    with pytest.raises(ValueError):
        inspect_pair(book,1,a,b)


def test_inventory_and_no_clobber(tmp_path,book):
    root=tmp_path/"open"
    write_bundle(root,book)
    assert verify_bundle(root,book)==31
    with pytest.raises((FileExistsError,ValueError)):
        write_bundle(root,book)
    rogue=root/"unlisted.txt"
    rogue.write_text("untrusted")
    with pytest.raises(ValueError):
        verify_bundle(root,book)
    rogue.unlink()
    path=root/"A/01.json"
    path.write_bytes((root/"B/01.json").read_bytes())
    with pytest.raises(ValueError):
        verify_bundle(root,book)
