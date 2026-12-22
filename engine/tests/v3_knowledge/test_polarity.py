"""Meaning and isolation checks on public examples only."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unicodedata
import pytest

from research.v3.knowledge.course_claims import parse_state, NATURE
from research.v3.knowledge.open_exposure import load_registry, COPY

file=Path(__file__).with_name("open_polarity.py")
examples=runpy.run_path(str(file))


@pytest.mark.parametrize("text,expected",examples["CASES"])
def test_truth_scope(text,expected):
    for query in [text,unicodedata.normalize("NFD",text)]:
        claim=parse_state(query)
        if expected:
            assert claim and claim.doc_id==NATURE and claim.verdict is (expected>0)
            assert claim.render([]) is None
        else:
            assert claim is None


def test_scope_does_not_strip_an_additional_subject_or_condition():
    for first,second in [("giai cấp","xã hội"),("xã hội","giai cấp")]:
        for verb in ("có","mang"):
            for term,correct in (("chỉ có tính "+first,True),
                                 ("vừa có tính "+first+" vừa mang tính "+second,False)):
                for prefix in ("Không thể nói rằng ","Không đúng khi cho rằng "):
                    q=prefix+"Nhà nước "+term
                    assert parse_state(q).verdict is correct
                    assert not parse_state(q+" trừ một vài ngoại lệ")
                    assert not parse_state(prefix+q)
            stem=f"Vì Nhà nước {verb} tính {first} nên "
            end=f"không còn có tính {second}"
            assert parse_state(stem+"Nhà nước "+end).verdict is False
            assert not parse_state(stem+"một tổ chức "+end)
            assert not parse_state(stem+"Nhà nước "+end+" nếu thiếu kinh phí")


def test_streaming_and_json(tmp_path):
    command=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*command,"-B",str(file),str(tmp_path)],check=True,timeout=110)


def test_predecessor_and_post_fix_probes_excluded():
    from research.v3.knowledge.recovery import load_json
    from research.v3.knowledge.checkpoint_audit import previous_024
    home=Path(os.environ["VLA_K05_HOME"])
    assert previous_024(home.parent)==133
    old=load_registry(version=4)
    current=load_registry()
    assert current.application[:285]==old.application
    assert old.raw_answers<=current.raw_answers and old.raw_inputs<=current.raw_inputs
    for q in [q for q,_ in examples["CASES"]]+[examples["MIX"]]:
        assert COPY in current.flags(dict(question=q))
    public=load_json(home/"evidence/theory-025/exposed.json")
    for r in public["before"]+public["checks"]:
        assert r["input_sha256"] in current.raw_inputs and r["answer_sha256"] in current.raw_answers
