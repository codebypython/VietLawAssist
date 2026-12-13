"""Second-pass proposals. No silent substitution into the registered inventory."""
from pathlib import Path
import pytest
from research.v3.knowledge.revision import (
    build, refresh, reroute, make_draft, verify_review, generate, REVIEWED,
)
from research.v3.knowledge.recovery import load_json

ROOT=Path.home()/".codex/vietlaw-v3/03-knowledge"


def test_coverage_preserves_slots_and_quarantines():
    result=build(ROOT)
    assert result["release_eligible"] is False and result["human_verified"] is False
    assert len(result["fresh_review"])==45
    assert result["first_revision"]["coverage"]==45
    assert result["second_revision"]["coverage"]==45
    assert result["second_revision"]["contacts_per_view"]==45*(272+17)+990
    assert result["second_revision"]["new_only_contacts"]==len(REVIEWED)*(317)+(len(REVIEWED)*(len(REVIEWED)-1))//2
    assert len(result["pilot_checks"])==7 and len(result["second_revision"]["pilot_proposal"])==40
    assert all(r["pending"] is True for r in result["fresh_review"])
    assert not set(result["withdrawn_designs"])&{r["family_id"] for r in result["fresh_review"]}
    assert len(result["withdrawn_designs"])==len(REVIEWED)
    assert all(r["family_id"] not in result["first_revision"]["risk_ids"]
               for r in result["fresh_review"])
    assert not result["approval_count"] and result["locked"] is False
    assert all(len(r["reason"])>25 for r in result["suspicion_log"])
    text=generate(result)
    assert "7" in text and "45" in text and "K08" in text
    assert "<script" not in text and "http:" not in text


@pytest.mark.parametrize("fault",["unknown","wrong_cell","loss","reuse","prompt","approval"])
def test_rewrite_rejects_tamper(fault):
    first=load_json(ROOT/"drafts/alternatives-006/proposal.json")
    second=make_draft(ROOT)
    if fault=="unknown":
        second[0]["replaces"]="x"
    elif fault=="wrong_cell":
        second[0]["task"]="wrong"
    elif fault=="loss":
        second.pop()
    elif fault=="reuse":
        second[0]["issue"]=first["proposals"][0]["issue"]
    else:
        second[0][fault]="forged"
    with pytest.raises(ValueError):
        refresh(first,second)


def test_second_pass_on_disk():
    assert verify_review(ROOT)["approval_count"]==0
