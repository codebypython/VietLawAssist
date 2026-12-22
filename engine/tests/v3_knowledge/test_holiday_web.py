from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import subprocess


def test_versioned_original_edition():
    from research.v3.knowledge.holiday_web import _make_catalog, runtime
    home = Path(os.environ["VLA_K05_HOME"])
    assert runtime(home) == home / "runtime-028" / "dist"
    source = home / "runtime-028" / "source"
    assert (source/"src/context/holiday-catalog.ts").read_text("utf8") == _make_catalog()
    subprocess.run(["node", "--experimental-strip-types", "--test",
                    "tests/holiday-original.test.mjs"], cwd=source, check=True, timeout=30)


def test_local_proofs_are_represented_in_frontend_catalog():
    from research.v3.knowledge.course_holidays import parse
    from research.v3.knowledge.holiday_web import _make_catalog

    catalog = json.loads(_make_catalog().splitlines()[1].split(" = ", 1)[1].removesuffix(";"))
    cases = runpy.run_path(str(Path(__file__).with_name("open_holidays.py")))["CASES"]
    for query, result in cases:
        if not result:
            continue
        proof = parse(query)
        if "111.2" in proof.units:
            from research.v3.knowledge.scope_web import extended_catalog
            bound = extended_catalog()[proof.body]
        else:
            bound = catalog[proof.body]
        answer = (proof.label + "\n\n" + proof.body).strip()
        assert bound["units"] == list(proof.units)
        assert bound["hashes"]["standalone:" + proof.label] == sha256(answer.encode()).hexdigest()
