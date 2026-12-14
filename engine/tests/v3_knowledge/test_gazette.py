import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_queries(tmp_path):
    exe=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*exe,"-B","-m","pytest","-q","-p","no:cacheprovider",
                    str(Path(__file__).with_name("open_gazette.py"))],
                   env=dict(os.environ,TMP=str(tmp_path),TEMP=str(tmp_path),TMPDIR=str(tmp_path)),
                   check=True,timeout=130)


def test_metadata_does_not_survive_replacement(tmp_path):
    from research.v3.knowledge.gazette import card
    assert card(tmp_path) is None
    src=Path(os.environ["VLA_K05_HOME"])/"evidence/sources-017/order.json"
    dst=tmp_path/"evidence/sources-017/order.json"
    dst.parent.mkdir(parents=True)
    dst.write_bytes(src.read_bytes().replace(b"2024-12-02",b"2024-12-30"))
    assert card(tmp_path) is None


def test_history():
    from research.v3.knowledge.checkpoint_audit import previous_016, receipt_epoch
    assert previous_016(Path(os.environ["VLA_K05_HOME"]).parent)==125
    assert receipt_epoch("K06","006")=="010"
    with pytest.raises(ValueError):
        receipt_epoch("K02","006")
