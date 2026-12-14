"""Owner 03 publication cards must survive real chat requests without authorizing law."""
import os
from pathlib import Path
import subprocess
import sys
import pytest


def test_api(tmp_path):
    exe=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*exe,"-B","-m","pytest","-q","-p","no:cacheprovider",
                    str(Path(__file__).with_name("open_publication_cards.py"))],
                   env=dict(os.environ,TMP=str(tmp_path),TEMP=str(tmp_path),TMPDIR=str(tmp_path)),
                   check=True,timeout=130)


def test_asset_binding(tmp_path):
    from research.v3.knowledge import evidence_web
    dist=tmp_path/"dist"
    (dist/"assets").mkdir(parents=True)
    (dist/"index.html").write_bytes(b"example")
    (dist/"assets/a.js").write_bytes(b"verified")
    pin=evidence_web.inventory(dist)
    assert evidence_web.verify_dist(dist,pin)==2
    for key in ("index.html","assets/a.js"):
        original=(dist/key).read_bytes()
        (dist/key).write_bytes(original+b"-modified")
        with pytest.raises(ValueError):
            evidence_web.verify_dist(dist,pin)
        (dist/key).write_bytes(original)
    (dist/"a.txt").write_bytes(b"additional")
    with pytest.raises(ValueError):
        evidence_web.verify_dist(dist,pin)


def test_history():
    from research.v3.knowledge.checkpoint_audit import previous_017
    assert previous_017(Path(os.environ["VLA_K05_HOME"]).parent)==111


def test_local_overlay():
    from research.v3.knowledge import evidence_web
    from research.v3.knowledge.recovery import check_files, load_json
    home=Path(os.environ["VLA_K05_HOME"])
    manifest=load_json(home/"evidence/evidence-018/frontend.json")
    assert manifest["fingerprint"]==evidence_web.DIST_PIN
    check_files(home.parent,manifest["files"])
    folder=evidence_web.runtime(home)
    assert folder==home/"runtime-018/dist"
    assert evidence_web.verify_dist(folder,manifest["dist"])==152
    source=home/"runtime-018/source/src/context/publication.ts"
    assert source.read_text("utf8")==evidence_web._catalog(home)
