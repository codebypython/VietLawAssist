"""The load receipt is a join of authenticated Portal and vLLM lifecycle data."""
import asyncio
import hashlib
import time

import pytest

from research.v3.unified import stage_load as load

RUNTIME = "a" * 64
LOCK = "b" * 64
APP = "ap-111111111111111"
REVISION = "c" * 40
ACCOUNT_IDS = [f"{index:064x}" for index in range(10)]
START = 1_800_000_000_000
RESULT = load.Result(status_code=200, timed_out=False, final_received=True, persisted=True,
                     model_attempted=True, model_revision=REVISION, adapter_id=None)
PIN = dict(runtime_sha256=RUNTIME, stage_lock_sha256=LOCK, app_id=APP,
           model_revision=REVISION, adapter_id=None)


def captures():
    context = dict(workspace="vietlawassist-research", environment="vla-v3-staging", app_id=APP,
                   runtime_sha256=RUNTIME, stage_lock_sha256=LOCK, simulated=False)
    boots, admissions, samples = [], [], []

    def append(phase, number, index, start, end, process_id, admitted):
        request_id = f"00000000-0000-4000-8000-{len(samples) + 100:012x}"
        samples.append(dict(RESULT.model_dump(), request_id=request_id, phase=phase, number=number,
                            account_digest=ACCOUNT_IDS[index], started_ms=start, ended_ms=end))
        admissions.append(dict(request_id=request_id, process_id=process_id, admitted_ms=admitted))

    for number in range(1, 21):
        start = START + number * 60_000
        process_id = f"{number:032x}"
        boots.append(dict(task_id=f"ta-{number:012x}", process_id=process_id, task_started_ms=start + 100,
                          started_ms=start + 500, ready_ms=start + 10_000,
                          stopped_ms=start + 40_000 if number < 20 else None))
        append("cold", number, (number - 1) % 10, start, start + 30_000, process_id, start + 11_000)
        append("warm", number, (number - 1) % 10, start + 31_000, start + 33_000, process_id, start + 31_100)
    for wave in range(1, 6):
        start = START + 1_240_000 + (wave - 1) * 10_000
        for index in range(10):
            append("load", wave, index, start + index * 10, start + 5_000, process_id, start + 100)

    return (dict(context, schema_id="vietlaw-stage-portal-load-v1", accounts=ACCOUNT_IDS.copy(), samples=samples),
            dict(context, schema_id="vietlaw-stage-worker-load-v1", accelerator="L4",
                 model_revision=REVISION, adapter_id=None, boots=boots, admissions=admissions))


def verify(portal, worker):
    return load.verify(load.PortalCapture.model_validate(portal), load.WorkerCapture.model_validate(worker), **PIN)


def test_joined_private_captures_project_operation_samples():
    report = verify(*captures())
    assert report["latency_pass"] and report["load_pass"]
    assert (len(report["cold"]), len(report["warm"]), len(report["load"])) == (20, 20, 50)
    assert report["metrics"] == {"cold_max_seconds": 30.0, "warm_median_seconds": 2.0,
                                 "single_median_seconds": 16.0, "load_statuses": {"completed": 50},
                                 "completed_ratio": 1.0, "waves_overlapped": True}
    assert load.LoadSample.model_validate(report["load"][0]).wave == 1


@pytest.mark.parametrize("change,error", [
    (lambda p, w: p.update(simulated=True), "Simulated captures"),
    (lambda p, w: p.update(environment="main"), "vla-v3-staging"),
    (lambda p, w: w.update(runtime_sha256="d" * 64), "independently pinned private run"),
    (lambda p, w: w.update(model_revision="d" * 40), "independently pinned worker"),
    (lambda p, w: w["boots"][0].update(task_started_ms=p["samples"][0]["started_ms"] - 1), "fresh Modal"),
    (lambda p, w: w["boots"][0].update(stopped_ms=None), "fresh Modal"),
    (lambda p, w: w["boots"][1].update(task_id=w["boots"][0]["task_id"]), "fresh Modal"),
    (lambda p, w: w["admissions"][1].update(process_id=w["boots"][1]["process_id"]), "ready worker windows"),
    (lambda p, w: w["admissions"].pop(0), "same worker and account"),
    (lambda p, w: p["samples"][40].update(account_digest=ACCOUNT_IDS[1]), "ten accounts"),
    (lambda p, w: p["samples"][89].update(request_id=p["samples"][88]["request_id"]), "Duplicate request_id"),
    (lambda p, w: w["admissions"][0].update(request_id="ffffffff-ffff-4fff-8fff-ffffffffffff"), "unknown request IDs"),
])
def test_incomplete_or_cross_referenced_captures_are_rejected(change, error):
    portal, worker = captures()
    change(portal, worker)
    with pytest.raises(ValueError, match=error):
        verify(portal, worker)


@pytest.mark.parametrize("changes,status", [
    ({"status_code": 429}, "rate_limited"),
    ({"status_code": 504}, "timeout"),
    ({"timed_out": True}, "timeout"),
    ({"final_received": False}, "error"),
    ({"persisted": False}, "error"),
    ({"model_attempted": False}, "error"),
    ({"model_revision": "d" * 40}, "error"),
])
def test_failed_load_request_is_in_denominator(changes, status):
    portal, worker = captures()
    portal["samples"][-1].update(changes)
    result = verify(portal, worker)
    assert result["load"][-1]["status"] == status
    assert result["metrics"]["completed_ratio"] == .98
    assert result["latency_pass"] and not result["load_pass"]


def test_over_limit_cold_request_fails_latency_gate():
    portal, worker = captures()
    end_of_cold = portal["samples"][0]["started_ms"] + 91_000
    portal["samples"][0]["ended_ms"] = end_of_cold
    for sample in portal["samples"][1:]:
        sample["started_ms"] += 62_000
        sample["ended_ms"] += 62_000
    for boot in worker["boots"][1:]:
        for key in ("task_started_ms", "started_ms", "ready_ms", "stopped_ms"):
            if boot[key] is not None:
                boot[key] += 62_000
    worker["boots"][0]["stopped_ms"] += 62_000
    for admission in worker["admissions"][1:]:
        admission["admitted_ms"] += 62_000
    report = verify(portal, worker)
    assert report["metrics"]["cold_max_seconds"] == 91
    assert not report["latency_pass"]


def test_a_fast_failure_is_recorded_even_if_the_wave_lacks_full_overlap():
    portal, worker = captures()
    row = portal["samples"][40]
    row.update(status_code=429, ended_ms=row["started_ms"] + 80)
    worker["admissions"].pop(40)
    result = verify(portal, worker)
    assert not result["load_pass"] and not result["metrics"]["waves_overlapped"]
    assert result["metrics"]["load_statuses"] == {"completed": 49, "rate_limited": 1}


def test_collect_barrier_places_ten_overlapping_calls_after_twenty_idle_gates():
    active = 0
    peak = 0
    drained = 0
    teams = {wave: asyncio.Event() for wave in range(1, 6)}

    async def idle():
        nonlocal drained
        drained += 1
        assert not active

    async def execute(request):
        nonlocal active, peak
        if request.phase == "load":
            active += 1
            peak = max(peak, active)
            if active == 10:
                teams[request.number].set()
            await teams[request.number].wait()
            await asyncio.sleep(.005)
            active -= 1
        else:
            assert drained == request.number and active == 0
        return RESULT

    rows = asyncio.run(load.collect(ACCOUNT_IDS, expires_at=time.time() + 5, wait_idle=idle, execute=execute))
    assert len(rows) == 90 and peak == 10 and drained == 20
    assert len({row.request_id for row in rows}) == 90


def test_expired_leases_refuse_to_call_portal():
    async def forbidden(*args):
        pytest.fail("No RPC is allowed without a valid private lease")

    with pytest.raises(ValueError, match="bounded private stage"):
        asyncio.run(load.collect(ACCOUNT_IDS, expires_at=time.time() - 1, wait_idle=forbidden, execute=forbidden))


def test_pinned_capture_rejects_mutated_file(tmp_path):
    portal, _ = captures()
    source = tmp_path / "portal.json"
    source.write_text(load.PortalCapture.model_validate(portal).model_dump_json(), encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert load._read(source, digest, load.PortalCapture).app_id == APP
    source.write_text(source.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="Wrong pinned SHA-256"):
        load._read(source, digest, load.PortalCapture)


def shard_captures():
    portal, worker = captures()
    for index, part in enumerate(load.PARTS, 1):
        app_id = f"ap-{index:015d}"
        pairs, waves = load.part_slots(part)
        samples = [row.copy() for row in portal["samples"]
                   if row["number"] in (waves if row["phase"] == "load" else pairs)]
        requests = {row["request_id"] for row in samples}
        admissions = [item.copy() for item in worker["admissions"] if item["request_id"] in requests]
        process_ids = {item["process_id"] for item in admissions}
        boots = [item.copy() for item in worker["boots"] if item["process_id"] in process_ids]
        if waves:
            first = samples[0]["started_ms"]
            boots = [dict(task_id="ta-000000000021", process_id=f"{21:032x}",
                          task_started_ms=first, started_ms=first, ready_ms=first + 50,
                          stopped_ms=samples[-1]["ended_ms"] + 50)]
            admissions = [{**item, "process_id": boots[0]["process_id"]} for item in admissions]
        for boot in boots:
            if boot["stopped_ms"] is None:
                boot["stopped_ms"] = START + 1_235_000
        part_identity = dict(app_id=app_id, part=part, scaledown_seconds=120, manifest_sha256="4" * 64,
                             observer_sha256="5" * 64, retention_sha256="6" * 64)
        yield (load.PortalShard.model_validate({**portal, **part_identity, "samples": samples,
                                                "schema_id": "vietlaw-stage-portal-load-shard-v1"}),
               load.WorkerShard.model_validate({**worker, **part_identity, "boots": boots, "admissions": admissions,
                                                "schema_id": "vietlaw-stage-worker-load-shard-v1"}))


def verify_shards(parts):
    return load.verify_shards(parts, app_ids={part: f"ap-{index:015d}" for index, part in enumerate(load.PARTS, 1)},
                              runtime_sha256=RUNTIME, stage_lock_sha256=LOCK, model_revision=REVISION, adapter_id=None,
                              scaledown_seconds=120, manifest_sha256="4" * 64,
                              observer_sha256="5" * 64, retention_sha256="6" * 64)


def test_shards_preserve_all_gates_and_keep_their_actual_app_ids():
    report = verify_shards(list(shard_captures()))
    assert report["latency_pass"] and report["load_pass"]
    assert len(set(report["app_ids"].values())) == 6
    assert (len(report["cold"]), len(report["warm"]), len(report["load"])) == (20, 20, 50)
    assert report["metrics"] == verify(*captures())["metrics"]


@pytest.mark.parametrize("mutation", ["missing", "app_id", "retention", "duplicate", "interleaved", "not_stopped"])
def test_shard_proof_rejects_incomplete_or_mixed_captures(mutation):
    parts = list(shard_captures())
    portal, worker = parts[1]
    if mutation == "missing":
        parts.pop()
    elif mutation == "app_id":
        parts[1] = portal, worker.model_copy(update={"app_id": parts[0][1].app_id})
    elif mutation == "retention":
        parts[1] = portal, worker.model_copy(update={"retention_sha256": "7" * 64})
    elif mutation == "duplicate":
        parts[1] = portal, worker.model_copy(update={
            "boots": [worker.boots[0].model_copy(update={"task_id": parts[0][1].boots[0].task_id}), *worker.boots[1:]]})
    elif mutation == "interleaved":
        first_portal, first_worker = parts[0]
        parts[0] = first_portal, first_worker.model_copy(update={"boots": [
            *first_worker.boots[:-1], first_worker.boots[-1].model_copy(update={
                "stopped_ms": portal.samples[0].started_ms + 1})]})
    else:
        parts[1] = portal, worker.model_copy(update={"boots": [
            *worker.boots[:-1], worker.boots[-1].model_copy(update={"stopped_ms": None})]})
    with pytest.raises(ValueError):
        verify_shards(parts)


def test_collect_load_shard_preserves_case_number_and_concurrency():
    accounts_by_wave = {wave: set() for wave in range(1, 6)}

    async def idle():
        pytest.fail("No cold-pair slot in the load shard")

    async def execute(request):
        assert request.phase == "load"
        accounts_by_wave[request.number].add(request.account_digest)
        await asyncio.sleep(.002)
        return RESULT

    rows = asyncio.run(load.collect(ACCOUNT_IDS, expires_at=time.time() + 5, wait_idle=idle,
                                   execute=execute, part="load"))
    assert len(rows) == 50 and all(accounts == set(ACCOUNT_IDS) for accounts in accounts_by_wave.values())


def test_shard_reader_checks_independent_pins_expiry_and_teardown(tmp_path):
    portal, worker = next(shard_captures())

    def write(name, content):
        path = tmp_path / name
        path.write_text(load.json.dumps(content), encoding="utf-8")
        return load.stage.sha256(path)

    opened = min(row.started_ms for row in portal.samples) - 1000
    latest = max(row.stopped_ms for row in worker.boots)
    reservation = {name: getattr(portal, name) for name in load.ShardCapture.model_fields if name != "simulated"}
    reservation.update(opened_ms=opened, expires=(latest + 1999) // 1000, nonce="a" * 12, metered_at_open="2.5")
    teardown = dict(app_id=portal.app_id, entered=True, explicit_stop_confirmed=True, detach=False,
                    stopped_ms=latest + 1000, workspace=load.stage.WORKSPACE, environment=load.stage.ENVIRONMENT,
                    tasks=0, state="stopped", expires=reservation["expires"], opened_ms=opened,
                    metered_at_open="2.5", metered_at_close="2.6", metered_subject_to_lag=True)
    pins = [write("portal.json", portal.model_dump()), write("worker.json", worker.model_dump()),
            write("reservation.json", reservation), write("teardown.json", teardown)]

    args = [tmp_path, portal.app_id, *pins]
    assert load.read_shard(*args) == (portal, worker, opened, teardown["stopped_ms"])
    with pytest.raises(ValueError, match="pinned SHA-256"):
        load.read_shard(*args[:-1], "7" * 64)
    bad = write("teardown.json", {**teardown, "explicit_stop_confirmed": False})
    with pytest.raises(ValueError, match="teardown"):
        load.read_shard(*args[:-1], bad)
    write("teardown.json", teardown)
    bad = write("reservation.json", {**reservation, "expires": opened // 1000})
    with pytest.raises(ValueError, match="lease"):
        load.read_shard(*args[:-2], bad, args[-1])


def test_shard_cli_joins_six_pinned_app_runs(tmp_path, monkeypatch):
    import sys

    from research.v3.unified import stage_binding as binding

    report = tmp_path / "load.json"
    choice, pinned = tmp_path / "retention.json", tmp_path / "binding.json"
    revision = load.stage.GPU_REVISION
    load.stage.record(choice, {"fixture": "retention"})
    bound = []

    def verify_runtime(path, key, **inputs):
        bound.append((path, key, inputs))
        if key != RUNTIME:
            raise ValueError("runtime binding mismatch")
        return {"observer_sha256": "5" * 64, "scaledown_seconds": 120}, {}

    monkeypatch.setattr(binding, "verify", verify_runtime)
    argv = ["stage_load", "--runtime-sha256", RUNTIME, "--stage-lock-sha256", LOCK, "--model-revision", revision,
            "--manifest-sha256", "4" * 64, "--observer-sha256", "5" * 64, "--retention", str(choice),
            "--retention-sha256", load.stage.sha256(choice), "--out", str(report), "--runtime-binding", str(pinned),
            "--package", str(tmp_path), "--lock", str(pinned), "--linux-requirements", str(pinned)]
    for portal, worker in shard_captures():
        folder = tmp_path / portal.part
        folder.mkdir()
        opened = min(row.started_ms for row in portal.samples) - 1000
        ended = max([row.stopped_ms for row in worker.boots] + [row.ended_ms for row in portal.samples])
        portal = portal.model_copy(update={"samples": [
            row.model_copy(update={"model_revision": revision}) for row in portal.samples],
            "retention_sha256": load.stage.sha256(choice)})
        worker = worker.model_copy(update={"model_revision": revision, "retention_sha256": portal.retention_sha256})
        reservation = {name: getattr(portal, name) for name in load.ShardCapture.model_fields if name != "simulated"}
        reservation.update(opened_ms=opened, expires=(ended + 1999) // 1000, metered_at_open="2.5")
        teardown = dict(app_id=portal.app_id, entered=True, explicit_stop_confirmed=True, detach=False,
                        stopped_ms=ended + 1000, workspace=load.stage.WORKSPACE, environment=load.stage.ENVIRONMENT,
                        tasks=0, state="stopped", expires=reservation["expires"], opened_ms=opened,
                        metered_at_open="2.5", metered_at_close="2.6", metered_subject_to_lag=True)
        argv.extend(("--part", str(folder), portal.app_id))
        for name, contents in (("portal", portal.model_dump()), ("worker", worker.model_dump()),
                               ("reservation", reservation), ("teardown", teardown)):
            path = folder / (name + ".json")
            load.stage.record(path, contents)
            argv.append(load.stage.sha256(path))
    monkeypatch.setattr(sys, "argv", [argv[0], argv[1], "7" * 64, *argv[3:]])
    with pytest.raises(ValueError, match="runtime binding mismatch"):
        load.main()
    assert not report.exists()
    monkeypatch.setattr(sys, "argv", argv)
    assert load.main() == 0
    output = load.json.loads(report.read_text(encoding="utf-8"))
    assert output["scaledown_seconds"] == 120
    assert output["runtime_binding_verified"]
    assert bound[-1][:2] == (pinned, RUNTIME)
    assert set(output["capture_sha256"]) == set(output["app_ids"]) == set(load.PARTS)
