"""Exercise the cloud job boundary with synthetic metadata and CPU mocks."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from VietLawAssist_Cloud_V2.training.v3 import qlora as q, registration
from VietLawAssist_Cloud_V2.training.v3 import scale_job as job
from VietLawAssist_Cloud_V2.training.v3.dry_run import synthetic_identity


@pytest.fixture
def task(tmp_path, monkeypatch):
    config = {"study_sha256": "1" * 64}
    ids = {
        arm: {
            **synthetic_identity(arm), "arm": arm, "run_id": f"scale-{arm}",
            "model_revision": q.REVISION, "seed": 3407, "config_sha256": q.digest(config),
            "data_digest": "2" * 64, "manifest_sha256": "3" * 64, "budget_receipt": "4" * 64,
        }
        for arm in ("C3", "C4")
    }
    scope = job.Scope(
        release_sha256="2" * 64, approval_sha256="3" * 64,
        registration_sha256=registration.registration_pin(ids),
        arm="C4", cohort_size=1000, attempt_id="provider-attempt-1",
    )
    lease = job.Lease(
        scope=scope, budget_sha256="4" * 64, gpu="L4", provider="modal",
        allocation_id="allocation-1", authorized_until=1020,
        allocation_stops_at=1030, quoted_cost_microusd=500, authorized_cost_microusd=600,
    )
    study = SimpleNamespace(recipe=q.Recipe("V2", 3407, "L4"))
    load = Mock(return_value=study)
    run = Mock(return_value={"completed_steps": 250})
    guard = Mock()
    clock = Mock(return_value=1000)
    cutoff = Mock(return_value=40)
    monkeypatch.setattr(job.scale_release, "load", load)
    monkeypatch.setattr(job.scale_study, "pair_config", Mock(return_value=config))
    monkeypatch.setattr(job.scale_study, "run_arm", run)
    monkeypatch.setattr(job, "ensure_disk", guard)
    monkeypatch.setattr(job.time, "time", clock)
    monkeypatch.setattr(job.time, "monotonic", cutoff)
    callback = Mock(return_value=lease)
    kwargs = dict(
        scope=scope, release=Path("release.gz"), identities=ids,
        current_lease=callback, root=tmp_path / "attempt", base=tmp_path / "base",
    )
    return SimpleNamespace(
        kwargs=kwargs, load=load, run=run, guard=guard, clock=clock, cutoff=cutoff,
        lease=lease, callback=callback, scope=scope, study=study,
    )


def test_bound_job_checks_lease_before_load_and_at_training_heartbeat(task):
    def run(**args):
        assert args["study"] is task.study
        assert args["size"] == 1000 and args["arm"] == "C4"
        assert args["root"].is_dir() and not list(args["root"].iterdir())
        assert args["authorize"](task.scope.registration_sha256, "C4")
        assert args["authorize"]("0" * 64, "C4") is False
        assert args["authorize"](task.scope.registration_sha256, "C3") is False
        return {"completed_steps": 250}

    task.run.side_effect = run
    assert job.run_frozen_arm(**task.kwargs) == {"completed_steps": 250}
    task.load.assert_called_once_with(
        task.kwargs["release"], task.scope.release_sha256, task.scope.approval_sha256
    )
    task.guard.assert_called_once_with(task.kwargs["base"], task.kwargs["root"], fetch=False)
    assert task.callback.call_count >= 3
    assert task.callback.call_args.args == (task.scope,)


@pytest.mark.parametrize(
    "changes",
    [
        {"authorized_until": 1000},
        {"allocation_stops_at": 1000},
        {"quoted_cost_microusd": 601},
        {"authorized_cost_microusd": -1},
        {"budget_sha256": "5" * 64},
        {"provider": "local"},
        {"allocation_id": ""},
    ],
)
def test_invalid_lease_stops_without_accessing_release(task, changes):
    task.callback.return_value = replace(task.lease, **changes)
    with pytest.raises(PermissionError):
        job.run_frozen_arm(**task.kwargs)
    task.load.assert_not_called()
    task.run.assert_not_called()
    assert not task.kwargs["root"].exists()


def test_plain_boolean_and_wrong_scope_are_insufficient(task):
    for observation in (True, replace(task.lease, scope=replace(task.scope, arm="C3"))):
        task.callback.return_value = observation
        with pytest.raises(PermissionError):
            job.run_frozen_arm(**task.kwargs)
    task.load.assert_not_called()
    task.run.assert_not_called()


def test_revocation_and_allocation_swap_stop_running_arm(task):
    def run(**args):
        permit = args["authorize"]
        pin = task.scope.registration_sha256
        task.callback.return_value = replace(task.lease, allocation_id="different")
        assert not permit(pin, "C4")
        task.callback.return_value = None
        assert not permit(pin, "C4")
        task.callback.return_value = task.lease
        task.cutoff.return_value = 70
        q.require_live(lambda: permit(pin, "C4"))

    task.run.side_effect = run
    with pytest.raises(PermissionError):
        job.run_frozen_arm(**task.kwargs)


def test_recipe_and_attempt_directory_are_validated(task):
    task.callback.return_value = replace(task.lease, gpu="T4")
    with pytest.raises(PermissionError, match="hardware"):
        job.run_frozen_arm(**task.kwargs)
    task.callback.return_value = task.lease
    task.kwargs["root"].mkdir()
    with pytest.raises(FileExistsError):
        job.run_frozen_arm(**task.kwargs)
    task.run.assert_not_called()


def test_scope_cannot_select_different_cohort_configuration(task, monkeypatch):
    monkeypatch.setattr(job.scale_study, "pair_config", Mock(return_value={"train": 448}))
    with pytest.raises(ValueError, match="configuration"):
        job.run_frozen_arm(**task.kwargs)
    task.run.assert_not_called()
    assert not task.kwargs["root"].exists()


def test_registration_cannot_be_rebound_to_other_release(task):
    task.kwargs["scope"] = replace(task.scope, release_sha256="e" * 64)
    with pytest.raises(ValueError, match="registration"):
        job.run_frozen_arm(**task.kwargs)
    task.callback.assert_not_called()
    task.load.assert_not_called()
