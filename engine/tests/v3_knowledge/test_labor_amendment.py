"""Pinned subdivisions, including a shared HTML ID and a document number conflict."""
from datetime import date
from pathlib import Path
import os
import pytest
from research.v3.knowledge import labor_amendment as changes

def test_editions():
    evidence=changes.check(Path(os.environ["VLA_K05_HOME"]))
    assert evidence["direct"]==["112.1.g","112.1.h","112.3","143.3"]
    assert evidence["cross_references"]==["98.1.c","111.3"]
    assert evidence["reference_number_conflict"]["auto_resolved"] is False
    assert evidence["article_139_effect_confirmed"] is False
    assert set(evidence["consolidated"])=={"98","111","112","220"}
    g,h=evidence["units"]["1.8.a.g"],evidence["units"]["1.8.a.h"]
    assert g["id"]==h["id"]
    assert g["ordinal"]+1==h["ordinal"] and g["sha256"]!=h["sha256"]
    assert len(set((p["ordinal"],p["sha256"]) for p in evidence["units"].values()))==len(evidence["units"])


@pytest.mark.parametrize("when,route",[
 (None,"DATE_REQUIRED"),(date(2020,12,31),"BEFORE_2019_CODE"),
 (date(2021,1,1),"REVIEW_ORIGINAL_AND_PRIOR_CHANGES"),
 (date(2027,2,28),"REVIEW_ORIGINAL_AND_PRIOR_CHANGES"),
 (date(2027,3,1),"REVIEW_52_AND_OTHER_CHANGES"),
 (date(2027,3,2),"REVIEW_52_AND_OTHER_CHANGES")])
def test_change_window(when,route):
    for unit in ["112.1.g","98.1.c","143.3","111.3","220.1","112.2","112.3"]:
        row=changes.route(when,unit)
        assert row["action"]==route and row["event"]==(when.isoformat() if when else None)
        assert row["requires_52"]==(route=="REVIEW_52_AND_OTHER_CHANGES" and unit not in {"220.1","112.2"})
        assert not row["citation_allowed"] and not row["release_eligible"]
        assert row["valid_until_exclusive"] is None


def test_invalid_date_or_unit():
    with pytest.raises(ValueError):
        changes.route("01/03/2027","112.1.g")
    with pytest.raises(ValueError):
        changes.route(date(2027,3,1),"112.1.z")
