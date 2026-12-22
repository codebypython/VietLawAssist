"""Public diagnostic, no student sessions."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
from types import SimpleNamespace
import unicodedata

import pytest

from research.v3.knowledge.course_claims import parse_state, NATURE, FUNCTIONS

cases=runpy.run_path(str(Path(__file__).with_name("open_meaning.py")))
CASES=cases["CASES"]


@pytest.mark.parametrize("query,expected",CASES)
def test_scope_and_polarity(query,expected):
    for q in (query,unicodedata.normalize("NFD",query)):
        result=parse_state(q)
        if not expected:
            assert result is None
            continue
        assert result and result.verdict is (expected>0)
        assert result.doc_id==(NATURE if abs(expected)==1 else FUNCTIONS)
        doc=SimpleNamespace(doc_id=result.doc_id,is_active=True,doc_type="textbook",
                            chapter_number=1,content="nguồn bị thay đổi")
        assert result.render([doc]) is None
        assert result.render([doc,doc]) is None


def test_live_routes(tmp_path):
    cmd=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*cmd,"-B",str(Path(__file__).with_name("open_meaning.py")),
                    str(tmp_path)],check=True,timeout=90)


@pytest.mark.parametrize("module,index,needle",[
    ("inheritance",21,"thành phần di sản"),
    ("inheritance",23,"hình thức từ chối"),
    ("variants",29,"phạm vi người được hưởng"),
    ("variants",31,"toàn bộ quy định"),
    ("variants",32,"ngoại lệ"),
    ("variants",34,"lý luận"),
])
def test_conflicts_explain_what_to_recheck(module,index,needle):
    from research.v3.knowledge.citation_lookup import inspect_reference
    from research.v3.knowledge.open_exposure import literals
    raw=Path(__file__).with_name("open_"+module+".py").read_bytes()
    questions=literals(raw,"QUESTIONS")
    if module=="variants":
        questions+=literals(raw,"EXTRA",first=True)
    query=questions[index]
    ref=inspect_reference(query)
    assert ref.reason=="CONFLICT" and needle in ref.message()
    assert "Điều " not in ref.message() and "ĐÚNG." not in ref.message() and "SAI." not in ref.message()


def test_versioned_exclusions():
    from research.v3.knowledge.open_exposure import load_registry, COPY
    from research.v3.knowledge.checkpoint_audit import previous_021
    import json
    home=Path(os.environ["VLA_K05_HOME"])
    assert previous_021(home.parent)==77
    current=load_registry()
    old=load_registry(version=1)
    assert current.application[:163]==old.application
    assert old.raw_inputs<=current.raw_inputs and old.raw_answers<=current.raw_answers
    for query in [q for q,_ in CASES]+[cases["MIX"]]:
        assert COPY in current.flags(dict(question=query))
    evidence=json.loads((home/"evidence/meaning-022/exposed.json").read_text("utf8"))
    for row in evidence["prior"]+evidence["checks"]+evidence["before"]:
        assert row["input_sha256"] in current.raw_inputs
        if row["status"]==200:
            assert row["answer_sha256"] in current.raw_answers
    with pytest.raises(ValueError):
        load_registry(version=0)
