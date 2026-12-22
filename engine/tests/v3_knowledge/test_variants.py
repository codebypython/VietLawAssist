"""End-to-end open questions with SSE and ordinary responses."""
import os
from pathlib import Path
import subprocess
import sys


def test_variants(tmp_path):
    exe=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*exe,"-B","-m","pytest","-q","-p","no:cacheprovider",
                    str(Path(__file__).with_name("open_variants.py"))],
                   env=dict(os.environ,TMP=str(tmp_path),TEMP=str(tmp_path),TMPDIR=str(tmp_path)),
                   check=True,timeout=130)


def test_history():
    from research.v3.knowledge.checkpoint_audit import previous_018
    assert previous_018(Path(os.environ["VLA_K05_HOME"]).parent)==132
