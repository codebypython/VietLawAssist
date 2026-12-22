"""Collect development traces from a verified copy of the V3 ASGI backend."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from unicodedata import normalize
from uuid import uuid4

from . import stage_bundle
from .judge_schema import MODES, strict_json

DISPATCH_FIELDS = {"id", "family_id", "question", "as_of", "mode"}
REPOSITORY = "Qwen/Qwen2.5-7B-Instruct"
APP_NAMESPACE = "VietLawAssist_Cloud_V2"
CORPUS_MODULES = {"research.v3.unified.academic", "research.v3.unified.legal_corpus"}
MAX_DISPATCH_BYTES = 32 * 1024 * 1024
ATTEMPT_CAPTURE = "visible-attempts/1"
ATTEMPT_STAGES = ("draft", "repair")
CAPTURE_STATES = {"visible", "raw_empty", "hidden_thought_only", "markup_or_whitespace", "not_received"}
AUDIT_ISSUES = {"unverified_citations", "contradicted_claim", "grounding_issue"}


def validate_cases(cases):
    identities = set()
    families = set()
    if not cases or len(cases) > 80:
        raise ValueError("Expected one to 80 development cases")
    for case in cases:
        if not isinstance(case, dict) or case.keys() != DISPATCH_FIELDS:
            raise ValueError("Dispatch must contain only the five inference fields")
        if not all(isinstance(v, str) and v.strip() for v in case.values()):
            raise ValueError("Empty or invalid dispatch field")
        if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", case["id"])
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", case["family_id"])
                or case["mode"] not in MODES
                or date.fromisoformat(case["as_of"]).isoformat() != case["as_of"]):
            raise ValueError("Invalid development identity, mode or date")
        if case["id"] in identities or case["family_id"] in families:
            raise ValueError("Repeated case or family")
        identities.add(case["id"])
        families.add(case["family_id"])
    return [dict(case) for case in cases]


def packed_data(messages):
    """Read the same serialized context that the worker receives, before repair text."""
    message = next((m for m in messages if m.get("role") == "user"), None)
    if not message:
        raise ValueError("Missing packed user message")
    packed = strict_json(message["content"])
    required = {"cau_hoi", "can_cu_truy_xuat", "ket_qua_bo_giai", "du_kien_doi_chieu"}
    if not isinstance(packed, dict) or not required <= packed.keys() or not isinstance(
        packed["can_cu_truy_xuat"], str
    ):
        raise ValueError("Missing V3 packed evidence or solver fields")
    solver = {key: packed[key] for key in ("ket_qua_bo_giai", "du_kien_doi_chieu", "gia_dinh")
              if key in packed}
    return packed["can_cu_truy_xuat"], solver


class TraceWorker:
    def __init__(self, generate, fsm_type, max_tokens, *, pool=None):
        self.pool = pool
        self.outstanding = []
        self.generate = generate
        self.fsm_type = fsm_type
        self.max_tokens = max_tokens
        self.begin(None)

    def settle(self):
        """Wait outside the Portal request for receipts already in flight.

        A cancelled request keeps its timeout outcome. Never feed late model
        text back to the Portal or reuse it as a draft or a repair.
        """
        while self.outstanding:
            self.outstanding.pop(0).result()

    def begin(self, request_id):
        if self.outstanding:
            raise RuntimeError("Outstanding generation before next trace")
        self.request_id = request_id
        self.attempts = []
        self.context = ""
        self.solver_result = None
        self.failure = None

    async def stream_chat(self, *, messages, temperature):
        attempt = None
        try:
            ordinal = len(self.attempts) + 1
            if self.request_id is None or ordinal > 2:
                raise ValueError("Unexpected model attempt")
            context, solver_result = packed_data(messages)
            if ordinal == 1:
                self.context, self.solver_result = context, solver_result
            elif (context, solver_result) != (self.context, self.solver_result):
                raise ValueError("Repair changed the packed evidence or solver result")
            prompt_sha = sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True,
                                          separators=(",", ":")).encode()).hexdigest()
            if not isinstance(temperature, (float, int)) or not math.isfinite(temperature):
                raise ValueError("Invalid runtime temperature")
            attempt = {"attempt": ordinal, "text": None, "finish_reason": None, "error": None,
                       "prompt_sha256": prompt_sha, "temperature": temperature,
                       "max_tokens": self.max_tokens}
            self.attempts.append(attempt)
            params = (self.request_id, ordinal, [dict(m) for m in messages], self.max_tokens)
            if self.pool is None:
                raw, finish_reason = await asyncio.to_thread(self.generate, *params)
            else:
                rpc = self.pool.submit(self.generate, *params)
                self.outstanding.append(rpc)
                try:
                    raw, finish_reason = await asyncio.wrap_future(rpc)
                except asyncio.CancelledError:
                    # The gateway may cancel the waiter while the GPU still runs.
                    raise
                except Exception:
                    self.outstanding.remove(rpc)
                    raise
                else:
                    self.outstanding.remove(rpc)
            if not isinstance(raw, str) or finish_reason not in (None, "stop", "length"):
                raise ValueError("Invalid worker text or finish reason")
            fsm = self.fsm_type()
            pieces = fsm.feed(raw) + fsm.flush()
            visible = "".join(piece for channel, piece in pieces if channel == "answer").strip()
            if visible:
                state = "visible"
            elif not raw:
                state = "raw_empty"
            elif any(piece.strip() for channel, piece in pieces if channel == "think"):
                state = "hidden_thought_only"
            else:
                state = "markup_or_whitespace"
            raw_bytes = raw.encode("utf8")
            attempt.update(text=visible or None, finish_reason=finish_reason, state=state,
                           raw_sha256=sha256(raw_bytes).hexdigest(), raw_bytes=len(raw_bytes))
            if raw:
                yield {"type": "delta", "content": raw}
            if finish_reason:
                yield {"type": "finish", "finish_reason": finish_reason, "done": True}
            else:
                attempt["error"] = "LLM_INCOMPLETE_STREAM"
        except asyncio.CancelledError:
            if attempt is not None:
                attempt["error"] = "LLM_TIMEOUT"
            raise
        except (TimeoutError, ConnectionError) as exc:
            if attempt is not None:
                attempt["error"] = "LLM_TIMEOUT" if isinstance(exc, TimeoutError) else "LLM_UNREACHABLE"
            raise
        except Exception as exc:
            # ASGI handles inference errors itself. Surface contract failures outside the response.
            self.failure = exc
            raise


def attempt_diagnostics(attempts, telemetry):
    audits = {
        item.get("stage"): item for item in (telemetry.get("rejected_draft_audits") or ())
        if isinstance(item, dict) and item.get("stage") in ATTEMPT_STAGES
    }
    guardrail = telemetry.get("guardrail")
    if isinstance(guardrail, dict) and guardrail.get("audit_target") == "rejected_candidate":
        stage = guardrail.get("candidate_stage")
        if stage in ATTEMPT_STAGES:
            audits.setdefault(stage, guardrail)
    for stage, attempt in zip(ATTEMPT_STAGES, attempts):
        audit = audits.get(stage, {})
        issues = []
        if audit.get("verified_count", 0) < audit.get("total_citations", 0):
            issues.append("unverified_citations")
        if audit.get("claim_entailment") == "CONTRADICTED":
            issues.append("contradicted_claim")
        if audit.get("grounding_issue"):
            issues.append("grounding_issue")
        visible = attempt["text"]
        state = attempt.get("state", "visible" if visible else "not_received")
        error = attempt.get("error")
        if error == "LLM_INCOMPLETE_STREAM":
            decision = "incomplete"
        elif error:
            decision = "stream_error"
        elif attempt.get("finish_reason") == "length":
            decision = "truncated"
        elif not visible:
            decision = state
        elif telemetry.get("answer_source") == ("llm" if stage == "draft" else "llm_repaired"):
            decision = "accepted"
        elif audit:
            decision = "verification_rejected"
        elif stage == "draft" and telemetry.get("self_repair_attempted") is True:
            decision = "repair_requested"
        else:
            decision = "rejected"
        yield {
            "stage": stage, "state": state, "decision": decision, "audit_issues": issues,
            "stream_error": error, "raw_bytes": attempt.get("raw_bytes"),
            "raw_sha256": attempt.get("raw_sha256"),
            "visible_sha256": (sha256(normalize("NFC", visible).encode("utf8")).hexdigest()
                               if visible else None),
        }


def observation(case, request_id, http, payload, attempts, context, solver_result):
    telemetry = payload.get("telemetry")
    if not isinstance(telemetry, dict):
        telemetry = {}
    error = payload.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    final = payload.get("answer")
    provenance = payload.get("provenance")
    verified = provenance.get("verified_parts", {}) if isinstance(provenance, dict) else {}
    links = provenance.get("claim_links", []) if isinstance(provenance, dict) else []
    verified_ids = set(verified.get("source_ids", []))
    identifiers = set()
    # Verified source lists can include solver references. Claim links bind actual answer text.
    for link in links:
        source_id = link.get("source_id")
        if source_id not in verified_ids:
            continue
        clause, point = link.get("clause_number"), link.get("point")
        if clause is not None:
            source_id += f"_K{clause}"
        if point is not None:
            source_id += f"_P{point}"
        identifiers.add(source_id)
    if isinstance(final, str):
        for value in verified.get("textbook_ids", []):
            if not isinstance(value, str) or not value:
                continue
            # A terminal period ends a sentence. A following identifier character
            # makes it part of a longer coordinate instead of punctuation.
            exact = r"(?<![\w:.-])" + re.escape(value) + r"(?![\w:-]|\.+[\w:-])"
            if re.search(exact, final, re.IGNORECASE):
                identifiers.add(value)
    return {
        "id": case["id"], "family_id": case["family_id"], "mode": case["mode"],
        "as_of": case["as_of"], "predicted_mode": payload.get("mode"),
        "request_id": request_id, "http": http, "model_attempts": len(attempts),
        "context": context, "solver_result": solver_result,
        "draft": attempts[0]["text"] if attempts else None,
        "repair": attempts[1]["text"] if len(attempts) == 2 else None,
        "final": final if isinstance(final, str) else None,
        "telemetry": telemetry, "status": telemetry.get("outcome"),
        "citations": sorted(identifiers),
        "answer_source": telemetry.get("answer_source"),
        "model_eligible": telemetry.get("model_eligible"),
        "error": code or (f"HTTP_{http}" if http >= 400 else None),
        "attempt_receipts": [{key: value for key, value in item.items() if key != "text"} for item in attempts],
        "attempt_diagnostics": list(attempt_diagnostics(attempts, telemetry)),
    }


@contextmanager
def package_environment(runtime, environment):
    """Load the real package in a dedicated research process with pinned settings."""
    for name, module in list(sys.modules.items()):
        if name == APP_NAMESPACE or name.startswith(APP_NAMESPACE + ".") or name in CORPUS_MODULES:
            source = getattr(module, "__file__", None)
            origins = [source] if source else list(getattr(module, "__path__", ()))
            if not origins or any(not Path(origin).resolve().is_relative_to(runtime) for origin in origins):
                raise RuntimeError(f"Use a fresh Python process for this packaged backend ({name})")
    prefixes = ("VIETLAW_", "VLLM_")
    original = {key: value for key, value in os.environ.items() if key.startswith(prefixes)}
    sys.path.insert(0, str(runtime))
    try:
        for key in original:
            del os.environ[key]
        os.environ.update(environment)
        yield
    finally:
        for key in tuple(os.environ):
            if key.startswith(prefixes):
                del os.environ[key]
        os.environ.update(original)
        sys.path.remove(str(runtime))


def iter_traces(package: Path, pin: str, cases: list[dict], generate, *,
                model_revision: str | None = None, adapter_id: str | None = None):
    """Yield one trace per supplied case, including refusals and failed model calls."""
    from fastapi.testclient import TestClient

    cases = validate_cases(cases)
    package = package.resolve()
    manifest = stage_bundle.verify(package, pin)
    runtime = package / "webroot"
    env = {key: str(runtime / value.removeprefix("/root/")) if value.startswith("/root/") else value
           for key, value in manifest["runtime"]["env"].items()}
    with (package_environment(runtime, env), TemporaryDirectory(prefix="vla-d80-trace-") as scratch,
          ThreadPoolExecutor(max_workers=1) as pool):
        from VietLawAssist_Cloud_V2.backend.app import create_app
        from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
        from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM
        from VietLawAssist_Cloud_V2.deploy.modal_web import CAMPUS_MAX_TOKENS
        from research.v3.unified import academic, legal_corpus

        if not all(Path(module.__file__).resolve().is_relative_to(runtime)
                   for module in (sys.modules[create_app.__module__], academic, legal_corpus)):
            raise RuntimeError("Backend or corpus loader did not load from the checked package")
        cfg = CloudV2Settings(
            v3_enabled=True, v3_model_revision=model_revision, v3_adapter_id=adapter_id,
            vllm_model=REPOSITORY, sessions_db_path=Path(scratch) / "cases.sqlite",
        )
        worker = TraceWorker(generate, ThinkStreamFSM, CAMPUS_MAX_TOKENS, pool=pool)
        with TestClient(create_app(settings=cfg, llm_client=worker), raise_server_exceptions=False) as client:
            for case in cases:
                request_id = str(uuid4())
                worker.begin(request_id)
                response = client.post("/api/v1/chat", json={
                    "request_id": request_id, "query": case["question"], "as_of": case["as_of"],
                    "archetype_mode": "AUTO", "stream": False,
                })
                worker.settle()
                if worker.failure:
                    raise RuntimeError(f"Trace contract failed in {case['id']}") from worker.failure
                try:
                    payload = response.json()
                except ValueError:
                    if response.status_code < 400:
                        raise
                    payload = {}
                if not isinstance(payload, dict):
                    raise ValueError("Expected a JSON object from the backend")
                if payload.get("request_id", request_id) != request_id:
                    raise ValueError("Returned request ID differs")
                row = observation(case, request_id, response.status_code, payload,
                                  worker.attempts, worker.context, worker.solver_result)
                attempted = row["telemetry"].get("model_attempted")
                if attempted is not None and attempted is not bool(worker.attempts):
                    raise ValueError("Backend and observed worker disagree on model calls")
                yield row


def dispatch_cases(path: Path, input_sha256: str):
    """Project the frozen development file to inference inputs without evaluating answers."""
    with path.open("rb") as stream:
        raw = stream.read(MAX_DISPATCH_BYTES + 1)
    if len(raw) > MAX_DISPATCH_BYTES or sha256(raw).hexdigest() != input_sha256:
        raise ValueError("Unpinned development roster")
    rows = [strict_json(line) for line in raw.decode("utf8").splitlines() if line]
    if len(rows) != 80 or any(item.get("split") != "development" for item in rows):
        raise ValueError("D80 development cohort required")
    return validate_cases([{key: row[key] for key in DISPATCH_FIELDS} for row in rows])


def main():
    parser = argparse.ArgumentParser(description="Run a synthetic D80 backend trace and record counts.")
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--dispatch", type=Path, required=True)
    parser.add_argument("--dispatch-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    cases = dispatch_cases(args.dispatch, args.dispatch_sha256)

    def fake(_request_id, _attempt, _messages, _max_tokens):
        return "Lời đáp giả cho thí nghiệm. Không dùng nội dung này để giải bài.", "stop"

    rows = list(iter_traces(args.package, args.sha256, cases, fake))
    report = {
        "simulation": True, "acceptance_evidence": False, "gpu": False, "cases": len(rows),
        "manifest_sha256": args.sha256, "dispatch_sha256": args.dispatch_sha256,
        "model_attempts": Counter(row["model_attempts"] for row in rows),
        "http": Counter(row["http"] for row in rows),
        "predicted_modes": Counter(str(row["predicted_mode"]) for row in rows),
        "automatic_mode_matches": sum(row["predicted_mode"] == row["mode"] for row in rows),
        "has_draft": sum(row["draft"] is not None for row in rows),
        "has_repair": sum(row["repair"] is not None for row in rows),
        "has_final": sum(row["final"] is not None for row in rows),
        "has_context": sum(bool(row["context"]) for row in rows),
        "has_solver_result": sum(bool((row["solver_result"] or {}).get("ket_qua_bo_giai")) for row in rows),
        "errors": Counter(row["error"] for row in rows if row["error"]),
        "with_final_citations": sum(bool(row["citations"]) for row in rows),
        "eligible": sum(row["model_eligible"] is True for row in rows),
        "answer_sources": Counter(str(row["answer_source"]) for row in rows),
        "outcomes": Counter(str(row["status"]) for row in rows),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
