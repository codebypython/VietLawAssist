import pytest
from research.v3.knowledge.source_units import inspect_unit, classify, summarize, explain_gloss
from research.v3.knowledge.official import evidence_hash


def unit(label, body, clause="1", point=None):
    header = "[LA - Điều 4 - Khoản " + clause + (f" - Điểm {point}" if point else "") + "]"
    text = header + " " + body
    return dict(clause=clause, point_hint=point, source_unit_id=label, byte_sha256=evidence_hash(text)), text


def test_contiguous_and_composite_units():
    raw = "1. Kiểm điều kiện:\na) A;\nb) B.\n2. Hết."
    item, value = unit("one","Kiểm điều kiện: B.",point="b")
    r = inspect_unit("LA","4",raw,item,value)
    assert r["comparison"] == "MATCH_NFC_WHITESPACE"
    assert [x["kind"] for x in r["proof"]] == ["clause_lead","point"]
    assert r["proof"][0]["end"] < r["proof"][1]["start"]
    assert not r["citation_allowed"]
    assert "điều kiện" not in str(r)
    other, value = unit("two","Không đúng",clause="2")
    assert inspect_unit("LA","4",raw,other,value)["comparison"] == "DIFF_CONTENT"


def test_distinguish_body_mismatch_from_label_gap():
    raw = "1. Mục một\n2. Mục hai"
    item, value = unit("one","Mục hai",clause="3")
    r = inspect_unit("LA","4",raw,item,value)
    assert r["comparison"] == "NO_EXACT_LOCATOR" and not r["proof"]
    with pytest.raises(ValueError):
        inspect_unit("LA","4",raw,item,value+"!")
    with pytest.raises(ValueError):
        inspect_unit("LA","4","1. A\n1. B",item,value)


def test_header_and_whitespace():
    raw = "1. Nội dung  ngắn"
    item, value = unit("one","Nội dung ngắn")
    assert inspect_unit("LA","4",raw,item,value)["comparison"] == "MATCH_NFC_WHITESPACE"
    assert inspect_unit("LA","30",raw,item,value)["comparison"] == "NO_EXACT_LOCATOR"
    assert classify("X","Y") == "DIFF_CONTENT"
    with pytest.raises(ValueError):
        summarize([],714)


def test_limited_parenthetical_annotation():
    assert explain_gloss("Căn cứ (chú thích).","Căn cứ.") == "PARENTHETICAL_ADDITION"
    assert explain_gloss("Căn (biến đổi) cứ.","Căn cứ.") == "OTHER_DIFFERENCE"
    assert explain_gloss("Căn cứ cũ.","Căn cứ.") == "OTHER_DIFFERENCE"
    assert explain_gloss("Căn cứ.","Căn cứ.") == "IDENTICAL"


def test_detached_numerals_preserve_offsets_and_subheadings():
    from research.v3.knowledge.source_units import join_labels
    raw = "1.\nĐiều kiện:\na) A\n2.\nĐiều kiện mới:\na) B"
    revised = join_labels(raw)
    assert len(revised) == len(raw)
    item,value = unit("two", "Điều kiện mới: B", clause="2",point="a")
    result = inspect_unit("LA","4",revised,item,value)
    assert result["comparison"] == "MATCH_NFC_WHITESPACE"
    part = result["proof"][-1]
    assert raw[part["start"]:part["end"]] == "B"
    assert join_labels("1.\n2. Không nối") == "1.\n2. Không nối"
    assert join_labels("10.000.000\nmức") == "10.000.000\nmức"


def test_unnumbered_mismatch_distinct_from_absence():
    value = "[LA - Điều 4] Tài sản chung"
    item = dict(clause="0",point_hint=None,source_unit_id="lead",
                byte_sha256=evidence_hash(value))
    result = inspect_unit("LA","4","Tài sản riêng",item,value)
    assert result["comparison"] == "DIFF_CONTENT" and result["proof"][0]["kind"] == "article"
    wrong = inspect_unit("LA","5","Tài sản riêng",item,value)
    assert not wrong["proof"]


def test_family_evidence_cannot_approve():
    from research.v3.knowledge.source_units import family_check
    sample = {"articles":{f"HNGD2014:{n}":{"evidence_status":"ARTICLE_PIN_MISSING"}
                         for n in (66,131,132)}}
    refs = {("HNGD2014",n):{"lines":["1. Nội dung", "2. Mục sau"],
                            "location":{"heading_ordinal":n}} for n in (66,131,132)}
    found = family_check(sample,refs)
    assert len(found) == 3 and all(x["citation_allowed"] is False for x in found)
    assert "Nội dung" not in str(found)
    del refs["HNGD2014",66]
    with pytest.raises(ValueError):
        family_check(sample,refs)
