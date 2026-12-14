import os
from pathlib import Path
import subprocess
import sys
import runpy

from research.v3.knowledge import labor_history, labor_reading


def test_http_and_stream(tmp_path):
    python=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    app=Path(__file__).with_name("open_labor.py")
    subprocess.run([*python,"-B",str(app),str(tmp_path)],check=True,timeout=140)


def test_exposure_including_rejected_inputs():
    from research.v3.knowledge.open_exposure import load_registry,COPY
    from research.v3.knowledge.recovery import load_json
    from research.v3.knowledge.checkpoint_audit import previous_028
    home=Path(os.environ["VLA_K05_HOME"])
    assert previous_028(home.parent)==131
    old=load_registry(version=6)
    now=load_registry()
    assert now.application[:359]==old.application
    assert old.raw_inputs<=now.raw_inputs and old.raw_answers<=now.raw_answers
    assert all(COPY in now.flags({"question":q}) for q in labor_reading.examples())
    snapshot=load_json(home/labor_history.SNAPSHOT)
    keys={r["key"] for r in snapshot["units"]}
    for q,x in runpy.run_path(str(Path(__file__).with_name("open_labor.py")))["CASES"]:
        assert COPY in now.flags(dict(question=q))
        if x in (-1,1,2):
            proof=labor_reading.parse(q)
            assert proof.result==x and all(unit in keys for unit in proof.units)
