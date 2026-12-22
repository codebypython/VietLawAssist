"""The scale-down sweep uses offline SDK doubles and synthetic worker journals."""
import asyncio
from types import SimpleNamespace

import pytest

from research.v3.unified import stage_retention as retention
from research.v3.unified.stage_load import Admission, Boot


APP = "ap-0123456789abcdef"
TASK = "ta-0123456789abcdef"
SECOND_TASK = "ta-1123456789abcdef"
PROC = "c" * 32
SECOND_PROC = "e" * 32
BASE = 1_810_000_000_000
PIN = "b" * 64


def request(index):
    return f"01234567-0123-4123-8123-{index:012d}"


def trial(window, *, slow=False):
    starts = [BASE]
    ends = [BASE + (95_000 if slow else 8500)]
    for delay in retention.GAPS[1:]:
        starts.append(ends[-1] + delay * 1000)
        ends.append(starts[-1] + 5000)
    split = 4
    boots = [
        Boot(task_id=TASK, process_id=PROC, task_started_ms=starts[0] + 100,
             started_ms=starts[0] + 200, ready_ms=starts[0] + 1000, stopped_ms=ends[split - 1] + 500),
        Boot(task_id=SECOND_TASK, process_id=SECOND_PROC, task_started_ms=starts[split] + 100,
             started_ms=starts[split] + 200, ready_ms=starts[split] + 1000, stopped_ms=ends[-1] + window * 1000),
    ]
    samples = [retention.Sample(
        request_id=request(i), started_ms=opened, ended_ms=closed,
        elapsed_ms=closed - opened, finish="stop",
    ) for i, (opened, closed) in enumerate(zip(starts, ends))]
    admissions = [Admission(request_id=row.request_id, process_id=PROC if i < split else SECOND_PROC,
                            admitted_ms=max(row.started_ms + 100, boots[i >= split].ready_ms))
                  for i, row in enumerate(samples)]
    return retention.Trial(
        schema="vietlaw-stage-retention-v1", window=window, samples=samples, admissions=admissions,
        boots=boots, app_id=APP[:-3] + str(window).zfill(3), manifest_sha256=PIN,
        stage_lock_sha256=PIN, workload_sha256=retention.workload_sha256(),
        runner_sha256=PIN, observer_sha256=PIN, model_revision=retention.stage.GPU_REVISION,
    )


def test_schedule_covers_both_sides_of_each_window():
    assert retention.WINDOWS == (10, 60, 120)
    assert retention.GAPS[0] == 0
    assert all(any(0 < min_window < window < max_window for min_window, max_window
                   in zip(retention.GAPS[1:], retention.GAPS[2:])) for window in retention.WINDOWS)


def test_measured_reuse_depends_on_worker_journal_and_tail_cost():
    ten = retention.analyze(trial(10))
    sixty = retention.analyze(trial(60))
    assert ten["reuse_count"] == 7 and ten["cold_count"] == 2
    assert ten["p50_ms"] == 5000 and ten["cold_max_ms"] == 8500
    assert ten["worker_lifecycle_ms"] < sixty["worker_lifecycle_ms"]
    assert ten["eligible"]


def test_failed_and_long_arms_are_not_recommended():
    ten = trial(10, slow=True)
    sixty = trial(60)
    prolonged = trial(120)
    prolonged.samples[-1].finish = "length"
    report = retention.compare([prolonged, sixty, ten])
    assert report["recommended_window_seconds"] == 60
    assert report["acceptance_evidence"] is False
    assert report["arms"][120]["completed"] == len(retention.GAPS) - 1
    assert not report["arms"][10]["eligible"]


def test_differing_or_incomplete_trials_do_not_get_compared():
    ten, sixty, prolonged = [trial(window) for window in retention.WINDOWS]
    for edited, message in [
        (sixty.model_copy(update={"manifest_sha256": "a" * 64}), "identity"),
        (sixty.model_copy(update={"app_id": ten.app_id}), "distinct"),
        (sixty.model_copy(update={"admissions": sixty.admissions[1:]}), "admission"),
        (sixty.model_copy(update={"samples": sixty.samples[:-1]}), "schedule"),
        (sixty.model_copy(update={"boots": [*sixty.boots, ten.boots[-1]]}), "worker"),
    ]:
        with pytest.raises(ValueError, match=message):
            retention.compare([ten, edited, prolonged])
    with pytest.raises(ValueError, match="exactly"):
        retention.compare([ten, sixty])
    with pytest.raises(ValueError, match="exactly"):
        retention.compare([ten, ten, prolonged])


def test_select_requires_three_independent_pins_and_teardown(tmp_path):
    case = trial(10)
    run = tmp_path / "one"
    run.mkdir()
    retention.stage.record(run / "trial.json", case.model_dump(by_alias=True))
    retention.stage.record(run / "teardown.json", {
        "app_id":case.app_id, "explicit_stop_confirmed":True, "entered":True, "detach":False,
        "workspace":retention.stage.WORKSPACE, "environment":retention.stage.ENVIRONMENT,
        "state":"stopped", "tasks":0, "stopped_ms":case.boots[-1].stopped_ms + 1000,
        "expires":BASE // 1000 + 2300, "opened_ms":BASE - 50,
        "metered_at_open":"1", "metered_at_close":"1.3", "metered_subject_to_lag":True,
    })
    first = retention.stage.sha256(run / "trial.json")
    last = retention.stage.sha256(run / "teardown.json")
    assert retention.read_trial(run, first, last).app_id == case.app_id
    with pytest.raises(ValueError, match="SHA-256"):
        retention.read_trial(run, "5" * 64, last)
    (run / "teardown.json").write_text('{"app_id":"other","explicit_stop_confirmed":true}')
    with pytest.raises(ValueError, match="teardown"):
        retention.read_trial(run, first, retention.stage.sha256(run / "teardown.json"))


def test_pinned_selection_only_applies_to_the_same_staging_lock(tmp_path):
    path = tmp_path / "retention.json"
    report = retention.compare([trial(window, slow=window != 120) for window in retention.WINDOWS])
    report["input_sha256s"] = {window: {"trial": PIN, "teardown": PIN} for window in retention.WINDOWS}
    retention.stage.record(path, report)
    digest = retention.stage.sha256(path)
    assert retention.selected_window(path, digest, PIN, PIN, PIN) == 120
    with pytest.raises(ValueError, match="SHA-256"):
        retention.selected_window(path, "a" * 64, PIN, PIN, PIN)
    with pytest.raises(ValueError, match="current staging lock"):
        retention.selected_window(path, digest, PIN, "a" * 64, PIN)


def test_no_eligible_scale_down_setting_does_not_open_observer(tmp_path):
    path = tmp_path / "retention.json"
    report = retention.compare([trial(window, slow=True) for window in retention.WINDOWS])
    report["input_sha256s"] = {window: {"trial": PIN, "teardown": PIN} for window in retention.WINDOWS}
    retention.stage.record(path, report)
    with pytest.raises(ValueError, match="eligible"):
        retention.selected_window(path, retention.stage.sha256(path), PIN, PIN, PIN)


def test_rpc_requires_a_contentful_clean_stop_and_discards_text():
    private_prompt = "Mẫu dùng trong kiểm thử"
    calls = []

    class Remote:
        def __init__(self, pieces):
            self.pieces = pieces

        async def aio(self, payload):
            calls.append(payload)
            for piece in self.pieces:
                yield piece

    def run(pieces):
        remote = SimpleNamespace(generate=SimpleNamespace(remote_gen=Remote(pieces)))
        return asyncio.run(retention.request_model(remote, request(0), private_prompt))

    assert run(["Nội dung riêng", {"finish_reason": "stop"}]) == "stop"
    assert calls[0]["stage_load_request_id"] == request(0) and calls[0]["include_finish_reason"]
    assert run(["Nội dung riêng", {"finish_reason": "length"}]) == "length"
    assert run(["Nội dung riêng"]) == "incomplete"
    assert run([{"finish_reason": "stop"}]) == "incomplete"
    assert run(["Nội dung riêng", {"finish_reason": "stop"}, "thừa"]) == "incomplete"


def test_measure_uses_same_payload_order_and_captures_natural_idle(monkeypatch):
    import sys

    seconds = [BASE / 1000]
    calls = []
    finalized = []

    class ProviderError(Exception):
        pass

    monkeypatch.setitem(sys.modules, "modal.exception", SimpleNamespace(Error=ProviderError))
    monkeypatch.setattr(retention, "time", SimpleNamespace(time=lambda: seconds[0],
                         monotonic_ns=lambda: int(seconds[0] * 1_000_000_000)))
    monkeypatch.setattr(retention.observe, "now_ms", lambda: round(seconds[0] * 1000))

    async def advance(duration):
        seconds[0] += duration

    async def rpc(worker, rq, prompt):
        calls.append((rq, prompt, seconds[0]))
        await advance(5)
        if len(calls) == 2:
            raise ProviderError
        return "stop"

    async def idle(worker):
        if calls:
            finalized.append(seconds[0])
            await advance(10)

    async def journal(volume, nonce, samples):
        assert finalized and seconds[0] >= finalized[-1] + 10
        fallback = Boot(task_id=TASK, process_id=PROC, task_started_ms=samples[0].started_ms,
                        started_ms=samples[0].started_ms + 100, ready_ms=samples[0].started_ms + 1000,
                        stopped_ms=samples[-1].ended_ms + 9000)
        admissions = [Admission(request_id=row.request_id, process_id=PROC,
                                admitted_ms=row.started_ms + 2000) for row in samples]
        return [fallback], admissions

    monkeypatch.setattr(retention.asyncio, "sleep", advance)
    monkeypatch.setattr(retention, "request_model", rpc)
    monkeypatch.setattr(retention.observe, "await_idle", idle)
    monkeypatch.setattr(retention.observe, "read_worker", journal)
    samples, boots, admissions = asyncio.run(retention.measure(None, None, "probe", BASE / 1000 + 1800))
    assert [row.finish for row in samples] == ["stop", "failed"] + ["stop"] * 7
    assert [prompt for _, prompt, _ in calls] == list(retention.PROMPTS)
    assert [round(current[2] - previous[2] - 5) for previous, current in zip(calls, calls[1:])] == list(retention.GAPS[1:])
    assert len(boots) == 1 and len(admissions) == len(samples) == 9


def test_live_requires_observer_pin_and_profile_before_sdk(tmp_path, monkeypatch):
    import sys

    source = tmp_path / "observer.py"
    source.write_text("# local test", encoding="utf-8")
    args = SimpleNamespace(observer_sha256="9" * 64, package=None, sha256=None, lock=None, lock_sha256=None,
                           linux_requirements=None)
    monkeypatch.setattr(retention.observe, "__file__", str(source))
    monkeypatch.setattr(retention.stage, "contracts", lambda *args: (None, None))
    monkeypatch.setitem(sys.modules, "modal", None)
    monkeypatch.setenv("MODAL_PROFILE", "public")
    monkeypatch.setenv("MODAL_ENVIRONMENT", "main")
    with pytest.raises(ValueError, match="Observer"):
        retention.run_trial(args)
    args.observer_sha256 = retention.stage.sha256(source)
    with pytest.raises(ValueError, match="dedicated"):
        retention.run_trial(args)
