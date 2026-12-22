"""Open structural probes. All synthetic cases stay outside release data."""
from pathlib import Path
import os

import pytest

from research.v3.knowledge import legal, official
from research.v3.knowledge.checkpoint_audit import receipt_epoch


def test_exact_parent_required():
    raw = "Mở đầu\nđ) Cùng nội dung."
    result, spans = legal.align_unit(raw, legal.parse_structure(raw),
        "[X - Điều 1 - Khoản 99 - Điểm đ] Cùng nội dung.", "X", "1", "99", "đ")
    assert not spans and result == "CLAUSE_NOT_LOCATED"


def test_point_whitespace_and_continuation():
    raw = "1.\u00a0Dẫn\nd) Phần đầu\nphần tiếp theo\nđ)\u00a0Điểm khác.\n2. Khoản khác."
    spans = legal.parse_structure(raw)
    assert [(s.clause, s.point) for s in spans if s.kind == "point"] == [("1","d"),("1","đ")]
    d, crossed = [s for s in spans if s.kind == "point"]
    assert "phần tiếp" in raw[d.start:d.end] and "khác" not in raw[d.start:d.end]
    assert d.end <= crossed.start and all(legal.verify_span(raw, span) for span in spans)


def test_token_spacing_is_not_tone():
    assert official.compare("tài chính , ngân hàng", "tài chính, ngân hàng")["comparison"] == "DIFF_SPACING"
    assert official.compare("hoà bình", "hòa bình")["comparison"] == "DIFF_TONE_PLACEMENT_ONLY"
    for x,y in [("d", "đ"), ("hòa", "hóa"), ("1", "3"), ("và", "và không"), ("ô","ơ")]:
        assert official.compare(x,y)["comparison"] == "DIFF_CONTENT"


def test_verify_repeated_lead():
    from research.v3.knowledge.corrections import difference
    h = difference("A B phần chung", "A C phần chung")
    assert h["kind"] == "TEXT" and h["edits"][0]["before"] == [2,3]
    assert difference("03 năm","01 năm")["kind"] == "NUMBER"
    assert difference("không áp dụng.","không áp dụng;")["kind"] == "PUNCTUATION"
    assert difference("khoản ,","khoản,")["kind"] == "SPACING"
    assert difference("hoà", "hòa")["kind"] == "TONE"
    assert difference("không áp dụng","áp dụng")["kind"] == "TEXT"
    assert difference("điểm d","điểm đ")["kind"] == "TEXT"


def test_reconstruction_and_alias():
    from research.v3.knowledge.corrections import parts, relabel
    assert parts("Dẫn giống. Điểm.", "Dẫn giống.") == ("Dẫn giống.","Điểm.")
    assert parts("Điểm.",None) == (None,"Điểm.")
    with pytest.raises(ValueError):
        parts("Khác. Điểm.","Dẫn giống.")
    ref = "1. Dẫn\na) A\nd) Khác\n2. Dẫn\nđ) B"
    val = "[BLHS2015 - Điều 174 - Khoản 1 - Điểm đ] Dẫn B"
    with pytest.raises(ValueError):
        relabel(ref, val)
    ref = ref.replace("Khác","B")
    assert relabel(ref,val)["point_hint"] == "d"
    footnote = ref.replace("d) B","d) B .")
    assert relabel(footnote,val+".")["spacing"] is True
    with pytest.raises(ValueError):
        relabel(footnote,val+";")
    with pytest.raises(ValueError):
        relabel(footnote.replace("Dẫn","D ẫn"),val+".")
    with pytest.raises(ValueError):
        relabel(ref.replace("a) A","a) B"),val)


@pytest.mark.parametrize("day,want", [
    (None,"AS_OF_REQUIRED"),("2025-02-29","AS_OF_INVALID"),("2025-03-31","PRIOR_EDITION_REQUIRED"),
    ("2025-04-01","64/2025/QH15"),("2025-06-30","64/2025/QH15"),("2025-07-01","87/2025/QH15"),
    ("2025-07-02","87/2025/QH15"),("2027-02-27","87/2025/QH15"),("2027-02-28","87/2025/QH15"),
    ("2027-03-01","SUCCESSOR_REVIEW"),("2027-03-02","SUCCESSOR_REVIEW")])
def test_temporal_branches(day,want):
    from research.v3.knowledge.corrections import route
    r = route("VBQPPL2025","54","2","d",day)
    assert r["branch"] == want and not r["citation_allowed"]
    if want == "64/2025/QH15":
        assert r["decision"] == "NO_LOCATOR_IN_EDITION"
    if want == "87/2025/QH15":
        assert r["decision"] == "TRANSITION_FACTS_REQUIRED"


def test_district_termination():
    from research.v3.knowledge.corrections import route
    def branch(day,*facts):
        r = route("VBQPPL2025","54","2","d",day,*facts)
        assert not r["citation_allowed"]
        return r["transition"]
    assert branch("2027-02-28","district","none") == "CHECK_PRIOR_BOUNDARY"
    assert branch("2027-02-28","district","local") == "LOCAL_DISAPPLICATION_DATE"
    assert branch("2027-02-28","district","higher") == "SUPERIOR_EXCEPTION"
    assert branch("2027-03-01","district","none") == "DISTRICT_WINDOW_ENDED"
    assert branch("2027-03-01","district","local") == "LOCAL_DISAPPLICATION_DATE"
    assert branch("2027-03-01","other","none") == "CHECK_ARTICLE_83"
    with pytest.raises(ValueError):
        branch("2026-01-01","other","ignored")


def test_penal_scope():
    from research.v3.knowledge.corrections import route
    for day in ("2025-12-31","2026-01-01","2026-01-02"):
        r = route("BLHS2015","134","1","g",day)
        assert r["branch"] == ("PRIOR_EDITION_REQUIRED" if day < "2026-01-01" else "135/VBHN-VPQH")
        assert not r["citation_allowed"]
    assert route("BLHS2015","174","1","đ","2026-01-01")["decision"] == "NO_LOCATOR_IN_EDITION"
    assert route("BLHS2015","174","1","d","2026-01-01")["decision"] == "REVIEW_REQUIRED"
    assert route("BLHS2015","174","2","đ","2026-01-01")["decision"] == "REVIEW_REQUIRED"
    assert route("BLHS2015","174","2","g","2026-01-01")["decision"] == "REPEALED_MARKER"
    for code in ("NO","BLDS2015","VBQPPL2025"):
        assert route(code,"174","1","d","2026-01-01")["decision"] == "OUTSIDE_SLICE"


def test_epoch():
    from research.v3.knowledge.checkpoint_audit import previous_009
    assert previous_009(Path(os.environ["VLA_K05_HOME"]).parent)==73
    assert receipt_epoch("K06","005") == receipt_epoch("K07","005") == "007"
    assert receipt_epoch("K02","005") == "005"


def test_blind_form_preserves_status():
    from research.v3.knowledge.corrections import blank, check_blank
    form=blank("A","x","1"*64)
    check_blank(form,"A","x","1"*64)
    for k,v in [("reviewer","AI"),("human_verified",True),("citation_allowed",True),("decision","PASS"),
                ("slot","B"),("source_unit_id","y"),("basis_sha256","0"*64)]:
        with pytest.raises(ValueError):
            check_blank({**form,k:v},"A","x","1"*64)


def test_packet_contracts():
    from research.v3.knowledge.correction_audit import block_check, read87, row_evidence, reverse, locked
    from research.v3.knowledge.corrections import probes
    o = Path(os.environ["VLA_K05_HOME"])
    previous,visual=locked(o)
    assert len(previous["rows"])==2280 and len(visual["law87"])==7
    assert not any(r["citation_allowed"] for r in probes())
    with pytest.raises(ValueError):
        read87({"54":"2. X","55":"3. Y","57":"2. Z"})
    raw = "1. Bản mới\na) Nội dung giống.\nb) Hành vi mới."
    with pytest.raises(ValueError):
        block_check(raw,{"block_text_sha256":"0"*64})
    def example(point, value):
        header=f"[X - Điều 1 - Khoản 1 - Điểm {point}] "
        source=header+value
        unit=dict(clause="1",point_hint=point,byte_sha256=official.evidence_hash(source),
                  source_unit_id=f"X_D1_K1_P{point}")
        return row_evidence("X","1",raw,unit,source,"Bản cũ",None)
    assert example("a","Bản cũ Nội dung giống.")["change"]=="REPEATED_LEAD_ONLY"
    assert example("b","Bản cũ Hành vi cũ.")["change"]=="LEAD_AND_POINT"
    standalone = example("a","Nội dung giống.")
    assert standalone["change"] == "SAME" and standalone["lead"] is None
    with pytest.raises(ValueError):
        example("a","Nội dung khác.")
    found = reverse(raw, {("1",None),("1","a")})
    assert [(x["clause"],x["point"]) for x in found]==[("1","b")]
    assert reverse(raw,{("1",None),("1","a"),("1","b")})==[]


def test_repeals_have_distinct_parent():
    from research.v3.knowledge.corrections import route
    for clause in ("3","4"):
        assert route("BLHS2015","174",clause,"b","2026-01-01")["decision"] == "REPEALED_MARKER"
    assert route("BLHS2015","174","1","g","2026-01-01")["decision"] == "OUTSIDE_SLICE"


def test_immutable_digest_and_signatures():
    from research.v3.knowledge.correction_audit import authenticate, REVIEW_PIN
    with pytest.raises(ValueError):
        authenticate({"human_verified":True,"digest":REVIEW_PIN})


def test_full_readback_when_sealed():
    from research.v3.knowledge.correction_audit import verify_pack
    from research.v3.knowledge.recovery import load_json
    home = Path(os.environ["VLA_K05_HOME"])
    state = load_json(home/"STATE.json")
    if (home/"drafts/corrections-010/index.json").exists() or state["current_checkpoint"].endswith("-010.json"):
        assert verify_pack(home)["units"] == 70
