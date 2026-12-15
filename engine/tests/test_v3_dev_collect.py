"""D80 collection boundaries. None of these tests can contact a model."""
import asyncio
import json
import subprocess
import sys
from uuid import uuid4

import pytest

from research.v3.unified import dev_collect as collect
from research.v3.unified import dev_matrix as matrix
from research.v3.unified import dev_worker as worker
from research.v3.unified.dev_release import json_bytes
from research.v3.unified.judge_schema import Prediction

CASE = dict(id="demo", family_id="family", mode="GENERAL_THEORY", as_of="2026-12-14",
            question="Nêu đặc điểm của pháp luật.")
MESSAGES = [{"role": "system", "content": "Trợ giúp."}, {"role": "user", "content": "Câu hỏi."}]


def test_collector_does_not_shadow_the_locked_backend():
    subprocess.run([sys.executable, "-B", "-c",
                    "from research.v3.unified import dev_collect; import sys; "
                    "assert 'VietLawAssist_Cloud_V2' not in sys.modules"], check=True)


def trace(**changes):
    return {**CASE, "request_id": str(uuid4()), "predicted_mode": "FREE_CHAT",
            "status": "answer", "http": 200, "answer_source": "symbolic", "model_eligible": True,
            "telemetry": {"model_attempted": True}, "citations": ["BLDS2015_D21"],
            "draft": "Sai", "repair": "Vẫn sai", "final": "Đối chiếu.",
            "model_attempts": 2, "context": "Nguồn", "solver_result": {"v": 18}, **changes}


def test_drafts_cannot_borrow_final_sources_and_metadata():
    item = trace()
    predictions = {s: collect.prediction(item, s) for s in matrix.STAGES}
    for stage, pred in predictions.items():
        assert Prediction.model_validate(pred).model_attempted is True
        assert pred["mode"] == "FREE_CHAT"
        assert pred["model_eligible"] is True and pred["answer"] == item[stage]
    assert predictions["draft"]["answer_source"] == "llm"
    assert predictions["repair"]["answer_source"] == "llm_repaired"
    assert predictions["draft"]["citations"] == predictions["repair"]["citations"] == []
    assert predictions["final"]["answer_source"] == "symbolic"
    assert predictions["final"]["citations"] == ["BLDS2015_D21"]


def test_empty_final_and_no_router_preserved():
    item = trace(draft=None, repair=None, final=None, predicted_mode=None, status="error", http=503,
                 model_attempts=0, model_eligible=False, citations=[], answer_source=None)
    assert collect.prediction(item, "draft") is None
    pred = collect.prediction(item, "final")
    assert pred["answer"] == "" and pred["mode"] is None and pred["model_attempted"] is False
    assert pred["action"] is None


def test_direct_prompt_can_never_include_a_gold_field():
    system = "Chỉ dẫn"
    row = {"messages": [{"role": "system", "content": system},
                        {"role": "user", "content": json.dumps(dict(cau_hoi=CASE["question"],
                         ngay_ap_dung=CASE["as_of"], can_cu_truy_xuat=""))}],
           "id": CASE["id"], "family_id": CASE["family_id"], "context": [], "evidence_tokens": 0,
           "prompt_tokens": 200, "max_tokens": 2048, "input_issue": None}
    check = lambda: collect.validate_direct(row, CASE, "C0", matrix.digest(system.encode()))
    check()
    payload = json.loads(row["messages"][1]["content"])
    for replacement in ({**payload, "gold": True}, {**payload, "cau_hoi": "Đã thay."},
                        {**payload, "can_cu_truy_xuat": "Nguồn khác"}):
        row["messages"][1]["content"] = json.dumps(replacement)
        with pytest.raises(ValueError):
            check()


def test_real_worker_identity_bound_to_inventory_and_adapter():
    inventory = {name: {"size": 7, "sha256": "a"*64} for name in worker.BASE_FILES}
    pins = collect.expected_pins({"files": inventory})
    observed = {**pins, "software_sha256": "f"*64, "worker_container_id": "ta-abcdefghijk"}
    collect.validate_identity(observed, pins)
    for k in pins:
        with pytest.raises(ValueError):
            collect.validate_identity({**observed, k: "d"*64}, pins)
    with pytest.raises(ValueError):
        collect.validate_identity({**observed, "worker_container_id": "offline-stub"}, pins)


@pytest.mark.parametrize("change", [
    {"seed": 3408}, {"request_id": "wrong"}, {"attempt": 2}, {"attempt": True},
    {"generated_tokens": 2049}, {"prompt_tokens": 6145}, {"observed_revision": "b"*40},
    {"observed_adapter_sha256": "d"*64}, {"finish_reason": "invalid"}, {"software_sha256": "c"*64},
])
def test_observed_rpc_must_match_request(change):
    rid = str(uuid4())
    observed = {"observed_revision": worker.REVISION, "observed_adapter_sha256": None,
                "software_sha256": "f"*64, "worker_container_id": "ta-abcdefghijk"}
    reply = {**observed, "request_id": rid, "attempt": 1, "seed": 3407, "text": "Lời giải.",
             "prompt_tokens": 120, "generated_tokens": 20, "finish_reason": "stop"}
    rpc = collect.Session(observed, 3407, lambda *args: {**reply, **change})
    with pytest.raises(ValueError):
        rpc.generate(rid, 1, MESSAGES, 2048)
    assert not rpc.calls


def test_offline_run_keeps_failure_and_cannot_be_scored_as_live(tmp_path):
    fixture = collect.Session.offline("C2", 3407)
    row = trace(final=None, status="error", http=503, answer_source=None, citations=[])
    for index, stage in enumerate(("draft", "repair"), 1):
        row[stage] = fixture.generate(row["request_id"], index, MESSAGES, 2048)[0]
    runtime = {"arm": "C2", "origin": "offline", "seed": 3407}
    report = collect.write_results(tmp_path, runtime, [CASE], [row], fixture)
    assert report["simulation"] is True and report["http"] == {"503": 1}
    obs = json.loads((tmp_path / "observations.jsonl").read_bytes())
    assert obs["simulation"] is True and obs["origin"] == "offline" and obs["model_attempts"] == 2
    assert "Nguồn" not in str(obs) and "Câu hỏi." not in str(obs)
    for stage in matrix.STAGES:
        pred = json.loads((tmp_path / f"{stage}.predictions.jsonl").read_bytes())
        assert matrix.digest(json_bytes(pred)) == obs[stage + "_sha256"]
    # Exercise the matrix path with otherwise present files, so it rejects the offline runtime itself.
    files = {"runtime": matrix.pin_evidence(tmp_path / "runtime.json"),
             "observations": matrix.pin_evidence(tmp_path / "observations.jsonl"),
             **dict.fromkeys(matrix.STAGES)}
    proof = {"p18": {}, "dispatch_sha256": "a"*64, "scoring_sha256": "b"*64, "seed": 3407}
    (tmp_path / "provenance.json").write_bytes(json_bytes(proof))
    files["provenance"] = matrix.pin_evidence(tmp_path / "provenance.json")
    with pytest.raises(ValueError, match="runtime"):
        matrix._variant(tmp_path, "C2", files, {}, "a"*64, {"cohort_sha256": "b"*64}, 3407, {})


def test_no_observations_for_unreceipted_calls(tmp_path):
    fixture = collect.Session.offline("C2", 3407)
    with pytest.raises(ValueError, match="attempt"):
        collect.write_results(tmp_path, {"arm": "C2", "origin": "offline"}, [CASE], [trace()], fixture)


def test_reject_missing_or_fixture_baseline_before_modal(tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    with pytest.raises(OSError, match="manifest.json"):
        collect.check_baseline(results, {})
    (results / "manifest.json").write_bytes(json_bytes({"live_binding": None}))
    (results / "report.json").write_bytes(json_bytes({"fixture": True}))
    (results / "observations.jsonl").write_bytes(b"\n")
    for name in matrix.P18_RECEIPTS.values():
        (tmp_path / name).write_bytes(json_bytes({}))
    with pytest.raises(ValueError, match="dedicated live binding"):
        collect.check_baseline(results, {})


def test_wrong_profile_or_insufficient_budget_never_starts_worker(monkeypatch, tmp_path):
    monkeypatch.setenv("MODAL_PROFILE", "public")
    monkeypatch.setenv("MODAL_ENVIRONMENT", "main")
    with pytest.raises(ValueError, match="dedicated"):
        asyncio.run(collect.live_run(tmp_path, tmp_path, 3407, "21", {}, pytest.fail))
    with pytest.raises(ValueError, match="Spending"):
        collect.lease_seconds("16.808", "5")
    with pytest.raises(ValueError):
        collect.lease_seconds("0", "0.4")
    assert collect.lease_seconds("0.2", "20") == worker.MAX_LEASE


def test_rehearsal_has_no_way_to_select_a_paid_job():
    with pytest.raises(SystemExit):
        collect.parse(["offline", "--arm", "C0", "--package", ".", "--manifest-sha256", "a"*64,
                       "--home", ".", "--output", "out", "--credits-left", "20"])


def test_live_run_rejects_missing_receipts():
    from types import SimpleNamespace
    with pytest.raises(ValueError, match="adapter"):
        collect.adapter_options(SimpleNamespace(arm="C3", adapter_receipt=None, adapter_pin=None))
    with pytest.raises(ValueError, match="adapter"):
        collect.adapter_options(SimpleNamespace(arm="C1", adapter_receipt="extra", adapter_pin="a"*64))
    assert collect.adapter_options(SimpleNamespace(arm="C2", adapter_receipt=None, adapter_pin=None)) == {}


def test_attempt_without_a_worker_result_invalidates_comparison():
    def timeout(*args):
        raise TimeoutError
    session = collect.Session({}, 3407, timeout)
    with pytest.raises(TimeoutError):
        session.generate(str(uuid4()), 1, MESSAGES, 2048)
    assert not session.calls


@pytest.mark.parametrize("outcome", ["ok", "forced", "still_running", "lower_bill", "busy", "lost_stop",
                                     "time_limit", "ambiguous", "over_limit", "no_bill", "wrong_id",
                                     "capped", "capped_budget_stop"])
def test_bound_collection_and_provider_teardown(tmp_path, monkeypatch, outcome):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    monkeypatch.setenv("MODAL_PROFILE", worker.WORKSPACE)
    monkeypatch.setenv("MODAL_ENVIRONMENT", worker.ENVIRONMENT)
    inventory = {"files": {name: {"sha256": "a"*64, "size": 42} for name in worker.BASE_FILES}}
    monkeypatch.setattr(worker, "read_inventory", lambda *_: inventory)
    observed = {**collect.expected_pins(inventory), "software_sha256": "b"*64,
                "worker_container_id": "ta-abcdefghijk"}
    events, records = [], []
    monkeypatch.setattr(collect.modal_p18, "list_research_apps", lambda: records.copy())
    monkeypatch.setattr(collect, "POLL_DELAY", 0)
    if outcome == "busy":
        records.append(dict(description="other", app_id="ap-notours000000", state="deployed", tasks="0"))

    class FakeApp:
        app_id = "ap-abc1234567890"

        def __init__(self, name, include_source, tags):
            assert name == "vietlaw-d80-research-" + tags["vietlaw-d80-run"] and include_source is False
            self.name = name
            self.run = SimpleNamespace(aio=self.enter)
            self.stop = SimpleNamespace(aio=self.finish)

        @asynccontextmanager
        async def enter(self, *, detach, environment_name):
            assert environment_name == worker.ENVIRONMENT and detach is False
            events.append("start")
            records.append(dict(description=self.name, app_id=self.app_id, state="ephemeral", tasks="1"))
            if outcome == "time_limit":
                raise TimeoutError()
            yield

        async def finish(self):
            events.append("stop")
            if outcome != "still_running":
                records[0].update(state="stopped", tasks="0")
            if outcome == "ambiguous":
                records.append(records[0].copy())
            if outcome == "wrong_id":
                records[0]["app_id"] = "ap-xyz9876543210"
            if outcome == "lost_stop":
                raise ConnectionError("response lost")

    metered_before = "16.75" if outcome == "capped_budget_stop" else "0.20"
    cap_options = {"max_lease_seconds": 5900, "limit_worker_resources": True} if outcome.startswith("capped") else {}
    recorded_options = {}
    loop_deadlines = []
    original_timeout_at = asyncio.timeout_at

    def observe_deadline(deadline):
        loop_deadlines.append(deadline - asyncio.get_running_loop().time())
        return original_timeout_at(deadline)

    if cap_options:
        monkeypatch.setattr(asyncio, "timeout_at", observe_deadline)
    last = {"lower_bill": "0.19", "over_limit": "16.91"}.get(outcome, "0.21")
    updates = [SimpleNamespace(metered_cost=metered_before),
               OSError() if outcome == "no_bill" else SimpleNamespace(metered_cost=last)]
    workspace = SimpleNamespace(hydrate=SimpleNamespace(aio=AsyncMock()), name=worker.WORKSPACE,
                                billing=SimpleNamespace(summary=SimpleNamespace(aio=AsyncMock(side_effect=updates))))
    modal = SimpleNamespace(Workspace=SimpleNamespace(from_context=lambda: workspace), App=FakeApp)
    monkeypatch.setitem(sys.modules, "modal", modal)
    identity = SimpleNamespace(remote=SimpleNamespace(aio=AsyncMock(return_value=observed)))
    def record_register(*_, **kwargs):
        recorded_options.update(kwargs)
        if outcome == "capped":
            actual_wall_time = worker.time.time
            monkeypatch.setattr(worker.time, "time", lambda: actual_wall_time() - 600)
            assert kwargs["expires"] - worker.time.time() > 6400
        return lambda: SimpleNamespace(identity=identity)

    monkeypatch.setattr(worker, "register", record_register)

    def operate(context):
        assert context.identity == observed
        if outcome == "forced":
            raise RuntimeError("forced")
        return 42

    task = collect.live_run(tmp_path, tmp_path, 3407, "10.0", {}, operate, **cap_options)
    if outcome in ("ok", "lost_stop", "capped"):
        assert asyncio.run(task) == 42
    else:
        with pytest.raises((RuntimeError, ValueError, TimeoutError)):
            asyncio.run(task)
    if outcome in ("busy", "capped_budget_stop"):
        assert not recorded_options
        assert events == [] and not (tmp_path / "reservation.json").exists()
        return
    assert events == ["start", "stop"]
    close = json.loads((tmp_path / "close.json").read_bytes())
    assert close["stop_confirmed"] == (outcome not in {"ambiguous", "still_running", "wrong_id"})
    assert close["operator_check_required"] == (outcome in {
        "ambiguous", "still_running", "wrong_id", "lower_bill", "no_bill", "over_limit"})
    assert (close["failure"] is not None) == (outcome in {"forced", "time_limit"})
    reservation = json.loads((tmp_path / "reservation.json").read_bytes())
    if outcome == "capped":
        assert reservation["checked_credits"] == "10.0" and reservation["seconds"] == 5900
        assert reservation["max_lease_seconds"] == 5900
        assert reservation["worker_limits"] == {"cpu_cores": 2, "memory_mib": 12288}
        assert recorded_options["expires"] == reservation["expires_at_unix"]
        assert recorded_options["limit_worker_resources"] is True
        assert 5838 < loop_deadlines[0] <= 5840
    else:
        assert "max_lease_seconds" not in reservation and "worker_limits" not in reservation
    if outcome == "ok":
        assert close["tasks"] == 0 and close["metered_delta_subject_to_lag"] == "0.01"


def test_interrupted_collection_preserves_only_verified_cases(tmp_path):
    from types import SimpleNamespace
    first = trace(draft=None, repair=None, model_attempts=0)
    second = trace()
    session = SimpleNamespace(simulation=False, calls={}, identity={})
    with pytest.raises(ValueError, match="attempt"):
        collect.write_results(tmp_path, {"arm": "C2", "origin": "modal_l4"}, [CASE, CASE],
                              iter([first, second]), session)
    assert json.loads((tmp_path / "observations.jsonl").read_bytes())["request_id"] == first["request_id"]
    assert json.loads((tmp_path / "final.predictions.jsonl").read_bytes())["answer"] == first["final"]
    assert not (tmp_path / "collection.json").exists()


def test_lease_covers_slow_sequential_bf16_and_preserves_shutdown_budget():
    assert collect.lease_seconds("0.20", "29") == 7200
    assert collect.lease_seconds("0", "1.35") == 3600
    assert collect.lease_seconds("16.7", "7") == 7200
    with pytest.raises(ValueError):
        collect.lease_seconds("0.20", "0.42")


@pytest.mark.parametrize("cap", [True, 570, 7201, "5900", 5900.5])
def test_invalid_wall_time_cap_is_rejected(cap):
    with pytest.raises(ValueError, match="max lease"):
        collect.lease_seconds("0.2", "20", max_seconds=cap)


def test_wall_time_cap_preserves_actual_credit_and_stricter_headroom():
    assert collect.lease_seconds("0.2", "20", max_seconds=5900) == 5900
    assert collect.lease_seconds("0", "1.35", max_seconds=5900) == 3600
    assert collect.lease_seconds("15.458", "20", max_seconds=5900) == 3600
    assert collect.lease_seconds("16.7", "20") == 7200
    with pytest.raises(ValueError, match="startup and shutdown"):
        collect.lease_seconds("16.7", "20", max_seconds=5900)


def test_live_cli_exposes_independent_cap_and_resource_flags():
    opts = ["--arm", "C2", "--package", ".", "--manifest-sha256", "a" * 64,
            "--home", ".", "--output", "out"]
    args = collect.parse(["live", *opts, "--inventory", ".", "--credits-left", "20",
                          "--p18-results", ".", "--max-lease-seconds", "5900", "--limit-worker-resources"])
    assert args.max_lease_seconds == 5900 and args.credits_left == "20" and args.limit_worker_resources
    with pytest.raises(SystemExit):
        collect.parse(["offline", *opts, "--max-lease-seconds", "5900"])
    with pytest.raises(SystemExit):
        collect.parse(["live", *opts, "--inventory", ".", "--credits-left", "20",
                       "--p18-results", ".", "--max-lease-seconds", "570"])
