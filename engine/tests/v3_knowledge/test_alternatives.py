"""Coverage tests for the proposed replacement design inventory. No sealed rows."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import json
import pytest

from research.v3.knowledge.alternatives import (
    source_material, assign, diagnostics, validate_specs, hold_closure,
    assemble, render, verify_files, STRATA, OPEN, TYPES, overlap_pairs,
)
from research.v3.knowledge.families import rank, logical, MODES
from research.v3.knowledge.checkpoint_audit import previous_005

OWNER=Path.home()/".codex/vietlaw-v3/03-knowledge"


@pytest.fixture(scope="module")
def materials():
    return source_material(OWNER)


def counts(rows):
    return Counter(tuple(r[key] for key in (*STRATA,"split")) for r in rows)


def test_assignment_does_not_move_a_single_prior_family(materials):
    reg,held,pilot,proposals=materials
    initial=logical(reg)
    actual=assign(reg,held,pilot,proposals)
    assert initial==logical(reg)
    assert actual==assign(reg[::-1],set(held),set(pilot),proposals[::-1])
    old={r["family_id"]:r for r in reg}
    active={r["family_id"]:r for r in actual["projected"]}
    assert len(active)==272 and not active.keys()&held
    assert all(active[k]==old[k] for k in old.keys()-held)
    assert counts(actual["projected"])==counts(reg)
    assert len(actual["edges"])==45 and len(actual["candidates"])==45
    assert {x["withdraw_if_confirmed"] for x in actual["edges"]}==held
    assert {x["proposed"] for x in actual["edges"]}==active.keys()-old.keys()
    assert len(pilot)==40 and len(pilot & held)==7
    assert len(set(actual["proposed_pilot"]))==40
    assert set(actual["proposed_pilot"])&pilot==pilot-held
    assert all(active[k]["split"]=="development" for k in actual["proposed_pilot"])
    assert Counter(active[k]["task"] for k in actual["proposed_pilot"])==Counter({m:5 for m in MODES})
    assert actual["release_eligible"] is False
    for issue in {tuple(item[k] for k in STRATA) for item in actual["candidates"]}:
        members=[r for r in actual["candidates"] if tuple(r[k] for k in STRATA)==issue]
        ordered=sorted(members,key=lambda r:rank(r["family_id"]))
        assert [OPEN.index(x["split"]) for x in ordered]==sorted(OPEN.index(x["split"]) for x in ordered)


@pytest.mark.parametrize("bad",["missing","extra","old","topic","split","question","duplicate","graph",
                               "dev","answer","tag","rights","blank","kind","sealed","claim"])
def test_preallocation_rejects_tamper(materials,bad):
    reg,held,pilot,proposals=materials
    cases=deepcopy(proposals)
    if bad=="missing":
        cases.pop()
    elif bad=="extra":
        cases.append(cases[0])
    elif bad=="old":
        cases[0]["issue"]=reg[0]["issue"]
    elif bad=="topic":
        cases[0]["topic"]="Đổi chủ đề"
    elif bad=="duplicate":
        cases[1]["issue"]=cases[0]["issue"]
    elif bad=="graph":
        cases[0]["graph"]=reg[0]["graph"]
    elif bad=="dev":
        cases[0]["difficulty"]="unknown"
    elif bad=="tag":
        cases[0]["scenario_tags"]=["unknown"]
    elif bad=="blank":
        cases[0]["source_needs"]=[" "]
    elif bad=="sealed":
        cases[0]["issue"]="reserve_12345678901234567890"
    else:
        cases[0][bad]="test"
    with pytest.raises(ValueError):
        validate_specs(reg,held,cases)


def test_assignment_partial_cluster_cannot_escape(materials):
    reg,held,pilot,specs=materials
    with pytest.raises(ValueError):
        assign(reg,held-{min(held)},pilot,specs)
    with pytest.raises(ValueError):
        assign(reg,held,pilot-{min(pilot)},specs)


def test_component_closure_includes_retired_and_cross_split_designs():
    assert hold_closure({"a"},[("a","b"),("c","b"),("e","f")])==["a","b","c"]
    assert hold_closure({"a"},[])==["a"]


def test_audit_all_new_pairs_and_old_contacts(materials):
    info=assemble(OWNER)
    audit=info["diagnostics"]
    assert audit["new_vs_prior"]==45*272
    assert audit["new_vs_new"]==990
    assert audit["pairs_per_view"]==13230
    assert audit["cross_split"]+audit["same_split"]==13230
    assert set(audit["views"])=={"issue","graph","combined"}
    assert len(audit["neighbours"])==45
    assert all(r["prior_any"]["id"] and r["prior_other_split"]["id"] and r["new_peer"]["id"]
               for r in audit["neighbours"])
    assert all(info[k] is False for k in ("release_eligible","human_verified","registration_changed"))
    assert len(info["pending"])==45
    assert "reserve_" not in json.dumps(info,ensure_ascii=False)
    assert len(info["impact"])==8
    body=render(info)
    assert "13.230" in body and "45" in body and "K08" in body
    assert "<script" not in body and "http:" not in body


def test_old_incident_edges_and_same_split_are_checked():
    def row(index,split,question):
        return dict(family_id=f"fam_{index}",source_group=f"g_{index}",variant_root=f"r_{index}",
                    issue=question,graph=f"X {index}",split=split)
    old=[row(0,"development","Một giao dịch được ký trong tuần"),
         row(1,"train","Tổng giá trị hàng đã nhận")]
    new=[row(2,"development",old[0]["issue"]),row(3,"validation",old[1]["issue"])]
    hits=overlap_pairs(old,new,"issue")
    assert {(v["a"],v["b"]) for v in hits}=={("fam_0","fam_2"),("fam_1","fam_3")}
    assert all("EXACT" in v["signals"] for v in hits)


def test_prior_checkpoint_and_audit():
    from research.v3.knowledge.audit_report import progress_006
    assert "alternatives-006/REVIEW.html" in progress_006(OWNER)
    assert previous_005(OWNER.parent)==93
    assert verify_files(OWNER)["release_eligible"] is False
