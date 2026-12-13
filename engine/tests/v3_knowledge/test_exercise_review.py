"""Regression checks for fixed development fixtures. No reviewer is simulated."""
from copy import deepcopy

import pytest

from research.v3.knowledge import oracle
from research.v3.knowledge.exercise_review import crosscheck, report, render


def test_clarifications_preserve_facts_and_no_approval():
    before=oracle.exercises(),oracle.candidate_key()
    result=report()
    assert before==(oracle.exercises(),oracle.candidate_key())
    assert result["reviewed"]==0 and result["release_eligible"] is False
    assert result["checks"]==5 and result["errors"]==0
    assert result["cases"][1]["types"]==["direct","direct","representation"]
    assert result["cases"][3]["clarify"]==["ngay_sinh"]
    assert result["cases"][3]["conditional"]==2
    assert result["cases"][4]["clarify"]==["phan_quyen"]
    assert result["cases"][4]["conditional"]==0
    body=render(result)
    assert "ngày sinh" in body and "khả năng lao động" in body and "tỷ lệ" in body
    assert "PENDING" in body
    for key in oracle.candidate_key().values():
        for branch in key.get("branches",[]):
            for name in branch["result"]["final"]:
                if name=="nguoi_ban":
                    assert name not in body


@pytest.mark.parametrize("fault",["missing","type","dup","omitted","unexpected","extra_fact"])
def test_drift_and_incomplete_annotations(fault):
    cases=deepcopy(oracle.exercises())
    keys=deepcopy(oracle.candidate_key())
    if fault=="missing":
        cases[3]["missing"]=["kha_nang_lao_dong"]
    elif fault=="type":
        cases[1]["lawful_branches"][2]=["chau_1"]
    elif fault=="dup":
        cases[1]=cases[0]
    elif fault=="omitted":
        keys.pop(cases[3]["id"])
    elif fault=="unexpected":
        keys["another"]=keys[cases[1]["id"]]
    else:
        cases[4]["missing"].append("ngay_sinh")
    with pytest.raises(ValueError):
        crosscheck(cases,keys)
