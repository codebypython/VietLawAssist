import json
from pathlib import Path

import pytest

from research.v3.knowledge.casebook import check_visual, assemble, html
from research.v3.knowledge.checkpoint_audit import previous_002


def test_exact_matches_are_not_authority():
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    record = assemble(root)
    assert record["counts"] == dict(units=70, links=85, evidence_rows=8, family=3)
    assert sum(r["signal"]=="LABEL_CONFLICT" for r in record["units"]) == 1
    assert sum(r["signal"]=="AMENDED_VERSION_CANDIDATE" for r in record["units"]) == 3
    assert sum(r["signal"]=="AMENDMENT_DIFF" for r in record["units"]) == 4
    assert all("batch" in r for r in record["units"] + record["links"])
    text = html(record)
    assert all(key in text for key in ["Điều 174","Điều 54","27/27","28/02/2027","Trang 73"])
    assert all(token not in text for token in ["<script", "C:/", "human_verified", "https://"])
    record["units"][0]["target"] = "<img>"
    assert "<img>" not in html(record)


@pytest.mark.parametrize("attack", ["source","approval","missing","page","result","identity","hash","period"])
def test_candidate_binding(attack):
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge/evidence/source-units-003"
    source = json.loads((root/"audit.json").read_bytes())
    data = json.loads((root/"visual.json").read_bytes())
    if attack == "source":
        data["sources"]["87/2025/QH15"]["sha256"]="a"*64
    if attack == "approval":
        data["article174"]["citation_allowed"]=True
    if attack == "missing":
        data["law87"].pop()
    if attack == "page":
        data["law87"][0]["page"]=4
    if attack == "result":
        data["law87"][0]["comparison"]="DIFF_CONTENT"
    if attack == "identity":
        data["law87"][0]["source_unit_id"]=data["law87"][1]["source_unit_id"]
    if attack == "hash":
        data["article174"]["official_candidate_sha256"]="0"*64
    if attack == "period":
        data["boundary_dates"][1].reverse()
    with pytest.raises(ValueError):
        check_visual(data,source)


def test_check_previous_seal():
    assert previous_002(Path.home()/".codex/vietlaw-v3") == 206


def test_family_forms_and_history():
    from research.v3.knowledge.casebook import family_forms
    from research.v3.knowledge.batch_intake import inspect_returns
    from research.v3.knowledge.audit_report import progress_003
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    forms = family_forms(root)
    assert len(forms) == 2 and forms[0]["slot"] == "A" and forms[1]["slot"] == "B"
    assert forms[0]["items"] == forms[1]["items"]
    result = inspect_returns(forms,forms)
    assert result["assignment_count"] == 6 and result["received"] == 0
    assert result["verified"] == 0 and not result["release_eligible"]
    assert "review-003/REVIEW.html" in progress_003(root)
    assert "2.280" in progress_003(root)
