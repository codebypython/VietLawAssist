import os
from pathlib import Path
import json
from hashlib import sha256


def test_cards():
    from research.v3.knowledge import scope_web, labor_web, labor_history
    home = Path(os.environ["VLA_K05_HOME"])
    old = json.loads(labor_web._make_catalog().splitlines()[1].split(" = ", 1)[1][:-1])
    extended = scope_web.extended_catalog()
    assert len(extended) == len(old) + 2 and all(extended[k] == v for k, v in old.items())
    for body in extended.keys() - old.keys():
        card = extended[body]
        assert "111.2" in card["units"] or "98.2" in card["units"]
        assert all(u in {r["key"] for r in json.loads((home / labor_history.SNAPSHOT).read_bytes())["units"]}
                   for u in card["units"])
        label = "SAI." if "111.2" in card["units"] else ""
        text = (label + "\n\n" + body).strip()
        assert card["hashes"]["standalone:" + label] == sha256(text.encode()).hexdigest()
    dist = scope_web.runtime(home)
    assert dist.name == "dist"
    assert (dist.parent / "source/src/context/labor-catalog.ts").read_text("utf8") == scope_web.catalog_source()


def test_archive():
    from research.v3.knowledge import open_exposure as oe, checkpoint_audit as audit
    home = Path(os.environ["VLA_K05_HOME"])
    assert audit.previous_029(home.parent) == 141
    old, new = oe.load_registry(version=7), oe.load_registry()
    assert len(old.application) == 438 and new.application[:438] == old.application
    assert len(new.application) == 495 and old.raw_answers <= new.raw_answers
    assert old.raw_inputs <= new.raw_inputs
    for q in new.application[438:]:
        assert oe.COPY in new.flags({"question": q})
