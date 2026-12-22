"""Real open-review evidence and fail-closed machine aggregation."""
from pathlib import Path
from copy import deepcopy
import pytest
from research.v3.knowledge.technical_review import (
    analyze, triage, components, verified_inputs, render, calculate,
)
from research.v3.knowledge.semantic_queue import assemble
from research.v3.knowledge.recovery import load_json, digest

OWNER=Path.home()/".codex/vietlaw-v3/03-knowledge"


def test_transitive_and_no_clearance():
    rows=[dict(id=f"P{i:03}",left_id=a,right_id=b,signal=s) for i,(a,b,s) in enumerate([
        ("a","b","HOLD"),("c","b","HOLD"),("d","c","CHECK"),("e","b","TOPIC")])]
    assert components(rows,{"HOLD"})==[["a","b","c"]]
    assert components(rows[::-1],{"HOLD","CHECK"})==[["a","b","c","d"]]


def test_diagnostic_only():
    results=analyze(OWNER)
    assert results["release_eligible"] is False and results["human_verified"] is False
    assert results["human_signatures"]==0
    findings=results["open_designs"]
    assert findings["signals"]=={"HOLD":24,"CHECK":98,"TOPIC":96}
    assert len(findings["pending"])==272
    assert len(findings["pairs"])==218
    holds=set(sum(findings["hold_components"],[]))
    assert holds and holds<set(findings["pending"])
    assert sum(findings["impact"].values())==len(holds)
    assert len(results["inheritance"])==5
    assert len(results["academic"])==8
    body=render(results)
    assert "K06" in body and "K07" in body and "P215" in body and "AC-08" in body
    assert "<script" not in body and "http:" not in body
    assert "chữ ký" in body


@pytest.mark.parametrize("case",["lost","duplicate","overclaim","empty","id","status"])
def test_machine_note_is_not_a_decision(case):
    book=assemble(OWNER)
    values=[row for label in "abcd" for row in
            load_json(OWNER/f"evidence/triage-005-{label}/notes.json")["rows"]]
    if case=="lost":
        values.pop()
    elif case=="duplicate":
        values[1]=values[0]
    elif case=="overclaim":
        values[0]["human_verified"]=True
    elif case=="empty":
        values[0]["reason"]=" "
    elif case=="id":
        values[0]["id"]="unregistered"
    else:
        values[0]["signal"]="ACCEPTED"
    with pytest.raises(ValueError):
        triage(book,values)


def test_report_hash_and_privacy(tmp_path):
    with pytest.raises((ValueError,FileNotFoundError)):
        verified_inputs(tmp_path)
    inputs=verified_inputs(OWNER)
    assert len(inputs)==7
    assert all(x["scope"]=="AI_ANALYSIS_OPEN" and x["human_verified"] is False and
               x["release_eligible"] is False for x in inputs.values())
    result=analyze(OWNER)
    assert "reserve_" not in str(result)
    assert all(row["status"]=="PENDING_HUMAN_REVIEW" for row in result["inheritance"])


def test_exact_review_numbers():
    assert calculate({"a":"1/3","b":"2/3"})=="1"
    assert calculate({"c":"0","d":"1"})=="1"
    for value in [True,-1,0.3,"-4","1.1","3/0","02","4/6"," 3","nan"]:
        with pytest.raises(ValueError):
            calculate({"x":value})


def test_history_and_dashboard():
    from research.v3.knowledge.checkpoint_audit import previous_004
    from research.v3.knowledge.audit_report import progress_005
    assert previous_004(OWNER.parent)==161
    assert "coordination-005/REVIEW.html" in progress_005(OWNER)


def test_new_prompts_keep_unknown_facts_and_avoid_answer_disclosure():
    from research.v3.knowledge.technical_review import revised_exercises
    result=revised_exercises(OWNER)
    assert result["release_eligible"] is False and result["human_verified"] is False
    assert len(result["rows"])==5
    for row in result["rows"]:
        assert set(row)=={"parent","id","parent_sha256","prompt"}
        assert row["parent"]!=row["id"]
    assert "toàn bộ tài sản chung" in result["rows"][1]["prompt"]
    assert "được giao phân chia" in result["rows"][2]["prompt"]
    assert "chưa rõ ngày" in result["rows"][3]["prompt"]
    assert "chưa ghi tỷ lệ" in result["rows"][4]["prompt"]
    assert all(t not in str(result) for t in ("893/6","267/2","1383/2","304 triệu","435 ×"))


def test_changed_allocation_rejected_even_if_total_unchanged():
    from research.v3.knowledge.technical_review import reconcile
    inputs=verified_inputs(OWNER)
    amounts=inputs["k02-b005"]["rows"][0]["amounts"]
    amounts["cha"],amounts["con"]=amounts["con"],amounts["cha"]
    with pytest.raises(ValueError):
        reconcile(OWNER,inputs)
