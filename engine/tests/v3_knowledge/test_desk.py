import json
from pathlib import Path

import pytest

from research.v3.knowledge.desk import prepare, validate_return, build_page


ROOT = Path.home() / ".codex/vietlaw-v3/03-knowledge"


def test_rv01_packet_does_not_imply_signatures_or_authority():
    data = prepare(ROOT)
    assert data["coordinator"] == data["backup_key_custodian"] == "RV01"
    assert data["legal_expert"] is None
    assert not data["cloud"] and not data["release_exception"]
    assert len(data["reviews"]) == 16 and all(not i["proof"] for i in data["reviews"])
    assert all(not i["outcome"] for i in data["reviews"])
    assert all(i["actions"]["cloud"] != "ALLOWED" for i in data["rights"])
    assert len(data["rights"]) >= 10
    assert {r["task"] for r in data["reviews"]} == {"K02", "K06", "K07"}
    html = build_page(data)
    assert "candidate-key" not in html and "review-B" not in html
    assert "localStorage" not in html and "fetch(" not in html
    assert "K02-001" in html and "AC-08" in html and "BLDS-688" in html
    assert 'type="submit"' not in html
    assert "Content-Security-Policy" in html and "blob:" not in html


def test_returns_are_untrusted_and_cannot_change_pending_permissions():
    bundle = prepare(ROOT)
    result = validate_return(bundle, bundle)
    assert result["no_approval"] and result["review_entries"] == 0
    for field in ["legal_expert", "release_exception", "cloud"]:
        with pytest.raises(ValueError):
            validate_return(bundle, dict(bundle, **{field: "extra"}))
    tamper = json.loads(json.dumps(bundle))
    tamper["reviews"][1]["digest"] = "a"*64
    with pytest.raises(ValueError):
        validate_return(bundle, tamper)
    edit = json.loads(json.dumps(bundle))
    edit["reviews"][0]["minutes"] = 5
    edit["reviews"][0]["comment"] = "Chưa đủ thông tin"
    assert validate_return(bundle, edit)["review_entries"] == 1
    edit["reviews"][0]["minutes"] = -3
    with pytest.raises(ValueError):
        validate_return(bundle, edit)
    with pytest.raises(ValueError):
        validate_return(bundle, dict(bundle, rights=bundle["rights"][:-1]))
