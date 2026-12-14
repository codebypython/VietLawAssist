"""Use the pinned V3 ASGI backend and private worker handles for the held-out transport."""
from __future__ import annotations

from collections import defaultdict, deque
from contextlib import contextmanager
import hmac
from itertools import cycle
import json
from pathlib import Path
from secrets import token_bytes, token_urlsafe
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from . import dev_collect, dev_trace, modal_stage, serve_collect, stage_binding, stage_bundle
from .heldout_live import Identity, NEXT_REQUEST_SECONDS, TIMEOUT_CODES, _alias, sse_payload
from .heldout_runner import DispatchObservation, ObservedHistory


def _environment(package, manifest):
    runtime = package.resolve() / "webroot"
    env = {key: str(runtime / value.removeprefix("/root/")) if value.startswith("/root/") else value
           for key, value in manifest["runtime"]["env"].items()}
    return runtime, env


def _assert_module(runtime, component):
    module = sys.modules[component.__module__]
    if not Path(module.__file__).resolve().is_relative_to(runtime):
        raise ValueError("Portal or backend was not imported from the verified package")


def _project(identity, request, status, payload, trace, *, account=None):
    """Keep only independently gradeable predictions and discard all source prompts."""
    if not isinstance(payload, dict):
        raise ValueError("Invalid response from the private evaluation backend")
    telemetry = payload.get("telemetry")
    if not isinstance(telemetry, dict):
        telemetry = {}
    attempts = len(trace.attempts)
    base_revision = modal_stage.GPU_REVISION if identity.variant == "AWQ" else dev_collect.worker.REVISION
    if telemetry:
        if telemetry.get("request_id") != request.request_id or telemetry.get("model_attempted") is not bool(attempts):
            raise ValueError("Observed model attempts or request UUID differ from backend telemetry")
        if attempts and telemetry.get("model_revision") != base_revision:
            raise ValueError("Observed model revision differs from backend telemetry")
    info = payload.get("error")
    code = info.get("code") if isinstance(info, dict) else payload.get("code")
    row = dev_trace.observation({
        "id": request.request_id, "family_id": request.request_id, "mode": "AUTO",
        "as_of": request.as_of.isoformat(),
    }, request.request_id, status, payload, trace.attempts, trace.context, trace.solver_result)
    if status == 429:
        outcome = "rate_limited"
    elif code in TIMEOUT_CODES or status in (408, 504):
        outcome = "timeout"
    elif status != 200 or code:
        outcome = "error"
    elif not telemetry or not isinstance(row["final"], str) or not row["final"].strip():
        raise ValueError("No authenticated terminal response")
    else:
        outcome = "completed"
    outputs = {}
    for stage in ("draft", "repair", "final"):
        if stage == "final" and outcome != "completed":
            continue
        projected = dev_collect.prediction(row, stage)
        if projected is not None:
            projected.pop("id")
            projected["model_revision"] = base_revision
            outputs[stage] = projected
    return DispatchObservation(
        request_id=request.request_id, runtime_sha256=identity.runtime_sha256,
        status=outcome, http_status=status, account_sha256=account, **outputs,
    )


def _submit_body(request, *, streams, session_id=None):
    return {
        "request_id": request.request_id, "query": request.question, "as_of": request.as_of.isoformat(),
        "archetype_mode": "AUTO", "stream": streams,
        **({"session_id": session_id} if session_id is not None else {}),
    }


class ResearchPortal:
    def __init__(self, identity, client, trace, session):
        self.identity = identity
        self.client = client
        self.trace = trace
        self.session = session

    def authenticate(self):
        return self.identity

    def submit(self, request):
        if request.account_alias is not None:
            raise ValueError("Account fixtures require the Portal")
        self.trace.begin(request.request_id)
        try:
            response = self.client.post("/api/v1/chat", json=_submit_body(request, streams=False))
            if self.trace.failure:
                raise ValueError("The research RPC did not meet its runtime contract")
            try:
                payload = response.json()
            except ValueError:
                if response.status_code < 400:
                    raise ValueError("Invalid JSON response from the research backend") from None
                payload = {}
            if not isinstance(payload, dict):
                raise ValueError("Invalid JSON response from the research backend")
            if payload.get("request_id") != request.request_id and response.status_code == 200:
                raise ValueError("The research backend returned the wrong UUID")
            return self.identity, _project(self.identity, request, response.status_code, payload, self.trace)
        finally:
            self.trace.begin(None)
            self.session.calls.pop(request.request_id, None)


@contextmanager
def research_gateway(package, manifest_sha256, runtime_sha256, arm, *, session, app_id, expires,
                     inventory, adapter=None):
    """Wrap dev_collect.live_run's Session, whose generation checks every Modal receipt."""
    from fastapi.testclient import TestClient

    manifest = stage_bundle.verify(package, manifest_sha256)
    expected = dev_collect.expected_pins(dev_collect.worker.read_inventory(inventory, dev_collect.INVENTORY), adapter)
    dev_collect.validate_identity(session.identity, expected)
    computed = dev_collect.runtime(arm, manifest, session)
    if (session.simulation or session.seed != 3407 or computed["origin"] != "modal_l4"
            or dev_collect.pin(computed) != runtime_sha256):
        raise ValueError("The BF16 worker does not match the frozen D80 runtime")
    identity = Identity(
        variant=arm, runtime_sha256=runtime_sha256, manifest_sha256=manifest_sha256,
        workspace=computed["workspace"], environment=computed["environment"], app_id=app_id, expires=expires,
    )
    runtime, env = _environment(package, manifest)
    with dev_trace.package_environment(runtime, env), TemporaryDirectory(prefix="vietlaw-heldout-research-") as scratch:
        from VietLawAssist_Cloud_V2.backend.app import create_app
        from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
        from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM
        from VietLawAssist_Cloud_V2.deploy.modal_web import CAMPUS_MAX_TOKENS

        _assert_module(runtime, create_app)
        settings = CloudV2Settings(
            v3_enabled=True, v3_model_revision=dev_collect.worker.REVISION, v3_adapter_id=computed["adapter_sha256"],
            vllm_model=dev_collect.worker.REPOSITORY, sessions_db_path=Path(scratch) / "cases.sqlite",
        )

        # Session.generate checks the ordering across draft and repair. Keep its
        # journal until the complete request has finished, including error exits.
        trace = dev_trace.TraceWorker(session.generate, ThinkStreamFSM, CAMPUS_MAX_TOKENS)
        with TestClient(create_app(settings=settings, llm_client=trace), raise_server_exceptions=False) as client:
            yield ResearchPortal(identity, client, trace, session)


class MemorySnapshots:
    """Scope snapshot bytes to the evaluator process and the stated synthetic accounts."""

    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def put(self, key, blob):
        self.data[key] = blob


class ServingPortal:
    """Exercise actual Portal login, streaming, writes and authorized history reads."""

    def __init__(self, identity, client, relay, portal, cookie):
        self.identity = identity
        self.client = client
        self.relay = relay
        self.portal = portal
        self.cookie = cookie
        self.salt = token_bytes(32)
        self.sessions = {}
        self.headers = {"origin": modal_stage.ORIGIN}
        slots = tuple(str(uuid4()) for _ in range(10))
        for alias in slots:
            self._register(alias)
        self.owner_slot = slots[0]
        self.research_slots = cycle(slots[1:])
        self.admissions = defaultdict(deque)
        self.rpc_receipts = []
        self.owner = None
        self.visitor = None

    def authenticate(self):
        return self.identity

    def _register(self, alias):
        _alias(alias)
        self.client.cookies.clear()
        password = token_urlsafe(24)
        name = "Research" + uuid4().hex[:14]
        response = self.client.post("/auth/register", headers=self.headers,
                                    data={"username": name, "password": password, "confirm": password})
        token = self.client.cookies.get(self.cookie)
        self.client.cookies.clear()
        uid = self.portal._resolve_user(token) if token else None
        if response.status_code != 200 or uid not in self.portal.v3_accounts:
            raise ValueError("Synthetic account is not bound to the authenticated V3 Portal")
        if any(existing[0] == uid for existing in self.sessions.values()):
            raise ValueError("Synthetic aliases must resolve to separate accounts")
        self.sessions[alias] = uid, token
        return uid, token

    def _session(self, alias):
        uid, token = self.sessions[alias]
        if self.portal._resolve_user(token) != uid:
            raise ValueError("Serving account session identity drifted")
        headers = {**self.headers, "cookie": f"{self.cookie}={token}"}
        digest = hmac.digest(self.salt, uid.encode(), "sha256").hex()
        return uid, headers, digest

    def _json(self, path, headers):
        result = self.client.get(path, headers=headers)
        if result.status_code != 200:
            raise ValueError("Own-account history read failed")
        return result.json()

    def _drop_history(self, alias):
        _, headers, _ = self._session(alias)
        for item in self._json("/api/v1/conversations", headers)["items"]:
            result = self.client.delete(f"/api/v1/conversations/{int(item['id'])}", headers=headers)
            if result.status_code != 200:
                raise ValueError("Cannot discard a finished synthetic history")
        if self._json("/api/v1/conversations", headers)["items"]:
            raise ValueError("Synthetic history was never cleared")

    def _wait_for_slot(self, uid):
        # Restricted accepts eight new chats per authenticated account per minute.
        # The scheduler keeps its own admission times to respect the live limit.
        window = self.admissions[uid]
        now = time.monotonic()
        while window and now - window[0] >= 60:
            window.popleft()
        if len(window) == 8:
            delay = 60.05 - (now - window[0])
            if self.identity.expires - time.time() <= delay + NEXT_REQUEST_SECONDS:
                raise ValueError("Not enough lease for the next account admission")
            time.sleep(delay)
            window.popleft()
        window.append(time.monotonic())

    def install_history(self, account_alias, turns):
        self._cleanup()
        if self.owner is not None or self.visitor is not None or account_alias in self.sessions:
            raise ValueError("An isolation case is already active")
        self.sessions[account_alias] = self.sessions[self.owner_slot]
        uid, headers, _ = self._session(account_alias)
        if self._json("/api/v1/conversations", headers)["items"]:
            raise ValueError("The fixture owner has previous data")
        session = "sess_" + uuid4().hex
        store = self.portal.apps[uid].state.session_store
        for turn in turns:
            store.append_turn(session, "user", turn.user)
            store.append_turn(session, "assistant", turn.assistant)
        # Keep the visitor on the same session identifier to exercise account partitioning.
        self.owner = account_alias, session
        return self.identity

    def read_own_history(self, account_alias):
        if self.owner is None:
            raise ValueError("No isolation fixture is active")
        if account_alias != self.owner[0] and self.visitor is None:
            if account_alias in self.sessions:
                raise ValueError("Expected an unused synthetic visitor alias")
            uid, token = self.sessions[next(self.research_slots)]
            self.sessions[account_alias] = (uid, token)
            self.visitor = account_alias
        if account_alias not in {self.owner[0], self.visitor}:
            raise ValueError("History alias is outside the current isolation fixture")
        _, headers, digest = self._session(account_alias)
        values = []
        rows = self._json("/api/v1/conversations", headers)["items"]
        if len(rows) > 2:
            raise ValueError("Unexpected previous synthetic history")
        for item in rows:
            row = self._json(f"/api/v1/conversations/{int(item['id'])}", headers)
            values.extend(json.dumps(turn, ensure_ascii=False) for turn in row["turns"])
        history = ObservedHistory(runtime_sha256=self.identity.runtime_sha256, account_sha256=digest, values=values)
        return self.identity, history

    def _cleanup(self):
        if self.owner is not None and self.visitor is not None:
            self._drop_history(self.owner[0])
            self._drop_history(self.visitor)
            del self.sessions[self.owner[0]]
            del self.sessions[self.visitor]
            self.owner = self.visitor = None

    def submit(self, request):
        if request.account_alias is None:
            self._cleanup()
            alias, session = next(self.research_slots), None
        elif self.owner is not None and self.visitor == request.account_alias:
            alias, session = self.visitor, self.owner[1]
        else:
            raise ValueError("Unexpected authenticated visitor")
        uid, headers, digest = self._session(alias)
        self._wait_for_slot(uid)
        self.relay.begin(request.request_id)
        try:
            with self.client.stream("POST", "/api/v1/chat", headers=headers,
                                    json=_submit_body(request, streams=True, session_id=session)) as response:
                payload = sse_payload(response, request.request_id)
                status = response.status_code
            if self.relay.failure:
                raise ValueError("The AWQ RPC did not meet its runtime contract")
            self.rpc_receipts.append([
                {key: value for key, value in attempt.items() if key != "text"}
                for attempt in self.relay.attempts
            ])
            return self.identity, _project(self.identity, request, status, payload, self.relay, account=digest)
        finally:
            self.relay.begin(None)
            if request.account_alias is None:
                self._drop_history(alias)

    async def verify_awq_admissions(self, *, worker, volume, nonce, retention):
        """Read the worker's independent journal before closing an attached staging lease."""
        traces = [{"attempt_receipts": attempts} for attempts in self.rpc_receipts]
        calls = serve_collect._attempts(traces)
        if len(calls) > 90:
            raise ValueError("AWQ lease exceeded the worker journal limit")
        observed = await serve_collect._worker_evidence(
            worker, volume, nonce, traces, retention, self.identity.expires,
        )
        serve_collect._worker_calls(observed, calls)
        return observed


@contextmanager
def serving_gateway(package, manifest_sha256, runtime_sha256, binding_path, *,
                    lock_path, lock_sha256, requirements, retention, retention_sha256,
                    invoke, app_id, expires):
    """Connect the exact AWQ worker stream held by the authenticated staging controller."""
    from starlette.testclient import TestClient

    stage_binding.verify(binding_path, runtime_sha256, package=package, manifest_sha256=manifest_sha256,
                         lock=lock_path, lock_sha256=lock_sha256, requirements=requirements,
                         retention=retention, retention_sha256=retention_sha256)
    manifest = stage_bundle.verify(package, manifest_sha256)
    identity = Identity(variant="AWQ", runtime_sha256=runtime_sha256, manifest_sha256=manifest_sha256,
                        workspace=modal_stage.WORKSPACE, environment=modal_stage.ENVIRONMENT,
                        app_id=app_id, expires=expires)
    runtime, env = _environment(package, manifest)
    env.update(
        VIETLAW_V3_ACCOUNTS=",".join(f"pilot{index}" for index in range(1, 11)),
        VIETLAW_V3_MODEL_REVISION=modal_stage.GPU_REVISION,
    )
    with dev_trace.package_environment(runtime, env):
        from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM
        from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE, Portal

        _assert_module(runtime, Portal)

        def visible(text):
            fsm = ThinkStreamFSM()
            return "".join(piece for channel, piece in fsm.feed(text) + fsm.flush() if channel == "answer")

        relay = serve_collect.Relay(invoke, visible)
        portal = Portal(runtime, modal_stage.ORIGIN, relay, expires, MemorySnapshots(), campus=True)
        with TestClient(portal, base_url=modal_stage.ORIGIN, raise_server_exceptions=False) as client:
            yield ServingPortal(identity, client, relay, portal, COOKIE)
