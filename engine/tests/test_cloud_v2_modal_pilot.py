import json
import pytest
from VietLawAssist_Cloud_V2.deploy.modal_pilot import verify_release, load_guests, deadline


def test_wrong_stage_or_privacy_leak_rejected(tmp_path):
    (tmp_path / "webroot").mkdir()
    (tmp_path / "webroot" / "extra.txt").write_text("test")
    with pytest.raises(ValueError):
        verify_release(tmp_path)


def test_four_distinct_high_entropy_access_codes_only(tmp_path):
    import secrets
    values = [{"name":f"pilot{i}", "code":secrets.token_urlsafe(24)} for i in range(1,5)]
    path=tmp_path / "pilot-accounts.json"
    path.write_text(json.dumps(values))
    hashes=load_guests(tmp_path)
    assert len(json.loads(hashes))==4 and all(item["code"] not in hashes for item in values)
    values[2]["code"]=values[0]["code"]
    path.write_text(json.dumps(values))
    with pytest.raises(ValueError):
        load_guests(tmp_path)
    path.write_text(json.dumps(values[:2]))
    with pytest.raises(ValueError):
        load_guests(tmp_path)


def test_only_an_explicit_on_demand_setting_removes_the_cutoff():
    assert deadline("on_demand") == "on_demand"
    for invalid in ("", "0", "none", "forever", " on_demand"):
        with pytest.raises(ValueError):
            deadline(invalid)


def test_numeric_deadline_is_still_bounded():
    import time
    now=int(time.time())
    assert deadline(str(now+300)) == now+300
    for end in (now-1,now+18100):
        with pytest.raises(ValueError):
            deadline(str(end))


def test_only_approved_expanded_stage_is_allowed():
    from VietLawAssist_Cloud_V2.deploy.modal_pilot import BUNDLE
    assert BUNDLE == "7bb66f1b939430db6a81dbdb662ba8e1204eb56d20e00a1052425a11b5059b32"
