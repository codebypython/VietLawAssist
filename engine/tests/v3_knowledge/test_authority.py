from pathlib import Path
import os
import subprocess
import sys

import pytest


def test_live_protocol(tmp_path):
    exe = ["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*exe,"-B","-m","pytest","-q","-p","no:cacheprovider",
                   str(Path(__file__).with_name("open_distinctions.py"))],
                   env=dict(os.environ,TMP=str(tmp_path),TEMP=str(tmp_path),TMPDIR=str(tmp_path)),
                   check=True,timeout=145)


def test_priority():
    from research.v3.knowledge.authority import civil_check
    result=civil_check(Path(os.environ["VLA_K05_HOME"]))
    assert len(result["rows"])==10 and result["changed"]==13
    assert all(not row["citation_allowed"] and not row["human_verified"] for row in result["rows"])
    assert all(row["controls"]+row["differences"]==len(row["units"]) for row in result["rows"])
    assert all(row["alignment"]=="DIFF_TONE_PLACEMENT_ONLY" for row in result["rows"])
    assert not result["release_eligible"]


def test_no_verdict_for_unreadable_version():
    from research.v3.knowledge.authority import compare_body
    from hashlib import sha256
    h=lambda x:sha256(x.encode()).hexdigest()
    left="1. Phải báo cho toà án.\n2. Trong 2 ngày."
    right=left.replace("toà","tòa")
    pin=h(right.replace("\n"," "))
    assert compare_body(left,right,pin)["kind"]=="TONE"
    for text in (right.replace("2 ngày","5 ngày"),right.replace("Phải","Không phải"),
                 right.replace("1.","3."),right.replace("toà","tòa")+"\n3. Thêm."):
        with pytest.raises(ValueError):
            compare_body(text,right,pin)
    with pytest.raises(ValueError):
        compare_body(left,right,h(left))


def test_history():
    from research.v3.knowledge.checkpoint_audit import previous_015
    assert previous_015(Path(os.environ["VLA_K05_HOME"]).parent)==107
