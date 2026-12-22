import unittest
from unittest.mock import Mock, patch
from pathlib import Path
import tempfile
import time
from research.v3.unified.modal_t4 import controller as ctl
from research.v3.unified.modal_t4 import launch

class TestLaunch(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)
        self.tag='a'*32
        self.job=ctl.make_job('vla-modal-20261214200001','C4','probe',2700,self.tag,int(time.time()))
        self.close=self.path/'close.json'
        self.prereq=self.path/'collection.json'
        self.bundle = self.path / "frozen.zip"
        self.lock = self.path / "wheels.txt"
        self.bundle.write_bytes(b"fixture")
        self.lock.write_bytes(b"fixture")
        bundle_pin = patch.object(ctl, "BUNDLE_PIN", ctl.file_sha(self.bundle))
        lock_pin = patch.object(ctl, "LOCK_PIN", ctl.file_sha(self.lock))
        for item in (bundle_pin, lock_pin):
            item.start()
            self.addCleanup(item.stop)
        sha = ctl.save(self.close, dict(stop_confirmed=True, workspace=ctl.WORKSPACE,
                                        environment=ctl.ENVIRONMENT, tasks=0, failure=None))
        self.report=dict(arm='Oracle',cases=80,oracle_diagnostic_only=True,simulation=False,
                         modal={'close.json':sha})
        self.pin=ctl.save(self.prereq,self.report)
    def test_gate_matches_live_only(self):
        ctl.verify_gates(self.job, self.prereq, self.pin, bundle=self.bundle, wheel_lock=self.lock)
        for key,value in [('cases',79),('arm','C1'),('simulation',True),('oracle_diagnostic_only',False)]:
            wrong=self.path/(key+'.json')
            pin=ctl.save(wrong,dict(self.report,**{key:value}))
            with self.assertRaises(ValueError):
                ctl.verify_gates(self.job, wrong, pin, bundle=self.bundle, wheel_lock=self.lock)
        self.close.write_bytes(b'{}')
        with self.assertRaises(ValueError):
            ctl.verify_gates(self.job, self.prereq, self.pin, bundle=self.bundle, wheel_lock=self.lock)
    def test_only_stop_matching(self):
        app=Mock()
        app.name='vla-train-'+self.tag
        app.app_id='ap-123'
        row=dict(description=app.name,app_id=app.app_id,tasks=1,state='ephemeral')
        with patch.object(ctl.modal_p18,'list_research_apps',side_effect=[[row],[dict(row,tasks=0,state='stopped')]]),\
            patch.object(time,'sleep'):
            closed=launch.stop(app,app.app_id,self.tag)
        self.assertEqual(closed['tasks'],0)
        app.stop.assert_called_once()
        with self.assertRaises(ValueError):
            launch.stop(app,'ap-notthisapp',self.tag)
        with self.assertRaises(ValueError):
            launch.stop(app,app.app_id,'b'*32)
        app.stop.assert_called_once()
    def test_failed_provider_and_other_app_guard(self):
        app=Mock()
        app.name='vla-train-'+self.tag
        app.app_id='ap-123'
        wrong=dict(description=app.name,app_id='ap-other',tasks=1,state='ephemeral')
        with patch.object(ctl.modal_p18,'list_research_apps',return_value=[wrong]),patch.object(time,'sleep'):
            with self.assertRaises(RuntimeError):
                launch.stop(app,app.app_id,self.tag)
        app.stop.assert_not_called()
    def test_prepare_and_runner_job_agree(self):
        from research.v3.unified.modal_t4.modal_train import read_job
        with patch.object(ctl, "BUNDLE_PIN", "013900428bdf2b0205b7f4ca2b9f6ac48ca6981c63f0e19d643317341c6484a1"), \
                patch.object(ctl, "LOCK_PIN", "7f3490763e65f4a829e0956a193a7a5fb45f97b15e8e16bf5b7d699d9a765fc6"):
            for arm, phase, duration in (("C4", "probe", 2700), ("C3", "train", 5900), ("C4", "train", 7800)):
                job = ctl.make_job(self.job["run_id"], arm, phase, duration, self.tag, int(time.time()))
                path = self.path / f"{arm}-{phase}.json"
                pin = ctl.save(path, job)
                self.assertEqual(read_job(path, pin), (job, pin))


def test_launch_reads_back_and_can_retrieve_same_closed_app(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from decimal import Decimal
    from types import SimpleNamespace
    import sys

    run_id = "vla-modal-20261214205641"
    owner = "abcd" * 8
    app_id = "ap-0123456789abcde"
    volume_id = "vo-0123456789abcde"
    task_id = "ta-0123456789abcde"
    path = tmp_path / "v2-lock.txt"
    path.write_bytes(b"wheel lock")
    output = tmp_path / "runs"
    output.mkdir()
    monkeypatch.setenv("MODAL_PROFILE", ctl.WORKSPACE)
    monkeypatch.setenv("MODAL_ENVIRONMENT", ctl.ENVIRONMENT)
    monkeypatch.setattr(launch.time, "time", lambda: 1770004000)
    monkeypatch.setattr(launch.uuid, "uuid4", lambda: SimpleNamespace(hex=owner))
    monkeypatch.setattr(launch.subprocess, "check_output", lambda *args, **kwargs: "a" * 40)
    monkeypatch.setattr(ctl, "verify_gates", Mock())
    store = {}
    order = []

    def spawn(raw, job_pin, runner_pin, mirror_pin, expected_app):
        order.append("spawn")
        job = launch.ctl.json.loads(raw)
        assert job_pin == ctl.digest(raw)
        assert runner_pin == ctl.RUNNER_PIN
        assert mirror_pin == ctl.file_sha(ctl.ROOT / "checkpoint_mirror.py")
        assert expected_app == app_id
        artifact = dict(job_sha256=job_pin, provider="modal", owner_tag=owner,
                        started_unix=1770004001, finished_unix=1770004010)
        raw_artifact = ctl.canonical_json(artifact)
        store[f"{owner}/{task_id}/{run_id}/C3-train/run-receipt.json"] = raw_artifact
        reply = dict(job_sha256=job_pin, app_id=app_id, runner_sha256=runner_pin, success=True,
                     owner_tag=owner, task_id=task_id, files={"run-receipt.json": ctl.digest(raw_artifact)})
        attempt = dict(job_sha256=job_pin, owner_tag=owner, app_id=app_id, task_id=task_id,
                       runner_sha256=runner_pin, component_pins=ctl.component_pins(), started_unix=job["issued_unix"])
        reply.update(attempt, attempts=[attempt], output_task=task_id, initial_start_unix=job["issued_unix"],
                     finished_unix=job["issued_unix"]+10, exit_code=0)
        assert job["arm"] == "C3"
        from research.v3.unified.modal_t4.task_process import pointer
        store[f"{owner}/finished.json"] = ctl.json.dumps(reply, sort_keys=True).encode()
        return SimpleNamespace(object_id="fc-0123456789abcde", get=lambda **options: pointer(reply))

    def app_run(**settings):
        assert settings == {"detach": True, "environment_name": ctl.ENVIRONMENT}
        order.append("app")
        return nullcontext()

    app = SimpleNamespace(app_id=app_id, name=f"vla-train-{owner}", run=app_run)
    stopped = dict(app_id=app_id, description=app.name, state="stopped", tasks=0)

    def close(*args):
        assert args == (app, app_id, owner)
        order.append("stop")
        return stopped

    def funds(wallet, *, phase, job, reserved, **settings):
        order.append(phase)
        assert wallet == path and job["arm"] == "C3" and reserved == Decimal(".23")
        if phase == "after":
            assert settings["app_id"] == app_id and settings["app_name"] == app.name
        return dict(status="admitted" if phase == "before" else "closed",
                    workspace=ctl.WORKSPACE, environment=ctl.ENVIRONMENT, purpose="train",
                    app=stopped if phase == "after" else None, observed_unix=1770004012,
                    budget=dict(billed_cost_usd="0", metered_cost_usd="2.00"))

    volume = SimpleNamespace(object_id=volume_id, hydrate=Mock(), read_file=lambda key: [store[key]],
                             read_file_into_fileobj=lambda key, stream: stream.write(store[key]))
    modal = SimpleNamespace(__version__="1.7.0", enable_output=nullcontext,
                            Volume=SimpleNamespace(from_name=Mock(return_value=volume)))
    monkeypatch.setitem(sys.modules, "modal", modal)
    monkeypatch.setattr(ctl, "resources", lambda *args, **kw: (app, SimpleNamespace(spawn=spawn), volume))
    monkeypatch.setattr(launch, "stop", close)
    monkeypatch.setattr(launch, "charge", funds)
    launch.main(["launch", "--run-id", run_id, "--arm", "C3", "--phase", "train", "--seconds", "5700",
                 "--pin", "b" * 64, "--prerequisite", str(path), "--bundle", str(path), "--wheel-lock", str(path),
                 "--output-root", str(output), "--wallet", str(path), "--reserved-usd", ".23"])
    assert order == ["before", "app", "spawn", "stop", "after"]
    target = output / run_id / "C3-train"
    assert ctl.read(target / "envelope.json")["finished_sha256"] == ctl.digest(store[f"{owner}/finished.json"])
    assert {entry.name for entry in target.iterdir()} == {
        "envelope.json",
        "before.json", "local.json", "job.json", "app.json", "call.json", "rpc.json", "stopped.json", "after.json",
        "result", "readback.json",
    }
    receipt = target / "readback.json"
    original = receipt.read_bytes()
    assert ctl.read(receipt)["provider_state"] == "stopped"
    launch.main(["retrieve", "--target", str(target)])
    assert receipt.read_bytes() == original
    assert order == ["before", "app", "spawn", "stop", "after"]


def test_validate_requires_no_modal_client_or_output_mutation(tmp_path, monkeypatch, capsys):
    import sys

    monkeypatch.setitem(sys.modules, "modal", None)
    gate = Mock()
    monkeypatch.setattr(ctl, "verify_gates", gate)
    run_id = "vla-modal-20261214205641"
    folder = str(tmp_path)
    launch.main(["validate", "--run-id", run_id, "--phase", "train", "--arm", "C4", "--seconds", "7200",
                 "--pin", "b" * 64, "--prerequisite", folder, "--bundle", folder,
                 "--wheel-lock", folder, "--output-root", folder])
    gate.assert_called_once()
    assert run_id in capsys.readouterr().out
    assert not list(tmp_path.iterdir())
