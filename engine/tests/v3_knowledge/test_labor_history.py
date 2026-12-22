"""Labour code original, cross-checks only. No legal approval implied."""
from datetime import date
from pathlib import Path
import os

import pytest

from research.v3.knowledge import labor_history as history
from research.v3.knowledge.recovery import load_json

HOME=Path(os.environ["VLA_K05_HOME"])


def test_pinned_snapshot():
    assert history.verified(HOME)
    snapshot=load_json(HOME/history.SNAPSHOT)
    refs={r["key"]:r for r in snapshot["units"]}
    assert len(snapshot["articles"])==21
    assert {"98.1.c","98.2","98.3","98.4","111.2","111.3","112.1.đ","112.1.d",
            "220.1","220.1+2","220.2","220.3"}<=set(refs)
    assert refs["112.1.đ"]["sha256"]!=refs["112.1.d"]["sha256"]
    assert refs["220.1+2"]["html_id"] is None
    assert refs["220.1+2"]["ordinal"]==refs["220.1"]["ordinal"]+1
    assert refs["36.1.b+2"]["locator"]=="36.1.b"
    assert refs["169.2+2"]["locator"]=="169.2"
    assert refs["98.1.c"]["line_status"]=="MATCH"
    assert all(refs[key]["line_status"]=="NO_SEED_LINE" for key in ["98.2","98.3","98.4","204.6"])
    assert refs["112.1.đ"]["line_status"]=="LABEL_DRIFT"
    assert refs["112.1.e"]["line_status"]=="DUPLICATE_LABEL"
    assert refs["111.3"]["line_status"]=="OUTSIDE_SEED"
    assert all(a["citation_allowed"] is False for a in snapshot["articles"])
    assert not any(snapshot["permissions"].values())


def test_missing_changed_snapshot(tmp_path):
    assert not history.verified(tmp_path)
    forged=tmp_path/history.SNAPSHOT
    forged.parent.mkdir(parents=True)
    forged.write_bytes((HOME/history.SNAPSHOT).read_bytes().replace(b'"98.2"',b'"98.4"'))
    assert not history.verified(tmp_path)


@pytest.mark.parametrize("day,expected",[
    (None,"DATE_REQUIRED"),(date(2020,12,31),"BEFORE_2019_CODE"),
    (date(2021,1,1),"REVIEW_EDITION"),(date(2021,1,2),"REVIEW_EDITION"),
    (date(2027,2,28),"REVIEW_EDITION"),(date(2027,3,1),"REVIEW_EDITION"),
    (date(2027,3,2),"REVIEW_EDITION")])
def test_edition_before_answer(day,expected):
    check=history.review(day,scope="employee",prior_agreement=False)
    assert check["status"]==expected
    assert check["citation_allowed"] is False and check["valid_until_exclusive"] is None


def test_explicit_transitions():
    effective=date(2021,1,1)
    assert "220.2" in history.review(effective,scope="employee",prior_agreement=True)["checks"]
    assert "220.3" in history.review(effective,scope="other",prior_agreement=None)["checks"]
    with pytest.raises(ValueError):
        history.review("2021-01-01",scope="employee",prior_agreement=False)
    with pytest.raises(ValueError):
        history.review(effective,scope="employee",prior_agreement=0)


@pytest.mark.parametrize("paragraphs",[
    [("prov-clause","2. orphan")],
    [("prov-item","a) orphan")],
    [("prov-clause","1. intro"),("prov-item","a) point"),("prov-item","a) repeat")],
    [("prov-clause","1. intro"),("prov-item","d) missing")],
    [("prov-item","1. mislabeled")],
    [("prov-content","1. hidden")],
])
def test_invalid_sequence(paragraphs):
    with pytest.raises(ValueError):
        history.label_rows(98,paragraphs)
