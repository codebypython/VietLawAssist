"""The AWS-backed Modal SDK is never opened by these tests."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from research.v3.unified import dev_collect, serve_collect as serve


CASE = dict(id="case", family_id="family", question="Nêu khái niệm pháp luật.",
            mode="GENERAL_THEORY", as_of="2026-12-14")
SOURCE = [{"role": "user", "content": '{"cau_hoi":"Đề","can_cu_truy_xuat":"Nguồn","ket_qua_bo_giai":{},"du_kien_doi_chieu":[]}' }]
TAIL = {"finish_reason": "stop"}
GOOD = dict(messages=SOURCE, temperature=.05, max_tokens=2048, frequency_penalty=.15,
            include_finish_reason=True)
PIN = "a" * 64
TASK = "ta-abcdefghijklmn"


def run_async(test):
    def run():
        asyncio.run(test())

    return run


def test_collect_does_not_load_candidate_or_modal_on_import():
    import subprocess
    import sys

    subprocess.run([sys.executable, "-B", "-c",
                    "from research.v3.unified import serve_collect; import sys; "
                    "assert 'modal' not in sys.modules; "
                    "assert 'VietLawAssist_Cloud_V2' not in sys.modules"], check=True)


def test_shards_have_disjoint_rosters_and_booked_runtime():
    cases = [{**CASE, "id": str(i)} for i in range(80)]
    got = [row for part in serve.PARTS for row in serve.select_cases(cases, part)]
    assert got == cases
    for bad in [0, 9, True]:
        with pytest.raises(ValueError):
            serve.select_cases(cases, bad)
    assert serve.minimum_lease(120) <= serve.stage.MAX_LEASE_SECONDS


@run_async
async def test_relay_captures_actual_rpc_attempts_without_mutating_live_parameters():
    inputs = []

    async def rpc(payload):
        inputs.append(payload)
        yield "Đáp"
        yield TAIL

    relay = serve.Relay(rpc, lambda value: value)
    request_id = str(uuid4())
    relay.begin(request_id)
    assert [value async for value in relay.aio(GOOD)] == ["Đáp", TAIL]
    assert [value async for value in relay.aio({**GOOD, "messages": [*SOURCE,
            {"role": "assistant", "content": "Sửa"}]})] == ["Đáp", TAIL]
    attempt, repair = relay.attempts
    assert attempt["rpc_id"] == inputs[0]["stage_load_request_id"]
    assert repair["rpc_id"] == inputs[1]["stage_load_request_id"] != attempt["rpc_id"]
    assert relay.context == "Nguồn"
    assert relay.solver_result == {"ket_qua_bo_giai": {}, "du_kien_doi_chieu": []}
    assert attempt["finish_reason"] == repair["finish_reason"] == "stop"
    assert attempt["text"] == repair["text"] == "Đáp"
    assert attempt["prompt_sha256"] != repair["prompt_sha256"]
    assert {k: v for k, v in inputs[0].items() if k != "stage_load_request_id"} == GOOD
    assert not relay.failure
    with pytest.raises(ValueError, match="too many"):
        _ = [value async for value in relay.aio(GOOD)]
    assert relay.failure


@run_async
async def test_relay_fails_closed_on_unpinned_request_and_preserves_timeout():
    async def rpc(_payload):
        yield "phần còn thiếu"
        raise TimeoutError

    relay = serve.Relay(rpc, lambda value: value)
    relay.begin(str(uuid4()))
    with pytest.raises(TimeoutError):
        _ = [value async for value in relay.aio(GOOD)]
    assert relay.attempts[0]["finish_reason"] is None
    assert relay.attempts[0]["text"] is None
    assert relay.attempts[0]["error"] == "timeout"
    assert relay.failure is None
    with pytest.raises(ValueError):
        _ = [value async for value in relay.aio({**GOOD, "temperature": .8})]
    assert relay.failure


def traces():
    req, call = str(uuid4()), str(uuid4())
    trace = dict(id=CASE["id"], family_id=CASE["family_id"], mode=CASE["mode"], as_of=CASE["as_of"],
                 request_id=req, http=200, status="answer", predicted_mode=CASE["mode"],
                 context="Nguồn", solver_result={"dok": 7}, model_eligible=True, answer_source="llm",
                 draft="Đáp.", repair=None, final="Đáp.", citations=[], error=None,
                 attempt_receipts=[dict(attempt=1, rpc_id=call, prompt_sha256=PIN, max_tokens=2048,
                                        temperature=.05, started_ms=1000, ended_ms=1500,
                                        finish_reason="stop", error=None)])
    boots = [{"task_id": TASK, "process_id": "a" * 32, "task_started_ms": 990,
              "started_ms": 991, "ready_ms": 1000, "stopped_ms": 2000}]
    admissions = [{"request_id": call, "process_id": "a" * 32, "admitted_ms": 1020}]
    return trace, {"boots": boots, "admissions": admissions}


def test_evidence_joins_each_rpc_to_worker_and_prediction():
    trace, worker = traces()
    rows, predictions = serve.project([CASE], [trace], worker, runtime_sha256=PIN, simulation=False)
    assert rows[0]["observed_revision"] == serve.stage.GPU_REVISION
    assert rows[0]["origin"] == "modal_l4" and not rows[0]["simulation"]
    assert rows[0]["context_sha256"] == dev_collect.pin(trace["context"])
    assert rows[0]["solver_result_sha256"] == dev_collect.pin(trace["solver_result"])
    assert rows[0]["worker_container_id"] == TASK
    assert rows[0]["attempts"][0]["worker_container_id"] == TASK
    assert rows[0]["final_sha256"] == dev_collect.pin(predictions["final"][0])
    assert predictions["final"][0]["model_revision"] == serve.stage.GPU_REVISION


@pytest.mark.parametrize("mutation", ["no_admission", "wrong_process", "wrong_time", "duplicate", "wrong_terminal"])
def test_evidence_rejects_unprovable_receipts(mutation):
    trace, worker = deepcopy(traces())
    if mutation == "no_admission":
        worker["admissions"].clear()
    elif mutation == "wrong_process":
        worker["admissions"][0]["process_id"] = "b" * 32
    elif mutation == "wrong_time":
        worker["admissions"][0]["admitted_ms"] = 2500
    elif mutation == "duplicate":
        worker["admissions"].extend(worker["admissions"])
    else:
        trace["attempt_receipts"][0]["finish_reason"] = "other"
    with pytest.raises(ValueError):
        serve.project([CASE], [trace], worker, runtime_sha256=PIN, simulation=False)


def test_offline_rows_use_same_coverage_but_never_claim_worker_or_candidate():
    trace, _ = traces()
    rows, preds = serve.project([CASE], [trace], None, runtime_sha256=None, simulation=True)
    assert rows[0]["origin"] == "offline" and rows[0]["simulation"]
    assert rows[0]["worker_container_id"] is rows[0]["runtime_sha256"] is None
    assert rows[0]["observed_revision"] is None
    assert preds["final"][0]["model_revision"] is None
    with pytest.raises(ValueError):
        serve.project([CASE], [trace], None, runtime_sha256=PIN, simulation=True)



def test_complete_shards_reconstruct_collection_and_reject_tampering(tmp_path, monkeypatch):
    from research.v3.unified import dev_matrix
    from research.v3.unified.dev_release import json_bytes

    cases = [{**CASE, "id": f"case-{i}", "family_id": f"family-{i}"} for i in range(80)]
    monkeypatch.setattr(serve, "_roster", lambda _home: (None, cases))
    pins = {name: PIN for name in dev_matrix.P18_RESULTS.keys() | dev_matrix.P18_RECEIPTS.keys()}
    shards = {}
    for part in serve.PARTS:
        folder = tmp_path / f"measure-{part}"
        folder.mkdir()
        selected = serve.select_cases(cases, part)
        rows, boots, admissions = [], [], []
        for case in selected:
            trace, evidence = traces()
            rows.append({**trace, **{k: case[k] for k in ("id", "family_id")}})
            proc = uuid4().hex
            boots.append({**evidence["boots"][0], "process_id": proc})
            admissions.append({**evidence["admissions"][0], "process_id": proc})
        worker = {"boots": boots, "admissions": admissions}
        projected, predictions = serve.project(selected, rows, worker, runtime_sha256=PIN, simulation=False)
        files = serve._write_rows(folder, projected, predictions)
        stamp = dict(app_id=f"ap-abcdefghijk{part}", workspace=serve.stage.WORKSPACE,
                     environment=serve.stage.ENVIRONMENT, expires=3, opened_ms=900, metered_at_open="0.001")
        metadata = {
            "reservation.json": {**stamp, "runtime_sha256": PIN, "manifest_sha256": PIN, "part": part,
                                 "stage_lock_sha256": PIN, "retention_sha256": PIN, "collector_sha256": PIN},
            "worker.json": worker,
            "teardown.json": {**stamp, "state": "stopped", "tasks": 0, "explicit_stop_confirmed": True,
                              "entered": True, "detach": False, "metered_subject_to_lag": True,
                              "stopped_ms": 2400, "metered_at_close": "0.001"},
        }
        for name, receipt in metadata.items():
            files[name] = dev_collect.save(folder, name, json_bytes(receipt))
        shard = {"schema": serve.SHARD, "simulation": False, "arm": "C2", "model_revision": serve.stage.GPU_REVISION,
                 "runtime_sha256": PIN, "manifest_sha256": PIN, "cohort_sha256": serve.SCORING_SHA,
                 "dispatch_sha256": serve.DISPATCH_SHA, "part": part, "cases": 10, "p18": pins, "files": files}
        shards[part] = (folder, dev_collect.save(folder, "shard.json", json_bytes(shard)))

    output = tmp_path / "comparison"
    digest = serve.assemble(tmp_path, shards, output, runtime_sha256=PIN, manifest_sha256=PIN)
    doc, rows = serve.verify_collection(output, digest, home=tmp_path, runtime_sha256=PIN, manifest_sha256=PIN)
    assert doc["model_revision"] == serve.stage.GPU_REVISION
    assert set(doc["files"]) == {"observations.jsonl", "draft.predictions.jsonl", "final.predictions.jsonl"}
    assert len(rows) == 80 and doc["p18"] == pins
    (output / "4" / "worker.json").write_bytes(b"changed")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        serve.verify_collection(output, digest, home=tmp_path, runtime_sha256=PIN, manifest_sha256=PIN)


def test_assemble_rejects_an_offline_shard_before_inspecting_decoded_rows(tmp_path):
    from research.v3.unified.dev_release import json_bytes

    pin = dev_collect.save(tmp_path, "shard.json", json_bytes({"schema": serve.SHARD, "simulation": True}))
    with pytest.raises(ValueError, match="differs"):
        serve._read_shard(tmp_path, pin, [CASE], 1, PIN, PIN)
