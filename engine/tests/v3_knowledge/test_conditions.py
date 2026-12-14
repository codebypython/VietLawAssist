"""CPU checks on independent public development propositions and strict source binding."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unicodedata

import pytest

from research.v3.knowledge.course_inheritance import recognize

F=Path(__file__).with_name("open_conditions.py")
CASES=runpy.run_path(str(F))["CASES"]


@pytest.mark.parametrize("q,x",CASES)
def test_narrow_proof(q,x):
    for query in (q,unicodedata.normalize("NFD",q)):
        proof=recognize(query)
        if x:
            assert proof and proof.verdict is (x>0) and proof.article==abs(x)
        else:
            assert not proof


def test_edge_routes(tmp_path):
    cmd=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*cmd,"-B",str(F),str(tmp_path)],check=True,timeout=120)


def test_article_644_full_credit_and_fraction_comparisons():
    from fractions import Fraction
    from research.v3.knowledge.inheritance_conditions import top_up
    from research.v3.knowledge.oracle import exercises,candidate_key
    for d in range(1,16):
        for n in range(2*d+1):
            for paid in (max(0,2*d-3*n),max(0,2*d-3*n)+1):
                text=(f"nguoi du dieu kien huong phan di san bat buoc da duoc huong {n} phan {d} "
                      f"suat theo phap luat thi can bu them {paid} phan {3*d} suat")
                verdict=top_up(text)
                assert verdict.article==644 and verdict.clause==1
                assert verdict.verdict is (paid==max(0,2*d-3*n))
    # Authored open K02 partial-will arithmetic, cross-checked against fractional shares.
    proof=candidate_key()[exercises()[0]["id"]]
    unit=Fraction(proof["statutory_share"])
    got=Fraction(proof["intestate"]["cha"])/unit
    expected=Fraction(proof["top_up"]["cha"])/unit
    assert unit==Fraction(893,4) and unit*expected==Fraction(1057,12)
    known=(f"nguoi du dieu kien huong phan di san bat buoc da duoc huong {got.numerator} phan "
           f"{got.denominator} suat theo phap luat thi can bu them ")
    assert top_up(known+f"{expected.numerator} phan {expected.denominator} suat").verdict
    assert not top_up(known+"2 phan 3 suat").verdict
    assert not top_up(known+"1 phan 0 suat")
    assert not top_up(known+"0 phan 01 suat")
    assert not top_up(known+"1 phan 2 suat tru khi tu choi")
    assert not top_up(known+"1 phan 2 di san")


def test_reverse_identity_cannot_pass_when_sum_is_preserved():
    from copy import deepcopy
    from fractions import Fraction
    from research.v3.knowledge.oracle import exercises,candidate_key,verify
    for case in exercises():
        original=candidate_key()[case["id"]]
        if original["decision"]!="allocate":
            continue
        for a,v in original["final"].items():
            for b,w in original["final"].items():
                if v==w:
                    continue
                bad=deepcopy(original)
                bad["final"].update({a:w,b:v})
                assert sum(map(Fraction,bad["final"].values()))==Fraction(original["net"])
                assert "RECIPIENT_MISMATCH" in verify(case,bad)


def test_exclusion_history_and_current():
    from research.v3.knowledge.open_exposure import load_registry, COPY
    from research.v3.knowledge.checkpoint_audit import previous_023
    from research.v3.knowledge.recovery import load_json
    home=Path(os.environ["VLA_K05_HOME"])
    assert previous_023(home.parent)==85
    latest=load_registry()
    old=load_registry(version=2)
    assert latest.application[:210]==old.application
    assert old.raw_inputs<=latest.raw_inputs and old.raw_answers<=latest.raw_answers
    for q in [q for q,_ in CASES]+[runpy.run_path(str(F))["MIX"]]:
        assert COPY in latest.flags(dict(prompt=q))
    record=load_json(home/"evidence/inheritance-024/exposed.json")
    for row in record["prior"]+record["checks"]+record["before"]:
        assert row["input_sha256"] in latest.raw_inputs
        assert row["answer_sha256"] in latest.raw_answers
    earlier=load_registry(version=3)
    assert latest.application[:279]==earlier.application
    assert earlier.raw_inputs<=latest.raw_inputs and earlier.raw_answers<=latest.raw_answers
    for q,_ in runpy.run_path(str(F.with_name("open_locators.py")))["CASES"]:
        assert COPY in latest.flags(dict(question=q))
    revised=load_json(home/"evidence/inheritance-024/bound.json")
    for row in revised["prior"]+revised["checks"]+revised["before"]:
        assert row["input_sha256"] in latest.raw_inputs
        assert row["answer_sha256"] in latest.raw_answers
    assert latest.application[:359]==load_registry(version=6).application
    assert load_registry(version=7).identity==latest.identity
    for version in ("3",8,0,True,4.0):
        with pytest.raises(ValueError):
            load_registry(version=version)


@pytest.mark.parametrize("q,article",runpy.run_path(str(F.with_name("open_locators.py")))["CASES"])
def test_location_words_are_not_point_labels(q,article):
    from research.v3.knowledge.citation_lookup import inspect_reference
    problem=inspect_reference(q)
    if article:
        assert problem is None
        result=recognize(q)
        assert result.article==611 and result.clause==2 and not result.point
        assert result.verdict==(article>0)
    else:
        assert problem and problem.reason in {"BAD_REFERENCE","CONFLICT","UNSUPPORTED"}


def test_inheritance_unresolved_never_swallows_allocation():
    from research.v3.knowledge.course_inheritance import unresolved
    assert not unresolved("Ông A có 300 triệu đồng và một con đã thành niên không có khả năng lao động. Hãy chia thừa kế.", "AUTO")
    assert unresolved("Con đã thành niên bị bệnh nên chắc chắn không có khả năng lao động. Đúng không?", "AUTO")
