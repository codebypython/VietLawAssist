"""Keep source, scope and input boundaries independent of the legacy database."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unicodedata
import pytest

file=Path(__file__).with_name("open_holidays.py")
samples=runpy.run_path(str(file))
home=Path(os.environ["VLA_K05_HOME"])


@pytest.mark.parametrize("q,x",samples["CASES"])
def test_scoped_original(q,x):
    from research.v3.knowledge import course_holidays as holidays
    for raw in (q,unicodedata.normalize("NFD",q)):
        proof=holidays.parse(raw)
        assert proof is not None
        assert proof.result==x
        if x:
            assert holidays.valid(proof)
            assert not holidays.valid(__import__("dataclasses").replace(proof,result=-x))
            assert holidays.parse(raw+" và thêm một điều kiện khác").result==0


def test_units_and_calendar():
    from research.v3.knowledge.course_holidays import parse
    def proof(i):
        return parse(samples["CASES"][i][0])
    assert "112.1.đ" in proof(0).units and "112.1.d" in proof(6).units
    assert "112.1.e" in proof(10).units
    assert "111.3" in proof(1).units and "112.1" in proof(1).units
    assert "112.2" in proof(17).units and "112.3" in proof(19).units
    assert "ngày làm việc kế tiếp" in proof(1).body
    assert "Thủ tướng" in proof(5).body
    assert "11 ngày" in proof(20).body
    assert parse("Điều 112 Bộ luật Dân sự 2015 quy định gì?") is None


def test_primary_rule_is_not_a_secondary_citation():
    from research.v3.knowledge.course_holidays import parse
    original=samples["CASES"][3][0]
    assert parse(original.replace("điểm đ khoản 1","khoản 3")).result==0
    assert parse(original.replace("điểm đ khoản 1","khoản 1")).result==1
    assert parse(original.replace("điểm đ khoản 1","điểm e khoản 1")).result==0
    assert parse(original.replace("Quốc khánh 2 ngày","Quốc khánh 2 ngày trừ khi tăng ca")).result==0
    weekly=samples["CASES"][34][0]
    assert parse(weekly.replace("khoản 3 Điều 111","khoản 1 Điều 112")).result==0
    assert parse(weekly.replace("khoản 3 Điều 111","Điều 111")).result==1
    assert parse(original.replace("điểm đ","điểm ddphu")).result==0


def test_json_and_stream(tmp_path):
    command=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*command,"-B",str(file),str(tmp_path)],check=True,timeout=110)


def test_archive_and_exposure():
    from research.v3.knowledge.open_exposure import load_registry,COPY
    from research.v3.knowledge.checkpoint_audit import previous_027
    assert previous_027(home.parent)==68
    old=load_registry(version=5)
    current=load_registry(version=6)
    assert current.application[:322]==old.application and len(current.application)==359
    from research.v3.knowledge.recovery import load_json
    packet=load_json(home/"drafts/holidays-028/queue.json")
    for row in packet["items"]:
        assert COPY in current.flags(dict(question=row["question"]))
    assert old.raw_answers<=current.raw_answers and old.raw_inputs<=current.raw_inputs
    for q in [q for q,_ in samples["CASES"]]+[samples["MIX"]]:
        assert COPY in current.flags(dict(question=q))
