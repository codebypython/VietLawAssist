from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess


def test_versioned_labor_overlay():
    from research.v3.knowledge import holiday_web, labor_web
    home = Path(os.environ["VLA_K05_HOME"])
    assert labor_web.runtime(home) == home / "runtime-029" / "dist"
    assert holiday_web.runtime(home) == home / "runtime-028" / "dist"
    source = home / "runtime-029" / "source"
    assert (source / "src/context/labor-catalog.ts").read_text("utf8") == labor_web._make_catalog()
    subprocess.run(["node", "--experimental-strip-types", "--test",
                    "tests/holiday-original.test.mjs", "tests/labor-original.test.mjs"],
                   cwd=source, check=True, timeout=30)


def test_labor_readings_are_represented_in_frontend_catalog():
    from research.v3.knowledge import labor_reading, labor_web

    catalog = json.loads(labor_web._make_catalog().splitlines()[1].split(" = ", 1)[1].removesuffix(";"))
    readings = [labor_reading.parse(query) for query in labor_reading.examples()]
    assert all(proof and proof.result for proof in readings)
    assert {proof.body for proof in readings} == set(catalog)
    for proof in readings:
        bound = catalog[proof.body]
        answer = (proof.label + "\n\n" + proof.body).strip()
        assert bound["units"] == list(proof.units)
        assert bound["hashes"]["standalone:" + proof.label] == sha256(answer.encode()).hexdigest()
