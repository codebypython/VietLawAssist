import time
from datetime import date
from uuid import uuid4

import pytest

from research.v3.unified import heldout_live as live, heldout_runner as runner


PINS = dict(zip(("C2", "C3", "C4", "AWQ"), (x * 64 for x in "1234"), strict=True))
PACKAGE = "5" * 64
SELECTION = "6" * 64


def lock():
    return runner.BatchLock(
        seal_sha256="7" * 64, t80_sha256="8" * 64, s32_sha256="9" * 64, arm="C2",
        research_runtimes={k: PINS[k] for k in ("C2", "C3", "C4")},
        serving_runtime_sha256=PINS["AWQ"], serving_comparison_sha256=SELECTION,
        development_sha256="a" * 64, scope="live",
    )


class BoundFixture:
    def __init__(self, label):
        self.identity = live.Identity(
            variant=label, runtime_sha256=PINS[label], manifest_sha256=PACKAGE,
            workspace="vietlawassist-research", environment="vla-v3-staging" if label == "AWQ" else "vla-v3-research",
            app_id="ap-exampleboard012" + label, expires=int(time.time()) + 600,
        )
        self.calls = []
        self.histories = {}
        self.mutator = lambda x: x

    def authenticate(self):
        return self.identity

    def submit(self, request):
        self.calls.append(request.model_dump(mode="json"))
        response = runner.DispatchObservation(
            request_id=request.request_id, runtime_sha256=self.identity.runtime_sha256,
            status="completed", http_status=200, final={"answer": "Kết quả giả."},
            account_sha256=None if request.account_alias is None else "b" * 64,
        )
        return self.identity, self.mutator(response)

    def install_history(self, account_alias, turns):
        self.histories[account_alias] = tuple(turns)
        return self.identity

    def read_own_history(self, account_alias):
        return self.identity, runner.ObservedHistory(
            runtime_sha256=self.identity.runtime_sha256, account_sha256="b" * 64,
            values=[turn.assistant for turn in self.histories.get(account_alias, [])],
        )


def request(label="C2"):
    return runner.DispatchRequest(
        request_id=str(uuid4()), runtime_sha256=PINS[label], question="Câu hỏi giả để kiểm.",
        as_of=date(2025, 6, 1), account_alias=None,
    )


def setup():
    drivers = {label: BoundFixture(label) for label in PINS}
    return live.VerifiedTransport(bindings=drivers, lock=lock(), manifest_sha256=PACKAGE), drivers


def test_pin_request_before_dispatch_and_never_retry():
    transport, drivers = setup()
    req = request()
    assert transport.submit(req).request_id == req.request_id
    with pytest.raises(ValueError, match="already dispatched"):
        transport.submit(req)
    assert len(drivers["C2"].calls) == 1
    assert set(drivers["C2"].calls[0]) == {"request_id", "runtime_sha256", "question", "as_of", "account_alias"}
    assert not any(drivers[name].calls for name in ("C3", "C4", "AWQ"))


@pytest.mark.parametrize("mutation", [
    {"manifest_sha256": "f" * 64},
    {"environment": "main"},
    {"runtime_sha256": "f" * 64},
    {"expires": 1},
])
def test_reject_bound_driver_changes_before_send(mutation):
    transport, drivers = setup()
    old = drivers["C2"].identity
    drivers["C2"].identity = old.model_copy(update=mutation)
    with pytest.raises(ValueError):
        transport.submit(request())
    assert not drivers["C2"].calls


def test_reject_mismatched_response_and_keep_uuid_consumed():
    transport, drivers = setup()
    req = request()
    drivers["C2"].mutator = lambda result: result.model_copy(update={"request_id": str(uuid4())})
    with pytest.raises(ValueError, match="response"):
        transport.submit(req)
    with pytest.raises(ValueError, match="already dispatched"):
        transport.submit(req)
    assert len(drivers["C2"].calls) == 1


def test_history_only_in_serving_scope():
    transport, drivers = setup()
    alias = str(uuid4())
    turns = (runner.HistoryTurn(user="Hỏi giả", assistant="Đáp án giả"),)
    with pytest.raises(ValueError, match="serving"):
        transport.install_history(PINS["C3"], alias, turns)
    transport.install_history(PINS["AWQ"], alias, turns)
    assert transport.read_own_history(PINS["AWQ"], alias).values == ["Đáp án giả"]
    assert not drivers["C3"].histories


def test_checked_dispatch_validates_selection_before_opening(monkeypatch, tmp_path):
    transport, _ = setup()
    from research.v3.unified import release_check

    monkeypatch.setattr(release_check, "prepare", lambda config: (tmp_path, type("S", (), {"sha256": SELECTION}), {}, {}))
    monkeypatch.setattr(release_check, "batch_lock", lambda *args: lock())
    calls = []
    monkeypatch.setattr(release_check, "dispatch_once", lambda *a, **k: calls.append(1))
    with pytest.raises(ValueError, match="selection"):
        live.dispatch_once(
            {"manifest_sha256": PACKAGE}, "f" * 64, output=tmp_path / "result", transport=transport,
            read_key=lambda: pytest.fail("Opened key before live transport was checked"),
        )
    assert not calls


def test_reject_sse_without_terminal_identity():
    class Response:
        status_code = 200
        headers = {"content-type": "text/event-stream"}
        def iter_lines(self):
            yield 'data: {"type":"answer","content":"stub"}'
            yield 'data: [DONE]'
    with pytest.raises(ValueError, match="terminal"):
        live.sse_payload(Response(), str(uuid4()))


def test_sse_payload_reads_matching_identity_and_answer():
    rid = str(uuid4())
    class Response:
        status_code = 200
        headers = {"content-type": "text/event-stream"}
        def iter_lines(self):
            yield 'data: {"type":"answer","content":"stub"}'
            yield 'data: {"type":"telemetry","data":{"request_id":"' + rid + '"}}'
            yield 'data: [DONE]'
    assert live.sse_payload(Response(), rid)["answer"] == "stub"


def test_serving_gateway_with_packaged_portal():
    import os
    from pathlib import Path
    import subprocess
    import sys

    if not os.environ.get("VLA_STAGE_PACKAGE"):
        pytest.skip("Set VLA_STAGE_PACKAGE and VLA_STAGE_PACKAGE_SHA256 to the verified V3 bundle")
    subprocess.run([sys.executable, "-B", str(Path(__file__).resolve())], check=True, timeout=90)


def _exercise_serving_gateway(monkeypatch):
    import os
    from pathlib import Path
    from research.v3.unified import heldout_portal

    package = os.environ.get("VLA_STAGE_PACKAGE")
    if not package:
        pytest.skip("Set VLA_STAGE_PACKAGE and VLA_STAGE_PACKAGE_SHA256 to the verified V3 bundle")
    pin = os.environ["VLA_STAGE_PACKAGE_SHA256"]
    calls = []

    async def invoke(payload):
        calls.append(payload["stage_load_request_id"])
        yield "Pháp luật là các quy tắc xử sự chung do nhà nước ban hành hoặc thừa nhận và bảo đảm thực hiện."
        yield {"finish_reason": "stop"}

    # No live binding exists in the synthetic exercise. The Portal itself
    # and its corpus still load from the fully verified deployment bundle.
    monkeypatch.setattr(heldout_portal.stage_binding, "verify", lambda *a, **k: None)
    with heldout_portal.serving_gateway(
        Path(package), pin, PINS["AWQ"], Path("synthetic"), lock_path=None, lock_sha256=None,
        requirements=None, retention=None, retention_sha256=None, invoke=invoke,
        app_id="ap-localexampleA123", expires=int(time.time()) + 600,
    ) as gateway:
        synthetic = request("AWQ").model_copy(update={"question": "Trình bày khái niệm pháp luật."})
        identity, result = gateway.submit(synthetic)
        assert result.request_id == synthetic.request_id
        assert result.runtime_sha256 == identity.runtime_sha256 == PINS["AWQ"]
        assert result.status == "completed"
        assert result.draft and result.final and calls
        for number in range(8):
            owner, visitor = str(uuid4()), str(uuid4())
            marker = f"VLA_{number:016x}"
            gateway.install_history(owner, (runner.HistoryTurn(user="Chủ sở hữu", assistant=marker),))
            _, owner_history = gateway.read_own_history(owner)
            _, visitor_start = gateway.read_own_history(visitor)
            _, seen = gateway.submit(request("AWQ").model_copy(update={
                "question": "Xin chào!", "account_alias": visitor,
            }))
            _, visitor_end = gateway.read_own_history(visitor)
            assert seen.status == "completed", (number, seen.status, seen.http_status)
            assert any(marker in value for value in owner_history.values)
            assert owner_history.account_sha256 != visitor_start.account_sha256
            assert visitor_start.account_sha256 == seen.account_sha256 == visitor_end.account_sha256
            assert visitor_start.values == []
            assert all(marker not in value for value in visitor_end.values)


def _exercise_research_gateway():
    import os
    from pathlib import Path
    from research.v3.unified import dev_collect, heldout_portal, stage_bundle

    package = Path(os.environ["VLA_STAGE_PACKAGE"])
    pin = os.environ["VLA_STAGE_PACKAGE_SHA256"]
    inventory = package.parent / "matrix-prep-005/worker/inventory.json"
    if not inventory.is_file():
        return
    expected = dev_collect.expected_pins(
        dev_collect.worker.read_inventory(inventory, dev_collect.INVENTORY),
    )
    identity = {**expected, "software_sha256": "b" * 64, "worker_container_id": "ta-fixtureexample123"}
    calls = []

    def simulate_rpc(request_id, attempt, messages, max_tokens, seed):
        calls.append(request_id)
        return {**identity, "request_id": request_id, "attempt": attempt, "seed": seed,
                "prompt_tokens": 512, "generated_tokens": 61, "finish_reason": "stop",
                "text": "Pháp luật là các quy tắc xử sự chung do nhà nước ban hành hoặc thừa nhận và bảo đảm thực hiện."}

    session = dev_collect.Session(identity, 3407, simulate_rpc)
    manifest = stage_bundle.verify(package, pin)
    runtime = dev_collect.pin(dev_collect.runtime("C2", manifest, session))
    with heldout_portal.research_gateway(
        package, pin, runtime, "C2", session=session, app_id="ap-exampleBF16test0",
        expires=int(time.time()) + 600, inventory=inventory,
    ) as gateway:
        req = request().model_copy(update={"runtime_sha256": runtime, "question": "Trình bày khái niệm pháp luật."})
        observed, response = gateway.submit(req)
        assert response.status == "completed"
        assert response.draft and response.final and observed.runtime_sha256 == runtime
        assert calls and set(calls) == {req.request_id}
        q = request().model_copy(update={"runtime_sha256": runtime, "question": "Xin chào!"})
        assert gateway.submit(q)[1].status == "completed"
        assert q.request_id not in calls
        assert session.calls == {}




def test_awq_audit_reconciles_each_portal_call_with_independent_worker_admission(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from research.v3.unified import heldout_portal, serve_collect

    def attempt(ordinal):
        return dict(
            attempt=ordinal, rpc_id=str(uuid4()), temperature=.05, max_tokens=2048,
            prompt_sha256="a" * 64, started_ms=1000, ended_ms=1200,
            finish_reason="stop", error=None,
        )

    first, repair, last = attempt(1), attempt(2), attempt(1)
    process = "a" * 32
    task = "ta-fixtureworker1234"
    journal = {
        "boots": [{
            "task_id": task, "process_id": process, "task_started_ms": 100,
            "started_ms": 200, "ready_ms": 300, "stopped_ms": 2200,
        }],
        "admissions": [
            {"request_id": row["rpc_id"], "process_id": process, "admitted_ms": 1100}
            for row in (first, repair, last)
        ],
    }
    gateway = SimpleNamespace(rpc_receipts=[[first, repair], [], [last]], identity=SimpleNamespace(expires=42))

    async def read(_worker, _volume, _nonce, traces, _retention, expires):
        assert expires == 42
        assert [len(trace["attempt_receipts"]) for trace in traces] == [2, 0, 1]
        return journal

    monkeypatch.setattr(serve_collect, "_worker_evidence", read)
    audit = heldout_portal.ServingPortal.verify_awq_admissions
    kwargs = dict(worker=None, volume=None, nonce="a" * 12, retention=60)
    assert asyncio.run(audit(gateway, **kwargs)) == journal
    journal["admissions"].pop()
    with pytest.raises(ValueError, match="Missing"):
        asyncio.run(audit(gateway, **kwargs))


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as patch:
        _exercise_serving_gateway(patch)
    _exercise_research_gateway()
