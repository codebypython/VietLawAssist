"""Synthetic unit tests. No public endpoint needed for test discovery."""
from copy import deepcopy
import pytest
from research.v3.knowledge.subspans import (
    official_span, reference, compare_candidates, check_bundle, civil, exact_scope
)
from research.v3.knowledge.official import evidence_hash


def body():
    return ["Lời dẫn", "1. Một mục có dẫn khoản 2. Một ví dụ", "a) Con", "b) Hai",
            "Dòng tiếp", "2. Hai", "3. Ba"]


def test_clause_includes_continuations_and_nested_points():
    units = body()
    result = official_span(units, "1")
    text = " ".join(units)
    assert text[result["start_cp"]:result["end_cp"]] == " ".join(units[1:5])
    assert result["blocks"] == [2,5]
    assert result["sha256"] == evidence_hash(" ".join(units[1:5]))
    assert "text" not in result
    exact = official_span(units, "3")
    assert exact["end_cp"] == len(text)
    assert official_span(units, None)["start_cp"] == 0


@pytest.mark.parametrize("lines,target", [
    (["1. A","1. B"],"1"), (["1. A","3. B"],"1"),
    (["1. A","2. B"],"3"), (["1. A","2. B"],"01"),
    (["1. A","2. B"],"0"), (["1.","2. B"],"1"), ([" ", "1. A"],"1"),
    (["1. A\n2. B"],"1"), ([],None), (["2. B","1. A"],"1")])
def test_reject_bad_ranges(lines,target):
    with pytest.raises(ValueError):
        official_span(lines,target)


def test_no_implicit_ranges_or_claims():
    source = reference(["1. Dữ liệu", "2. Khoản hai"], {"page":3})
    raw = "1. Dữ liệu\n2. Khoản hai"
    candidate = {"source_id":"F-STATUTES","raw_sha256":evidence_hash(raw),
                 "spans":[{"ordinal":1,"start_cp":0,"end_cp":10,"raw_sha256":evidence_hash(raw[:10])}]}
    row = {"locator":{"code":"BLDS2015","article":"10","clause":"1","point":None},
           "candidates":[candidate],"pointer_id":"a"*64,"target":"BLDS2015:10:1",
           "article_comparison":{"official_normalized_sha256":evidence_hash(" ".join(source["lines"]))}}
    materials = {"F-STATUTES":{("BLDS2015",10):raw}}
    result = compare_candidates(row,source,materials)
    assert result["comparisons"][0]["comparison"] == "MATCH_NFC_WHITESPACE"
    assert result["citation_allowed"] is False
    assert "Dữ liệu" not in str(result)
    for label in ("wrong-source", "wrong-offset", "wrong-official", "wrong-label", "wrong-article"):
        variant = deepcopy(row)
        if label == "wrong-source":
            variant["candidates"][0]["raw_sha256"] = "f"*64
        if label == "wrong-offset":
            variant["candidates"][0]["spans"][0]["end_cp"] = 11
        if label == "wrong-official":
            variant["article_comparison"]["official_normalized_sha256"] = "a"*64
        if label == "wrong-label":
            variant["locator"]["point"] = "đ"
        if label == "wrong-article":
            variant["target"] = "BLDS2015:1:1"
        with pytest.raises(ValueError):
            compare_candidates(variant,source,materials)


def test_source_inventory_and_refusals():
    assert exact_scope("BLDS2015", "45") == ("BLDS2015",45)
    for raw in ("01","0","1a","3\n",""):
        with pytest.raises(ValueError):
            exact_scope("BLDS2015",raw)
    with pytest.raises(ValueError):
        exact_scope("BAD","12")
    with pytest.raises(ValueError):
        check_bundle([],[])
    with pytest.raises(ValueError):
        reference(["1. A"],{})
    with pytest.raises(ValueError):
        civil("malformed")


def test_duplicate_html_ids_and_misleading_classes():
    from research.v3.knowledge.official import Paragraph, Article
    from research.v3.knowledge.subspans import bind_document
    h = Paragraph("shared", {"prov-article"}, "Điều 1. Tên")
    rows = [h, Paragraph("shared", {"prov-article"}, "1. Thử"), Paragraph(None, set(), "2. Kiểm")]
    docs = {1:Article(h,"1. Thử 2. Kiểm",["shared",None])}
    record = bind_document(rows,docs,"BLDS2015",{1})["BLDS2015",1]
    assert record["lines"] == ["1. Thử","2. Kiểm"]
    assert record["location"]["paragraph_ordinals"] == [2,3]
    with pytest.raises(ValueError):
        bind_document(rows+[h],docs,"BLDS2015",{1})
    with pytest.raises(ValueError):
        bind_document(rows[0:2],docs,"BLDS2015",{1})
