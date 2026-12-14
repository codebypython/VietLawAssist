"""An acknowledgement from App.stop alone is insufficient to close an observation."""
from types import SimpleNamespace
import json

import pytest
from research.v3.unified import stage_close as close


def receipt():
    return dict(app_id="ap-1234567890123456", workspace=close.stage.WORKSPACE, environment=close.stage.ENVIRONMENT,
                entered=True, detach=False, explicit_stop_confirmed=True, state="stopped", tasks=0,
                stopped_ms=1_800_000_100_000, expires=1_800_000_150, opened_ms=1_800_000_000_000,
                metered_at_open="0.01", metered_at_close="0.014", metered_subject_to_lag=True)


def checked(check):
    close.validate(check, receipt()["app_id"], 1_800_000_001_000, 1_800_000_030_000)


@pytest.mark.parametrize("change",[
    dict(state="ephemeral"),dict(tasks=1),dict(tasks=False),dict(app_id="ap-other"),dict(entered=False),
    dict(explicit_stop_confirmed=False),dict(workspace="main"),dict(environment="public"),dict(detach=True),
    dict(metered_at_open="NaN"),dict(metered_at_close="0"),dict(metered_at_close="16.808"),
    dict(metered_at_close="Infinity"),dict(metered_at_close=None),dict(metered_at_close=0.014),
    dict(stopped_ms=1_800_000_151_000),dict(stopped_ms=1_800_000_005_000),
    dict(opened_ms=1_800_000_101_000),dict(expires=1_800_003_000),dict(metered_subject_to_lag=False),
])
def test_reject_unconfirmed_or_outside_lease(change):
    checked(receipt())
    with pytest.raises(ValueError,match="teardown"):
        checked({**receipt(),**change})


def test_polling_records_observed_state_even_after_lost_response(tmp_path, monkeypatch):
    sample=receipt()
    monkeypatch.setattr(close.time,"time",lambda:sample["stopped_ms"]/1000)
    monkeypatch.setattr(close.time,"sleep",lambda _:None)
    record={"app_id":sample["app_id"],"description":"owned","tasks":"0","state":"stopped"}
    checks=iter([[{**record, "tasks":"1"}],[record]])
    monkeypatch.setattr(close,"inventory",lambda:next(checks))
    def lost_reply():
        raise TimeoutError("lost stop reply")
    obj=SimpleNamespace(app_id=record["app_id"], name="owned", stop=lost_reply)
    ws=SimpleNamespace(name=close.stage.WORKSPACE,
                       billing=SimpleNamespace(summary=lambda:SimpleNamespace(metered_cost="0.014")))
    close.finish(obj,ws,tmp_path,True,sample["expires"],sample["opened_ms"],"0.01")
    result=json.loads((tmp_path/"teardown.json").read_bytes())
    checked(result)
    assert result==sample


def test_inventory_requires_scoped_id_and_name(tmp_path,monkeypatch):
    sample=receipt()
    monkeypatch.setattr(close.time,"time",lambda:sample["stopped_ms"]/1000)
    monkeypatch.setattr(close.time,"sleep",lambda _:None)
    monkeypatch.setattr(close,"inventory",lambda:[dict(app_id=sample["app_id"],description="other",state="stopped",tasks="0")])
    obj=SimpleNamespace(app_id=sample["app_id"],name="owned",stop=lambda:None)
    ws=SimpleNamespace(name=close.stage.WORKSPACE,
                       billing=SimpleNamespace(summary=lambda:SimpleNamespace(metered_cost="0.02")))
    with pytest.raises(ValueError):
        close.finish(obj,ws,tmp_path,True,sample["expires"],sample["opened_ms"],"0.01")
    assert not json.loads((tmp_path/"teardown.json").read_bytes())["explicit_stop_confirmed"]
