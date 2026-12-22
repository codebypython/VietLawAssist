"""Synthetic boundary tests and local evidence replay. No network during pytest."""
from copy import deepcopy
from pathlib import Path
import os

import pytest

from research.v3.knowledge import civil_scan as scan


def test_pdf_range_is_exact():
    doc = b"%PDF-1.4 /ByteRange [0 000 000 000] /Contents <30800000> end %%EOF"
    a,b=doc.index(b"<"),doc.index(b">")+1
    doc=doc.replace(b"000 000 000",f"{a:03} {b:03} {len(doc)-b:03}".encode())
    cms,content,segments=scan.detached(doc)
    assert cms==bytes.fromhex("30800000") and content==doc[:a]+doc[b:]
    assert segments==[0,a,b,len(doc)-b]
    for bad in (doc+b" ",doc[:-1],doc.replace(b"0 0",b"1 0",1),doc.replace(b"3080",b"GGGG"),
                doc+doc,doc.replace(b"Contents",b"NotField")):
        with pytest.raises(ValueError):
            scan.detached(bad)


def test_locator_and_scope():
    assert scan.volume(365)==1 and scan.volume(366)==2 and scan.volume(689)==2
    for i in (0,-1,690,True,22.0):
        with pytest.raises(ValueError):
            scan.volume(i)
    assert scan.heading("| Điều 23. Khó khăn trong nhận thức")==23
    for s in ("theo Điều 20. Trong luật","Điều 22a. Văn bản", "Điều 2222. Sai",
              "khoản 1 Điều 611. Khác", "Điều 0. Sai","Điều 023. Sai"):
        assert scan.heading(s) is None


def test_word_comparisons_do_not_hide_negation_or_diacritics():
    assert scan.compare("Toà án","Toa\u0300 a\u0301n")["kind"]=="MATCH_NFC_WHITESPACE"
    assert scan.compare("Toà án","Tòa án")["kind"]=="DIFF_TONE_PLACEMENT_ONLY"
    for x,y in (("không được","được"),("đủ 16 tuổi","đủ 18 tuổi"),
                ("Điều 22","Điều 23"),("1. a 2. b","2. b 1. a"),
                ("1. a 2. b","1. a 1. a 2. b"),("được","phải")):
        delta=scan.compare(x,y)
        assert delta["kind"]=="DIFF_CONTENT" and delta["edits"]
        assert x not in repr(delta) and y not in repr(delta)


def test_ambiguous_and_wrong_volume_are_not_resolved():
    hits=[(1,4,1),(2,4,3),(2,4,6),(3,4,9),(4,95,1)]
    found=scan.unique_locations(hits)
    assert found=={1:(4,1),3:(4,9)}
    assert not scan.unique_locations([(2,5,1),(3,4,3)])
    assert not scan.unique_locations([(611,94,1),(20,95,1)])


def test_replay_and_reject_tamper():
    home=Path(os.environ["VLA_K05_HOME"])
    row=scan.load_json(home/scan.ARTIFACT)
    assert scan.verify_local(home,row)["articles"]==689
    for path,val in [(("documents",1,"mathematical_signature"),True), (("articles",22,"article"),24),
                     (("articles",610,"document"),1),(("citation_allowed",),True),
                     (("documents",0,"chain_verified"),True),(("articles",0,"sha256"),"0"*64)]:
        change=deepcopy(row)
        loc=change
        for key in path[:-1]:
            loc=loc[key]
        loc[path[-1]]=val
        with pytest.raises(ValueError):
            scan.verify_local(home,change)


def test_pinned_gaps_and_review():
    home=Path(os.environ["VLA_K05_HOME"])
    raw=scan.load_json(home/scan.ARTIFACT)
    new=scan.index_rows(home,raw)
    assert len(new)==689 and sum(r["kind"]=="AI_IMAGE_LOCATOR" for r in new)==11
    assert new[101]["page"]==30 and new[191]["page"]==54
    assert all(not r["human_verified"] and not r["citation_allowed"] for r in new)
    assert new[610]["file_page"]==57 and new[643]["file_page"]==66
    queue=scan.review_queue(home)
    assert len(queue["items"])==35
    assert scan.review_form(queue,"A")["decisions"]==scan.review_form(queue,"B")["decisions"]
    with pytest.raises(ValueError):
        scan.review_form(queue,"C")
    with pytest.raises(ValueError):
        scan.index_rows(home,dict(raw,articles=raw["articles"][:-1]))


def test_untrusted_ocr_header_cannot_be_promoted():
    assert not scan.unique_locations([(102,30,35),(102,30,35)])
    assert not scan.unique_locations([(192,30,35),(192,54,19)])
    assert scan.heading("Điền 405. Hợp đồng theo mẫu") is None
    assert scan.heading("Điều 302. Quyền nhận lại tài sản bảo đảm")==302


def test_prior_history():
    from research.v3.knowledge.checkpoint_audit import previous_022,receipt_epoch
    assert previous_022(Path(os.environ["VLA_K05_HOME"]).parent)==95
    assert receipt_epoch("K06","007")=="017"
