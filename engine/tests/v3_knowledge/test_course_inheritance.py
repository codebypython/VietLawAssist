"""Keep application dependencies isolated from the data environment."""
import os
from pathlib import Path
import subprocess
import sys


def test_history_anchor():
    from research.v3.knowledge.checkpoint_audit import previous_013
    assert previous_013(Path(os.environ["VLA_K05_HOME"]).parent)==62


def test_local_protocol(tmp_path):
    exe = ["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*exe,"-B","-m","pytest","-q","-p","no:cacheprovider",
                    str(Path(__file__).with_name("open_inheritance.py"))],
                   env=dict(os.environ,TMP=str(tmp_path),TEMP=str(tmp_path),TMPDIR=str(tmp_path)),
                   check=True,timeout=160)
