"""Fault injection against a verified disposable P18 ASGI backend and campus transport.

Run with the isolated backend Python. No live identity, external store, or model
is used. Portal restarts use synthetic snapshots stored only in memory.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager, closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from research.v3.execution.baseline import (
    BUNDLE, FOUNDATION, PACKAGE_RECEIPT, ROOT, digest, git_blob, verify_webroot,
)

SEED = "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_statutes_2026.json"
SEED_HASH = "9ef3871bea0ac02fd86535b564cf92d643ff04f0c7259595841d547d506356dd"
HIT = "Tóm tắt nội dung Điều 385 Bộ luật Dân sự 2015."
MISS = "Tóm tắt nội dung Điều 13 Bộ luật Lao động 2019."
FRAGMENT = "DRAFT_385_ĐANG_VIẾT"
CONTROL = "Theo Điều 385 Bộ luật Dân sự 2015, hợp đồng là sự thỏa thuận giữa các bên."


def inventory(receipt):
    files = receipt["files"]
    raw = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    if len(files) != 309 or receipt["bundle_sha256"] != BUNDLE or digest(raw) != BUNDLE:
        raise ValueError("untrusted inventory")
    return files


def verified_files(package):
    raw = (package / "receipt.json").read_bytes()
    if digest(raw) != PACKAGE_RECEIPT:
        raise ValueError("untrusted receipt")
    return verify_webroot(package / "webroot", inventory(json.loads(raw)))


def compare_keys(path):
    raw = git_blob(ROOT, FOUNDATION, SEED)
    if digest(raw) != SEED_HASH:
        raise ValueError("foundation seed drift")
    keys = {(doc["code"], row["article_number"])
            for doc in json.loads(raw)["documents"] for row in doc["articles"]}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        current = set(db.execute("SELECT law_code, article_number FROM articles"))
    missing, present = ("BLLD2019", 13), ("BLDS2015", 385)
    if (len(current), len(keys)) != (714, 882) or missing not in keys - current or present not in keys & current:
        raise ValueError("unexpected corpus membership")
    return {"p18": len(current), "foundation": len(keys), "absent_in_p18": len(keys-current),
            "only_p18": len(current-keys), "control": present, "missing": missing,
            "foundation_seed_sha256": SEED_HASH}


def local_only(event, args):
    if event in ("socket.connect", "socket.bind", "socket.sendto"):
        address = args[-1]
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return  # asyncio loopback socket pair on Windows
        raise PermissionError("offline transport test")
    if event in {"socket.getaddrinfo", "socket.gethostbyname", "subprocess.Popen", "os.system"}:
        raise PermissionError("offline transport test")


def readback(path, session):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        turns = db.execute(
            "SELECT role,content FROM turns WHERE session_id=? ORDER BY id", (session,)
        ).fetchall()
    return {"roles": [r for r, _ in turns],
            "assistant_sha256": [digest(s.encode()) for r, s in turns if r == "assistant"]}


def parse_sse(body):
    frames, ended = [], False
    for line in body.decode().splitlines():
        if not line or line.startswith(":"):
            continue
        if ended:
            raise ValueError("data after DONE")
        if not line.startswith("data:"):
            raise ValueError("unexpected frame")
        value = line[5:].strip()
        if value == "[DONE]":
            ended = True
        else:
            frames.append(json.loads(value))
    return frames, ended


class FakeWorker:
    """The only replacement at the private RPC boundary."""

    def __init__(self, kind):
        self.generate = SimpleNamespace(remote_gen=SimpleNamespace(aio=self.emit))
        self.kind = kind
        self.calls = self.active = self.peak = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.four = asyncio.Event()

    async def emit(self, request):
        if request["include_finish_reason"] is not True or request["max_tokens"] != 2048:
            raise ValueError("campus transport drift")
        self.calls += 1
        self.active += 1
        self.peak = max(self.active, self.peak)
        try:
            if self.active == 4:
                self.four.set()
            if self.kind == "queue":
                await self.release.wait()
            if self.kind == "invalid":
                yield "Điều 999 Bộ luật Dân sự 2015 quy định điều này."
            elif self.kind in {"control", "control_no_finish", "queue"}:
                yield CONTROL
            elif self.kind != "empty":
                yield FRAGMENT
            self.entered.set()
            if self.kind == "lost_client":
                await self.release.wait()
            elif self.kind == "broken":
                raise ConnectionError("synthetic disconnect")
            elif self.kind == "timeout":
                raise TimeoutError("synthetic deadline")
            elif self.kind in {"no_finish", "control_no_finish"}:
                return
            yield {"finish_reason": "length" if self.kind == "length" else "stop"}
        finally:
            self.active -= 1


async def post(app, worker, query, session):
    body = json.dumps({"query": query, "archetype_mode": "GENERAL_THEORY",
                       "session_id": session, "stream": True}).encode()
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
             "http_version": "1.1", "method": "POST", "scheme": "https", "path": "/api/v1/chat",
             "headers": [(b"content-type", b"application/json")], "query_string": b""}
    messages = []
    pending = True

    async def receive():
        nonlocal pending
        if pending:
            pending = False
            return {"type": "http.request", "body": body, "more_body": False}
        if worker.kind == "lost_client":
            await worker.entered.wait()
            return {"type": "http.disconnect"}
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await asyncio.wait_for(app(scope, receive, send), timeout=12)
    if not messages or messages[0].get("status") != 200:
        raise RuntimeError("unexpected ASGI response")
    raw = b"".join(msg.get("body", b"") for msg in messages)
    frames, done = parse_sse(raw)
    by_kind = {frame["type"]: frame for frame in frames}
    metrics = by_kind.get("telemetry", {}).get("data", {})
    final = metrics.get("final_provenance", {})
    answer = by_kind.get("answer", {}).get("content")
    if worker.kind != "lost_client" and not (done and metrics and answer):
        raise ValueError("unexpected loss of final payload")
    return {
        "kind": worker.kind, "query": query, "session": session,
        "rpc_calls": worker.calls, "done": done, "event_types": [f["type"] for f in frames],
        "answer_sha256": digest(answer.encode()) if answer else None,
        "sources_only": bool(answer and "Nguồn có thể đối chiếu:" in answer),
        "fragment_visible": bool(answer and FRAGMENT in answer),
        "control_visible": answer == CONTROL,
        "error": by_kind.get("error", {}).get("code"),
        "missing": final.get("missing_citations"),
        "retrieval": final.get("retrieval_decision", {}).get("reason"),
        **{key: metrics.get(key) for key in (
            "outcome", "answer_source", "finish_reason", "self_repair_attempted",
            "as_of", "model_attempted", "raw_llm_used", "model_fallback_reason",
        )},
    }


async def queue_probe(transport):
    worker = FakeWorker("queue")
    llm = transport.CampusLLM(worker)
    hold_ms = 60

    async def request():
        token = transport.model_wait.set([0.0])
        try:
            frames = [frame async for frame in llm.stream_chat(messages=[], temperature=0)]
            if frames[-1].get("finish_reason") != "stop":
                raise ValueError("queue probe incomplete")
            return llm.queue_ms()
        finally:
            transport.model_wait.reset(token)

    running = [asyncio.create_task(request()) for _ in range(10)]
    try:
        await asyncio.wait_for(worker.four.wait(), timeout=5)
        await asyncio.sleep(hold_ms / 1000)
        waiting = len(running) - worker.calls
    finally:
        worker.release.set()
        samples = await asyncio.gather(*running)
    return {"rpc_inputs": worker.calls, "in_flight_peak": worker.peak,
            "waiting_before_release": waiting, "injected_hold_ms": hold_ms,
            "queue_ms": samples, "scope": "CampusLLM concurrent input calls, no accounts"}


class MemorySnapshots:
    """Acknowledgement loss and failure before write are separate faults."""

    def __init__(self):
        self.data = {}
        self.failure = None
        self.failed_puts = 0

    async def get(self, key):
        return self.data.get(key)

    async def put(self, key, blob):
        if self.failure != "before":
            self.data[key] = blob
        if self.failure:
            self.failed_puts += 1
            raise ConnectionError("synthetic store fault")


def history_trace(item):
    turns = item["turns"]
    return {"states": [turn["state"] for turn in turns],
            "identical_queries": all(turn["query"] == HIT for turn in turns),
            "answers_match": [turn["answer"] == CONTROL for turn in turns]}


@asynccontextmanager
async def portal_client(root, backing, worker, credentials, *, register=False):
    import httpx
    from VietLawAssist_Cloud_V2.deploy.dashboard import Portal

    origin = "https://offline.invalid"
    portal = Portal(root, origin, worker, None, backing, campus=True, public_guide=True,
                    reader_sync=True, account_security=True)
    if not portal.account_security or portal.admin is not None:
        raise RuntimeError("campus flags differ")
    inputs = asyncio.Queue()
    started = asyncio.Event()

    async def send(event):
        if event["type"] == "lifespan.startup.complete":
            started.set()

    await inputs.put({"type": "lifespan.startup"})
    task = asyncio.create_task(portal({"type": "lifespan"}, inputs.get, send))
    startup = asyncio.create_task(started.wait())
    try:
        await asyncio.wait({task, startup}, return_when=asyncio.FIRST_COMPLETED, timeout=30)
        if task.done():
            await task
        if not started.is_set():
            raise RuntimeError("portal startup failed")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=portal),
                                     base_url=origin, headers={"origin": origin}, trust_env=False) as client:
            form = dict(credentials)
            if register:
                form["confirm"] = form["password"]
            response = await client.post("/auth/register" if register else "/auth/login", data=form)
            if response.status_code != 303 or response.headers.get("location") != "/dashboard":
                raise RuntimeError(f"synthetic authentication failed {response.status_code}")
            yield portal, client
    finally:
        startup.cancel()
        await inputs.put({"type": "lifespan.shutdown"})
        await asyncio.wait_for(task, timeout=20)


async def reopened(client, session):
    listing = await client.get("/api/v1/conversations")
    items = listing.raise_for_status().json()["items"]
    match = [item["id"] for item in items if item["session_id"] == session]
    if not match:
        return None
    if len(match) != 1:
        raise ValueError("ambiguous history")
    detail = await client.get(f"/api/v1/conversations/{match[0]}")
    return history_trace(detail.raise_for_status().json())


async def portal_probe(root):
    import secrets

    credentials = {"username": "SyntheticProbe", "password": secrets.token_hex(16)}
    backing = MemorySnapshots()
    worker = FakeWorker("lost_client")
    session = "offline_replay"
    async with portal_client(root, backing, worker, credentials, register=True) as (app, client):
        async def authenticated(scope, receive, send):
            headers = list(client.build_request("POST", scope["path"]).headers.raw)
            scope["headers"].extend((k.lower(), v) for k, v in headers if k.lower() != b"content-length")
            await app(scope, receive, send)

        initial = await post(authenticated, worker, HIT, session)
    worker = FakeWorker("control")
    async with portal_client(root, backing, worker, credentials) as (_, client):
        interrupted = await reopened(client, session)
        response = await client.post("/api/v1/chat", json={"session_id": session, "query": HIT,
                                     "archetype_mode": "GENERAL_THEORY", "stream": True})
        events, done = parse_sse(response.raise_for_status().content)
        if not done or not any(item.get("content") == CONTROL for item in events):
            raise RuntimeError("manual resubmission failed")
    async with portal_client(root, backing, worker, credentials) as (_, client):
        retried = await reopened(client, session)
    report = {"disconnect_done": initial["done"], "after_restart": interrupted,
              "after_manual_retry_and_restart": retried, "retry_rpc_calls": worker.calls}
    for fault in ("before", "after"):
        branch = MemorySnapshots()
        branch.data = backing.data.copy()
        worker = FakeWorker("control")
        sid = "offline_" + fault
        async with portal_client(root, branch, worker, credentials) as (_, client):
            branch.failure = fault
            response = await client.post("/api/v1/chat", json={"session_id": sid, "query": HIT,
                                         "archetype_mode": "GENERAL_THEORY", "stream": True})
            events, done = parse_sse(response.raise_for_status().content)
        branch.failure = None
        async with portal_client(root, branch, worker, credentials) as (_, client):
            restored = await reopened(client, sid)
        report[fault + "_write_fault"] = {
            "failed_puts": branch.failed_puts, "rpc_calls": worker.calls, "done": done,
            "error_codes": [x["code"] for x in events if x["type"] == "error"],
            "answer_sent": any(item["type"] == "answer" for item in events),
            "after_restart": restored,
        }
    return report


async def exercise(root):
    from VietLawAssist_Cloud_V2.deploy import modal_web as transport

    if not Path(transport.__file__).resolve().is_relative_to(root):
        raise RuntimeError("wrong transport imported")
    path = root.parent / "synthetic.db"
    cfg = transport.CloudV2Settings(
        corpus_db_path=root / "civil.db", sessions_db_path=path,
        frontend_dist_dir=root / "VietLawAssist_Cloud_V2/frontend/dist",
        inheritance_follow_up=True, prefer_verified_civil=True, load_neural_models=False,
        allowed_origins=[], vllm_model=transport.MODEL, vllm_base_url="private-rpc",
        vllm_api_key="", strict_study_scope=True, model_first=True,
        request_timeout_sec=transport.CAMPUS_REQUEST_SECONDS + 2,
    )
    cases = [
        ("control", HIT), ("missing_article", MISS), ("invalid", HIT), ("length", HIT),
        ("empty", HIT), ("broken", HIT), ("timeout", HIT), ("no_finish", HIT),
        ("control_no_finish", HIT), ("lost_client", HIT), ("retry", HIT),
    ]
    results = []
    for kind, query in cases:
        worker = FakeWorker("control" if kind in {"retry", "missing_article"} else kind)
        app = transport.create_app(settings=cfg, llm_client=transport.CampusLLM(worker))
        app.state.campus_features = True
        session = "offline_" + ("lost_client" if kind == "retry" else kind)
        async with app.router.lifespan_context(app):
            result = await post(app, worker, query, session)
        result["kind"] = kind
        result["after_close"] = readback(path, session)
        if result["done"] and result["after_close"]["assistant_sha256"][-1:] != [result["answer_sha256"]]:
            raise RuntimeError("local readback differs")
        results.append(result)
    for module, loaded in tuple(sys.modules.items()):
        if module.startswith(("VietLawAssist_Cloud_V2.", "engine.")) and getattr(loaded, "__file__", None):
            if not Path(loaded.__file__).resolve().is_relative_to(root):
                raise RuntimeError(f"unexpected import {module}")
    return {"cases": results, "queue": await queue_probe(transport), "portal": await portal_probe(root)}


def measure(vla, output):
    package = vla / "04-execution/artifacts/QA/001/p18"
    files = verified_files(package)
    keys = compare_keys(package / "webroot/civil.db")
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="asgi-") as home:
        root = Path(home) / "webroot"
        shutil.copytree(package / "webroot", root)
        verify_webroot(root, files)
        env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH", "LANG") if key in os.environ}
        env.update(TEMP=home, TMP=home, HOME=home, USERPROFILE=home, CUDA_VISIBLE_DEVICES="-1",
                   VIETLAW_AUTO_SPAWN_DAEMON="0", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        child = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve())],
                               cwd=home, env=env, stdout=subprocess.PIPE, check=True, timeout=240)
        result = json.loads(child.stdout)
    verified_files(package)
    result.update(utc=datetime.now(timezone.utc).isoformat(), scope="synthetic P18 backend + campus RPC",
                  verified_files=len(files), bundle_sha256=BUNDLE, corpus_sha256=files["civil.db"],
                  inventory=keys, measured_model=False, real_cold_start_ms=None, formal_e05=False,
                  source_sha256=digest(Path(__file__).read_bytes()))
    with output.open("x", encoding="utf8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    for row in result["cases"]:
        print(row["kind"], row["outcome"], row["answer_source"], row["error"], row["rpc_calls"],
              row["sources_only"], row["fragment_visible"], row["after_close"]["roles"])
    print(result["queue"])
    print(result["portal"])


if __name__ == "__main__":
    if sys.flags.isolated and len(sys.argv) == 1:
        root = Path.cwd() / "webroot"
        pinned = inventory(json.loads((ROOT / "tools/v18.lock.json").read_bytes()))
        verify_webroot(root, pinned)
        sys.path[0] = str(root)
        sys.addaudithook(local_only)
        print(json.dumps(asyncio.run(exercise(root))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("vla", type=Path)
        parser.add_argument("output", type=Path)
        options = parser.parse_args()
        measure(options.vla, options.output)
