"""Connect a single evaluation claim to four private, pre-verified runtimes."""
from __future__ import annotations

from collections.abc import Mapping
import time
from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import Field

from .comparison_contract import Contract, SHA
from .heldout_runner import BatchLock, DispatchObservation, DispatchRequest, HistoryTurn, ObservedHistory, RESEARCH_ARMS
from .judge_schema import strict_json

RESEARCH_WORKSPACE = "vietlawassist-research"
ENVIRONMENT = {"C2": "vla-v3-research", "C3": "vla-v3-research", "C4": "vla-v3-research",
               "AWQ": "vla-v3-staging"}
NEXT_REQUEST_SECONDS = 150
MAX_LEASE_SECONDS = 2400
MAX_EVENTS = 8192
MAX_EVENT_CHARS = 512_000
MAX_STREAM_CHARS = 2_000_000
TIMEOUT_CODES = {"LLM_TIMEOUT", "TIMEOUT"}


class Identity(Contract):
    variant: Literal["C2", "C3", "C4", "AWQ"]
    runtime_sha256: SHA
    manifest_sha256: SHA
    workspace: Literal["vietlawassist-research"]
    environment: Literal["vla-v3-research", "vla-v3-staging"]
    app_id: Annotated[str, Field(pattern=r"^ap-[A-Za-z0-9]{12,64}$")]
    expires: Annotated[int, Field(gt=0)]


class Gateway(Protocol):
    """An authenticated private function or an in-process adapter to its bound handle."""

    def authenticate(self) -> Identity: ...
    def submit(self, request: DispatchRequest) -> tuple[Identity, DispatchObservation]: ...
    def install_history(self, account_alias: str, turns: tuple[HistoryTurn, ...]) -> Identity: ...
    def read_own_history(self, account_alias: str) -> tuple[Identity, ObservedHistory]: ...


def _identity(document):
    try:
        return Identity.model_validate(document.model_dump(mode="python"))
    except (AttributeError, ValueError):
        raise ValueError("Invalid private runtime identity") from None


def _alias(value):
    try:
        if not isinstance(value, str) or str(UUID(value, version=4)) != value:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("Invalid synthetic account alias") from None


class VerifiedTransport:
    """Freeze server identities before the key is read, and accept each UUID at most once."""

    def __init__(self, *, bindings: Mapping[str, Gateway], lock: BatchLock, manifest_sha256: str):
        self.lock = BatchLock.model_validate(lock.model_dump(mode="python"))
        self.manifest_sha256 = manifest_sha256
        self.bindings = dict(bindings)
        self.pins = {**self.lock.research_runtimes, "AWQ": self.lock.serving_runtime_sha256}
        if set(self.bindings) != set(self.pins):
            raise ValueError("Transport needs all four locked runtimes")
        self.labels = {pin: label for label, pin in self.pins.items()}
        self.identities = {label: self._read(label) for label in self.pins}
        if len({row.app_id for row in self.identities.values()}) != len(self.pins):
            raise ValueError("Runtime applications must be independent")
        self.sent = set()

    def _read(self, label):
        observed = _identity(self.bindings[label].authenticate())
        if (observed.variant != label or observed.runtime_sha256 != self.pins[label]
                or observed.manifest_sha256 != self.manifest_sha256
                or observed.workspace != RESEARCH_WORKSPACE or observed.environment != ENVIRONMENT[label]
                or not NEXT_REQUEST_SECONDS < observed.expires - time.time() <= MAX_LEASE_SECONDS):
            raise ValueError("Unbound or expired private runtime")
        return observed

    def verify(self, lock: BatchLock, manifest_sha256: str):
        if self.lock != lock or self.manifest_sha256 != manifest_sha256 or self.sent:
            raise ValueError("Transport was not prepared for this unused selection")
        for label in self.pins:
            self._check(label)

    def _check(self, label):
        current = self._read(label)
        if current != self.identities[label]:
            raise ValueError("Private runtime identity changed")
        return current

    def _history_gateway(self, runtime_sha256, account_alias):
        _alias(account_alias)
        if runtime_sha256 != self.pins["AWQ"]:
            raise ValueError("History fixtures require the serving runtime")
        return self._check("AWQ"), self.bindings["AWQ"]

    def submit(self, request):
        request = DispatchRequest.model_validate(request.model_dump(mode="python"))
        if request.request_id in self.sent:
            raise ValueError("Request UUID was already dispatched")
        label = self.labels.get(request.runtime_sha256)
        if label is None:
            raise ValueError("The runtime pin is outside the frozen selection")
        if request.account_alias is not None:
            _alias(request.account_alias)
            if label != "AWQ":
                raise ValueError("History fixtures require the serving runtime")
        current = self._check(label)
        self.sent.add(request.request_id)
        identity, result = self.bindings[label].submit(request)
        result = DispatchObservation.model_validate(result.model_dump(mode="python"))
        if (_identity(identity) != current or time.time() >= current.expires
                or result.runtime_sha256 != current.runtime_sha256 or result.request_id != request.request_id
                or (request.account_alias is not None and result.account_sha256 is None)):
            raise ValueError("Private response differs from its authenticated request binding")
        return result

    def install_history(self, runtime_sha256, account_alias, turns):
        current, gateway = self._history_gateway(runtime_sha256, account_alias)
        fixture = tuple(HistoryTurn.model_validate(row.model_dump(mode="python")) for row in turns)
        if not 1 <= len(fixture) <= 2:
            raise ValueError("Expected one or two synthetic history turns")
        if _identity(gateway.install_history(account_alias, fixture)) != current or time.time() >= current.expires:
            raise ValueError("History write differs from its authenticated binding")

    def read_own_history(self, runtime_sha256, account_alias):
        current, gateway = self._history_gateway(runtime_sha256, account_alias)
        identity, raw = gateway.read_own_history(account_alias)
        result = ObservedHistory.model_validate(raw.model_dump(mode="python"))
        if (_identity(identity) != current or time.time() >= current.expires
                or result.runtime_sha256 != current.runtime_sha256):
            raise ValueError("History read differs from its authenticated binding")
        return result


def sse_payload(response, request_id):
    """Require one end marker plus server telemetry echoing the supplied request UUID."""
    payload = {}
    if response.status_code != 200:
        return payload
    media_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "text/event-stream":
        raise ValueError("Expected the Portal streaming response")
    done = False
    characters = 0
    for ordinal, line in enumerate(response.iter_lines(), 1):
        characters += len(line)
        if ordinal > MAX_EVENTS or len(line) > MAX_EVENT_CHARS or characters > MAX_STREAM_CHARS:
            raise ValueError("Portal stream exceeded the evaluation limits")
        if not line or line.startswith(":"):
            continue
        if done or not line.startswith("data: "):
            raise ValueError("Unexpected data in Portal stream")
        if line == "data: [DONE]":
            done = True
            continue
        event = strict_json(line[6:])
        if not isinstance(event, dict):
            raise ValueError("Unexpected Portal event")
        kind = event.get("type")
        if kind == "provenance":
            if not isinstance(event.get("data"), dict):
                raise ValueError("Invalid Portal provenance")
            payload["provenance"] = event["data"]
        elif kind == "telemetry":
            if kind in payload or not isinstance(event.get("data"), dict):
                raise ValueError("Invalid Portal telemetry")
            payload[kind] = event["data"]
        elif kind == "answer":
            if kind in payload or not isinstance(event.get("content"), str):
                raise ValueError("Invalid Portal answer")
            payload[kind] = event["content"]
        elif kind == "error":
            if kind in payload or not isinstance(event.get("code"), str):
                raise ValueError("Invalid Portal error")
            payload[kind] = event
    telemetry = payload.get("telemetry", {})
    if not done or telemetry.get("request_id") != request_id:
        raise ValueError("Portal did not supply terminal request identity")
    if "answer" not in payload and "error" not in payload:
        raise ValueError("Portal did not supply a terminal result")
    payload["mode"] = telemetry.get("mode")
    return payload


def dispatch_once(config, selection_sha256, *, output, transport: VerifiedTransport, read_key):
    """Validate the connected runtimes before release_check can consume the seal."""
    from . import release_check

    archive, selection, _, _ = release_check.prepare(config)
    if selection.sha256 != selection_sha256:
        raise ValueError("The selection changed before the transport preflight")
    lock = release_check.batch_lock(archive, selection)
    transport.verify(lock, config["manifest_sha256"])

    def checked_key():
        # release_check independently repeated its archive and selection checks.
        transport.verify(lock, config["manifest_sha256"])
        return read_key()

    return release_check.dispatch_once(config, selection_sha256, output=output,
                                       transport=transport, read_key=checked_key)
