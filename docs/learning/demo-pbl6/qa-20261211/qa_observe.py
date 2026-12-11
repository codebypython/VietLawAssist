import os
from pathlib import Path
import subprocess
import time
import pytest

ROOT = Path(os.environ["PBL6_QA_EVIDENCE"])
EDGE = Path(os.environ["PBL6_QA_EDGE"])

@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    if item.name != "test_headless_browser_cdp_desktop_tablet_mobile_and_drawers":
        return (yield)
    original = subprocess.Popen
    picker = item.module._find_headless_chromium_binary

    def observed(args, *more, **options):
        kind = None
        if isinstance(args, list):
            if args[1:4] == ["-m", "uvicorn", "engine.app.main:app"]:
                kind = "uvicorn"
            elif Path(args[0]) == EDGE and "--headless=new" in args:
                kind = "edge"
        if not kind:
            return original(args, *more, **options)
        log = ROOT / f"enterprise-{kind}-child.log"
        with log.open("ab") as output:
            output.write(f"started={time.time()} cwd={options.get('cwd')} argv={args}\n".encode("utf-8"))
            output.flush()
            options.update(stdout=output, stderr=output)
            child = original(args, *more, **options)
            output.write(f"pid={child.pid}\n".encode())
        return child

    try:
        item.module._find_headless_chromium_binary = lambda: EDGE
        subprocess.Popen = observed
        return (yield)
    finally:
        subprocess.Popen = original
        item.module._find_headless_chromium_binary = picker
