"""Isolation regressions. Every example is synthetic."""
from copy import deepcopy
import json
from math import comb
import pytest

from research.v3.knowledge.leakage import (
    exact_score, candidates, check_open, custodian_flags, fingerprint, words, comparison_flags,
    prepare, open_registry, audit_registry, article_question, MASK, SUSPECT,
)


def item(k, split="train", **kw):
    row = dict(id=f"open-{k}", family_id=f"case-{k}", variant_root=f"original-{k}",
               source_group=f"group-{k}", split=split, entities=[], graph=None, answer="",
               question=["Một phép thử hoàn toàn mới", "Đổi thứ tự trong dãy tam giác",
                         "Một người nhận công văn sau ngày thứ tư", "Biên bản họp có đúng thủ tục",
                         "Số đo quả cân thay đổi hai lần"][k % 5])
    row.update(kw)
    return row


def test_nfc_entity_and_number_mask():
    a = item(1,question="Ông Nguyễn Văn An trả 1.250.000₫",entities=["Nguyễn Văn", "Nguyễn Văn An"])
    b = item(2,"validation",question="ôNG   Bình trả 780₫!",entities=["Bình"])
    f = comparison_flags(prepare(a),prepare(b))
    assert MASK in f
    c = item(3,question="Tòa soạn. Án?",entities=["An"])
    assert words(c["question"],c["entities"]) == ("tòa","soạn","án")
    d = item(4,question="Tòa soạn! ÁN")
    assert "EXACT" in comparison_flags(prepare(c),prepare(d))
    assert words("đổ xe năm 2026") != words("đỗ xe năm 2026")
    assert words("Ông An giao 12,5 kg",["An"]) == words("Ông Anh giao 31 kg",["Anh"])


def test_minhash_never_vetoes_manual_or_exhaustive():
    assert exact_score(set(),set()) == 0
    assert exact_score(set(range(8)),set(range(10))) == .8
    assert fingerprint({("a",)*5,("b",)*5}) == fingerprint({("b",)*5,("a",)*5})
    assert fingerprint(set()) is None
    rows=[item(0,question="a b c d e f g h i j k l m n"),
          item(1,"validation",question="a b c d e f g h i j k l"),
          item(2,"development",question="a b c d e f g h i j k")]
    a,b,c = map(prepare,rows)
    assert "NEAR" in comparison_flags(a,b)
    assert SUSPECT in comparison_flags(a,c)
    assert (0,1) in candidates([a,b,c])
    assert check_open(rows)["all_pairs"] == 3
    assert len(check_open(rows)["quarantined"])==3


def test_disjoint_short_pairs_and_same_split_variants():
    a,b = item(0,question="Xin hỏi"),item(1,question="Còn nữa")
    assert not check_open([a,b])["quarantined"]
    b.update(family_id=a["family_id"],source_group=a["source_group"],variant_root=a["variant_root"])
    assert not check_open([a,b])["quarantined"]
    b["question"]=a["question"]
    assert len(check_open([b,a])["quarantined"])==2


def test_transitive_cross_partition_quarantine_and_determinism():
    rows=[item(0),item(1,source_group="group-0"),item(2,"development",variant_root="original-1"),item(3)]
    out = check_open(rows)
    assert [q["id"] for q in out["quarantined"]] == ["open-0","open-1","open-2"]
    assert out["quarantined"] == check_open(rows[::-1])["quarantined"]
    assert out["components_held"] == 1
    assert out["release_eligible"] is False
    assert "tam giác" not in json.dumps(out,ensure_ascii=False)


def test_structural_relabel_and_rare_answer():
    a = dict(nodes=[dict(id="A",role="buyer"),dict(id="B",role="seller")],
             edges=[dict(src="A",dst="B",relation="transfer")],issues=["capacity"])
    b = deepcopy(a)
    b["nodes"][0]["id"]="C"
    b["edges"][0]["src"]="C"
    rows=[item(0,graph=a),item(1,"development",graph=b,answer="Tín hiệu khác nhau theo buổi sáng"),
          item(2,answer="Tín hiệu khác nhau theo buổi tối")]
    result = check_open(rows)
    assert result["pairs_by_reason"]["GRAPH"]==1
    assert result["pairs_by_reason"]["ANSWER_RARE"]==1
    assert len(result["quarantined"])==3


@pytest.mark.parametrize("field,value", [("question","??"),("family_id",""),("variant_root",None),
    ("id","file/test"),("split","test"),("split","holdout"),("entities","x"),("answer",None)])
def test_bad_input(field,value):
    with pytest.raises(ValueError):
        check_open([item(0),item(1,**{field:value})])


def test_custodian_only_ids_never_a_sealed_cluster():
    a,b,c = item(0),item(1,"validation"),item(2,source_group="group-0")
    ref=item(3,"test",question=a["question"],id="do-not-emit",answer="DO-NOT-EMIT in any report")
    out=custodian_flags([a,b,c],[ref])
    assert set(out)=={"open-0","open-2"} and all(isinstance(v,list) for v in out.values())
    assert "do-not-emit" not in json.dumps(out).lower()
    assert "open-1" not in out
    with pytest.raises(ValueError, match="invalid custody input"):
        custodian_flags([a], [dict(ref,question=None)])
    with pytest.raises(ValueError):
        custodian_flags([a],[])
    with pytest.raises(ValueError):
        check_open([ref])


def test_locked_design_registry_excludes_reservations():
    reg = open_registry()
    assert len(reg)==272 and all(x["kind"]=="design" for x in reg)
    report = audit_registry(reg)
    assert report["all_pairs"]==comb(272,2) and report["split_counts"]=={
             "train":160,"validation":32,"development":80}
    assert report["by_split_pairs"]=={"development/train":12800,
        "development/validation":2560,"train/validation":5120}
    assert not report["release_eligible"]
    assert "reserve_" not in json.dumps(report)
    assert article_question(reg[0]) not in json.dumps(report,ensure_ascii=False)
    assert report["method"]["manual_from"]==.70
    with pytest.raises(ValueError):
        audit_registry(reg[:-1])
    with pytest.raises(ValueError):
        audit_registry([dict(reg[0],graph="changed"),*reg[1:]])


def test_rare_open_signal_not_lost_to_custody():
    rows=[item(i,answer=f"Cùng cụm từ đặc trưng riêng {i}") for i in range(3)]
    ref=item(4,"test",answer="Cùng cụm từ đặc trưng riêng khác")
    assert check_open(rows)["pairs_by_reason"]["ANSWER_RARE"] == 3
    assert custodian_flags(rows,[ref]) == {r["id"]:["CUSTODY_OVERLAP"] for r in rows}
    another=item(4,"test",answer="Ghi chú riêng hoàn toàn không giao nhau")
    assert set(custodian_flags(rows,[another])) == {r["id"] for r in rows}


def test_answer_repeat_and_approved_boilerplate():
    import hashlib
    body="Cụm cố định dài hơn năm từ"
    rows=[item(i,answer=body) for i in range(4)]
    assert check_open(rows)["pairs_by_reason"]["ANSWER_EXACT"] == 6
    h=hashlib.sha256(body.encode()).hexdigest()
    ignored={i:[(0,len(body),"law",h)] for i in range(4)}
    assert not check_open(rows,exclusions=ignored,approved={("law",h)})["quarantined"]
    assert len(check_open(rows,exclusions=ignored,approved={("rubric",h)})["quarantined"])==4
    rows[2]["answer"]="Cụm cố đị\u200bnh dài hơn năm từ"
    assert check_open(rows)["pairs_by_reason"]["ANSWER_EXACT"] == 6


def test_unresolved_graph_short_and_unicode():
    assert words("quyê\u200b\u0300n") == words("quyền")
    missing=check_open([item(0,question="Xin hỏi"),item(1)])
    assert missing["review_gaps"]==dict(short_prompts=["open-0"],missing_graph=["open-0","open-1"],
                                        missing_answer=["open-0","open-1"])
    from research.v3.knowledge.family_graph import graph_key
    with pytest.raises(ValueError):
        graph_key(dict(nodes=[],edges=[],issues=[]))
    a=dict(nodes=[dict(id="ông",role="người")],edges=[dict(src="o\u0302ng",dst="ông",relation="gửi")],
           issues=["quyền"])
    b=deepcopy(a)
    b["edges"][0]["src"]="ông"
    b["nodes"][0]["role"]="người"
    b["issues"]=["quyền"]
    assert graph_key(a)==graph_key(b)
    b["nodes"].append(dict(id="o\u0302ng",role="người"))
    with pytest.raises(ValueError):
        graph_key(b)


@pytest.mark.parametrize("change",[{"answer":"x"*100001},{"entities":["a"*5000]},
                                   {"entities":["\ud800"]},{"question":"abc\ud800"}])
def test_reject_excess_or_broken(change):
    with pytest.raises(ValueError):
        check_open([item(0,**change)])


def test_duplicate_private_identity_and_wrong_role_are_rejected():
    a,b=item(0),item(1,"test")
    for invalid in [dict(b,id="OPEN-0"),dict(b,split="train"),dict(b,split=None)]:
        with pytest.raises(ValueError,match="invalid custody input"):
            custodian_flags([a],[invalid])
    assert custodian_flags([a],[b])=={}
