"""Build a schema-compatible fallback and rehearse two version changes with synthetic accounts."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4
import zlib

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from research.v3.execution.baseline import BUNDLE, P18, digest, verify_webroot
from research.v3.execution.p18_stream import FakeWorker, HIT, local_only, verified_files
from research.v3.unified import stage_bundle

DEPLOY = "VietLawAssist_Cloud_V2/deploy"
ACCOUNT = DEPLOY + "/pilot_accounts.py"
GUARD = DEPLOY + "/rollback_guard.py"
ORIGIN = "https://rehearsal.invalid"
GROUPS = ("answers", "notes", "feedback", "replays", "accounts")
PHASES = ("legacy", "pilot", "expanded", "incompatible", "fallback", "reopened")


def encode(data):
    return (json.dumps(data, sort_keys=True, allow_nan=False, ensure_ascii=False) + "\n").encode()


def require(check, name):
    if not check:
        raise ValueError("Rollback check failed: " + name)


def _sources(old, new, pin):
    previous = verified_files(old)
    stage = stage_bundle.verify(new, pin)
    require(stage["source"]["worktree_dirty"] is False, "uncommitted application")
    guard_path = Path(__file__).with_name("rollback_guard.py")
    require(not guard_path.is_symlink() and guard_path.is_file(), "missing guard")
    files = {**previous, ACCOUNT: stage["files"][ACCOUNT]["sha256"], GUARD: digest(guard_path.read_bytes())}
    require(len(files) == len(previous) + 1 and previous[ACCOUNT] != files[ACCOUNT], "unexpected module set")
    return {
        "schema": "vietlaw-rollback/1", "deployment_authorized": False,
        "public_version": "v18", "public_revision": P18, "source_bundle_sha256": BUNDLE,
        "candidate_manifest_sha256": pin, "candidate_git": stage["source"]["git_revision"],
        "legacy_accounts_sha256": previous[ACCOUNT], "files": files,
        "account_schema": 2, "storage": "volume", "admin": False,
        "asgi_wrapper": "VietLawAssist_Cloud_V2.deploy.rollback_guard.RollbackGuard",
    }


def verify(old, new, pin, bridge, bridge_pin):
    require(not bridge.is_symlink() and {p.name for p in bridge.iterdir()} == {"webroot", "manifest.json"},
            "unexpected bridge layout")
    path = bridge / "manifest.json"
    require(path.is_file() and not path.is_symlink(), "missing bridge manifest")
    raw = path.read_bytes()
    require(digest(raw) == bridge_pin, "bridge pin")
    expected = _sources(old, new, pin)
    require(raw == encode(expected), "inconsistent bridge inputs")
    verify_webroot(bridge / "webroot", expected["files"])
    return expected


def prepare(old, new, pin, bridge):
    if bridge.exists() or bridge.is_symlink():
        raise FileExistsError(bridge)
    require(all(not bridge.resolve().is_relative_to(p.resolve()) for p in (old, new)),
            "immutable source package")
    manifest = _sources(old, new, pin)
    raw = encode(manifest)
    bridge.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=bridge.parent, prefix="fallback-build-") as temp:
        staged = Path(temp) / "package"
        root = staged / "webroot"
        for name in manifest["files"]:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            source = (new if name == ACCOUNT else old) / "webroot" / name
            if name == GUARD:
                source = Path(__file__).with_name("rollback_guard.py")
            shutil.copyfile(source, path)
        (staged / "manifest.json").write_bytes(raw)
        verify(old, new, pin, staged, digest(raw))
        if bridge.exists() or bridge.is_symlink():
            raise FileExistsError(bridge)
        staged.rename(bridge)
    return digest(raw)


def child_environment(temp):
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "PATH", "LANG")}
    env.update(HOME=str(temp), USERPROFILE=str(temp), TEMP=str(temp), TMP=str(temp),
               CUDA_VISIBLE_DEVICES="-1", VIETLAW_AUTO_SPAWN_DAEMON="0",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    return env


def check_readback(expected, actual):
    require(set(expected) == set(actual) == set(GROUPS), "incomplete snapshot")
    for group in GROUPS:
        require(re.fullmatch("[0-9a-f]{64}", expected[group]) and expected[group] == actual[group], group)


def summarize(records):
    """Hash every retained logical row by account, without emitting data or contact details."""
    from research.v3.unified.storage_drill import _validate
    _validate(records)
    require(set(records) == {"accounts", *(f"pilot{n}" for n in range(1, 11))}, "ten synthetic slots")
    tables = {"answers": ["sessions", "turns"], "notes": ["reader_state"],
              "feedback": ["reports", "feedback_flywheel"], "replays": ["chat_requests_v3"]}
    totals = {"answers": 0, "notes": 0, "feedback": 0, "replays": 0, "accounts": 0}
    groups = {g: [] for g in GROUPS}
    with TemporaryDirectory() as work:
        for slot, compressed in sorted(records.items()):
            path = Path(work) / (slot + ".db")
            path.write_bytes(zlib.decompress(compressed))
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                names = {v for v, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if slot == "accounts":
                    version = db.execute("PRAGMA user_version").fetchone()[0]
                    groups["accounts"].append(version)
                    totals["accounts"] = db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
                    require(totals["accounts"] == 10 and version in (1, 2), "account inventory")
                    layout = {"accounts": ["accounts", "sessions", "student_recovery",
                                           "locked_accounts", "administrator", "admin_sessions"]}
                else:
                    layout = tables
                    totals["answers"] += db.execute("SELECT COUNT(*) FROM turns WHERE role='assistant'").fetchone()[0]
                    totals["notes"] += db.execute("SELECT COUNT(*) FROM reader_state").fetchone()[0]
                    totals["feedback"] += db.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
                    if "chat_requests_v3" in names:
                        states = db.execute("SELECT state FROM chat_requests_v3").fetchall()
                        require(all(r[0] == "complete" for r in states), "unsettled replay")
                        totals["replays"] += len(states)
                for group, wanted in layout.items():
                    for table in wanted:
                        if table in names:
                            rows = db.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
                            groups[group].append((slot, table, digest(repr(rows).encode())))
    return {k: digest(encode(value)) for k, value in groups.items()}, totals, version


def _history(client):
    listing = client.get("/api/v1/conversations")
    require(listing.status_code == 200, "history index unavailable")
    result = {}
    for row in listing.json()["items"]:
        entry = client.get("/api/v1/conversations/" + str(row["id"])).raise_for_status().json()
        turns = entry["turns"]
        require(len(turns) == 1 and turns[0]["state"] == "complete" and turns[0]["answer"], "incomplete turn")
        require(row["session_id"] not in result, "duplicate conversation")
        result[row["session_id"]] = {"id": entry["id"], "detail": digest(encode(entry))}
    return result


def _auth(client, user, *, register=False, deny=False):
    from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE
    client.cookies.clear()
    fields = {"username": user["name"], "password": user["password"]}
    if register:
        fields.update(confirm=fields["password"])
    result = client.post("/auth/" + ("register" if register else "login"), data=fields)
    token = client.cookies.get(COOKIE)
    require(result.status_code == (401 if deny else 303) and bool(token) is not deny, "login status")
    return token


def _reader(client, user, token, *, write=False):
    from VietLawAssist_Cloud_V2.deploy.reader_sync import HEADER, PATH, PDF_SHA
    if write:
        revision = user.get("revision", 0)
        progress = {"id": "1", "pdf": 16 + revision, "marks": ["1"],
                    "notes": {"1": "Ghi chú " + str(revision) + " " + user["name"]}}
        reply = client.put(PATH, json={"edition": PDF_SHA, "revision": revision, "progress": progress},
                           headers={HEADER: digest(token.encode())[:24]}).raise_for_status().json()
        require(reply["progress"] == progress and reply["revision"] == revision + 1, "reader write")
        user.update(revision=revision + 1, reader=digest(encode(reply)))
    require(digest(encode(client.get(PATH).raise_for_status().json())) == user["reader"], "reader state")


def _security(client, user, phase):
    from VietLawAssist_Cloud_V2.deploy.dashboard import CHANGE, ISSUE, RESET, COOKIE
    if phase in ("legacy", "pilot"):
        target = ISSUE if phase == "legacy" else CHANGE
        html = client.get("/security").raise_for_status().text
        token = re.search(r'action="' + target + r'".*?name="account_session" value="([0-9a-f]{64})"', html, re.S)
        require(token, "account form unavailable")
        fields = {"current_password": user["password"], "account_session": token[1]}
        if phase == "legacy":
            reply = client.post(target, data=fields).raise_for_status()
            code = re.search(r'<code id="recovery-code">([-\w]{43})</code>', reply.text)
            require(code, "recovery code unavailable")
            user["code"] = code[1]
            return
        changed = secrets.token_urlsafe(18)
        fields.update(password=changed, confirm=changed)
        user["revoked"] = client.cookies.get(COOKIE)
        require(client.post(target, data=fields).status_code == 303, "password update")
        user["previous"], user["password"] = user["password"], changed
    if phase in ("fallback", "reopened"):
        client.cookies.clear()
        require(client.get("/api/v1/me", headers={"cookie": COOKIE + "=" + user["revoked"]}).status_code == 401,
                "revoked session restored")
        _auth(client, {**user, "password": user["previous"]}, deny=True)
        candidate = secrets.token_urlsafe(18)
        require(client.post(RESET, data={"username": user["name"], "password": candidate,
                                        "confirm": candidate, "recovery_code": user["code"]}).status_code == 401,
                "retired recovery code restored")


def _submit(client, user, question, *, v3):
    payload = {"query": question, "session_id": "sess_" + secrets.token_hex(32),
               "stream": False, "archetype_mode": "AUTO"}
    if v3:
        payload["request_id"] = str(uuid4())
    result = client.post("/api/v1/chat", json=payload)
    require(result.status_code == 200 and result.json().get("answer"), "chat acknowledgment")
    if v3:
        require(result.json().get("request_id") == payload["request_id"], "V3 request identity")
        user["retry"] = payload
        user["response"] = digest(encode(result.json()))
    actual = _history(client)
    sid = payload["session_id"]
    require(actual.keys() == user["history"].keys() | {sid} and sid not in user["history"], "unexpected session")
    user["history"][sid] = actual[sid]
    require(actual == user["history"], "prior history changed")
    detail = client.get("/api/v1/conversations/" + str(actual[sid]["id"])).raise_for_status().json()
    turn = detail["turns"][0]
    require(turn["answer"] == result.json()["answer"] and turn["query"] == question, "stored answer mismatch")
    require(client.post("/api/v1/feedback", json={"conversation_id": detail["id"], "turn_index": 0,
                    "message": "Nhận xét thử", "share_content": False}).status_code == 200, "feedback save")


def _exercise(root, phase, users, backing, fake, take_snapshot):
    from research.v3.unified.rollback_drain import RollbackDrain
    from starlette.testclient import TestClient
    from VietLawAssist_Cloud_V2.deploy import dashboard as portal_api
    from VietLawAssist_Cloud_V2.deploy.student_web import StudentWeb
    portal = portal_api.Portal(root, ORIGIN, fake, None, backing, campus=True, admin=None,
                               public_guide=True, reader_sync=True, account_security=True)
    app = StudentWeb(ORIGIN, (root / "VietLawAssist_Cloud_V2/frontend/dist/homepage.html").read_bytes(),
                     lambda: portal, guest_login=True, account_security=True, account_root=root)
    student = app
    if phase == "fallback":
        from VietLawAssist_Cloud_V2.deploy.rollback_guard import RollbackGuard
        app = RollbackGuard(app)
    require(portal.account_security and not portal.admin, "public flags")
    attempts = stale = restored = writes = enabled = 0
    async def idle():
        return not fake.active

    gate = RollbackDrain(app, portal, gpu_idle=idle, student_web=student)
    with TestClient(gate, base_url=ORIGIN, follow_redirects=False, headers={"origin": ORIGIN}) as client:
        for n, user in enumerate(users, 1):
            if n == 1 and phase in ("fallback", "reopened"):
                _security(client, user, phase)
            if n == 10 and phase in ("fallback", "reopened"):
                _auth(client, user, deny=True)
                require(client.get("/api/v1/me").status_code == 401, "locked account still active")
                continue
            token = _auth(client, user, register=phase == "legacy")
            identity = client.get("/api/v1/me").raise_for_status().json()
            require(identity["username"] == user["name"] and identity["role"] == "student"
                    and (identity.get("storage_backend") == "volume") == (phase != "legacy"), "slot identity")
            features = client.get("/health").raise_for_status().json()["features"]
            v3 = phase in ("expanded", "reopened") or phase == "pilot" and n <= 2
            require(bool(features.get("request_replay")) == v3 and features.get("account_security")
                    and features.get("reader_sync") and not features.get("admin_portal"), "cohort mismatch")
            enabled += int(v3)
            shell = client.get("/solve")
            require(shell.status_code == 200 and "account-strip" in shell.text, "web shell")
            require(_history(client) == user["history"], "account isolation or history mismatch")
            restored += len(user["history"])
            _reader(client, user, token, write=phase == "legacy")
            if phase in ("fallback", "reopened"):
                before = fake.calls
                result = client.post("/api/v1/chat", json=user["retry"])
                if phase == "fallback":
                    require(result.status_code == 409, "accepted stale V3 tab")
                    stale += 1
                else:
                    require(result.status_code == 200 and digest(encode(result.json())) == user["response"],
                            "replay mismatch after resuming V3")
                    attempts += 1
                require(fake.calls == before and _history(client) == user["history"], "repeat generation or save")
            if phase != "reopened" and (phase != "pilot" or n <= 2):
                _submit(client, user, HIT if phase in ("pilot", "expanded") else "Xin chào!", v3=v3)
                writes += 1
                if phase in ("expanded", "fallback"):
                    _reader(client, user, token, write=True)
            if n == 1 and phase in ("legacy", "pilot"):
                _security(client, user, phase)
        if phase == "expanded":
            portal.store.manage("pilot10", "lock")
            require(client.portal.call(portal.save, "accounts"), "test lock not committed")
            require(client.get("/api/v1/me").status_code == 401, "locked cookie remains valid")
        client.portal.call(gate.export, take_snapshot, 30)
        require(gate.closed and client.get("/health").status_code == 503, "admission still open")
        require(not any((portal.auth_uncertain, portal.unsynced, portal.saving_chat, portal.reader_writes,
                         portal.waiting_chats, getattr(portal, "replay_tasks", None),
                         portal.lock.locked(), any(lock.locked() for lock in portal.history_locks.values()),
                         fake.active)), "unsettled writes")
    if phase in ("pilot", "expanded"):
        require(fake.calls >= enabled, "missing inference")
    return {"new_answers": writes, "history_api_verified": restored, "stale_retries_blocked": stale,
            "replays_verified": attempts, "v3_active_logins": enabled, "fake_model_calls": fake.calls,
            "denied_locked_logins": int(phase in ("fallback", "reopened")), "admission_closed": True, "quiescent": True}


def _child(data):
    phase, users = data["phase"], data["users"]
    require(phase in PHASES and len(users) == 10, "scenario")
    root = Path(data["root"]).resolve()
    state = Path(data["state"]).resolve()
    sys.path.insert(0, str(root))
    sys.path.extend(data["libraries"])
    os.environ.update(data["env"])
    sys.addaudithook(local_only)
    from research.v3.unified.storage_drill import (
        LocalVolume, SnapshotMap, _verified_records, write_backup,
    )
    from VietLawAssist_Cloud_V2.deploy import dashboard, pilot_accounts
    from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

    def back(archive, checksum):
        records = _verified_records(archive, checksum)
        stamps, counts, version = summarize(records)
        check_readback(data["before"], stamps)
        return records, counts, version

    if phase == "incompatible":
        records, _, version = back(state / "snapshots.zip", data["previous_sha256"])
        require(version == 2, "missing migration")
        copy = Path.cwd() / "schema-check.sqlite"
        copy.write_bytes(zlib.decompress(records["accounts"]))
        try:
            pilot_accounts.AccountStore(copy)
        except sqlite3.DatabaseError as error:
            require("Unsupported account schema version" in str(error), "unrelated schema failure")
            return {"phase": phase, "schema2_refused_by_unmodified_v18": True, "users": users}
        raise ValueError("Unexpected unmodified v18 behavior")
    if phase == "legacy":
        store = SnapshotMap()
        backing = dashboard.Snapshots(store)
    else:
        destination = state / "snapshots.zip"
        # Separate local mount and durable bytes. Recreate the mount on every new process.
        volume = LocalVolume(Path.cwd() / "trial")
        if phase == "pilot":
            archive = state / "dict.zip"
            records, _, version = back(archive, data["previous_sha256"])
            require(version == 1 and not destination.exists(), "source must be a fresh Dict import")
            initial = dashboard.Snapshots(SnapshotMap(records))
            require(asyncio.run(volume.store.migrate_from(initial)), "initial migration failed")
            require(not asyncio.run(volume.store.migrate_from(initial)), "duplicate migration")
            require(volume.durable.read_bytes() == archive.read_bytes(), "migration changed original records")
        else:
            back(destination, data["previous_sha256"])
            shutil.copyfile(destination, volume.durable)
        # A fresh container receives an empty mount before loading committed state.
        volume.mount.mkdir(exist_ok=True)
        backing = volume.reopen()
        require(isinstance(backing, VolumeSnapshots), "invalid volume backend")
    fake = FakeWorker("control")
    output = state / ("dict.zip" if phase == "legacy" else phase + ".zip")

    async def take_snapshot():
        if phase == "legacy":
            await write_backup(store, output)
        else:
            await volume.committed_reader().write_backup(output)

    metrics = _exercise(root, phase, users, backing, fake, take_snapshot)
    require(all(Path(module.__file__).resolve().is_relative_to(root)
                for name, module in tuple(sys.modules.items()) if getattr(module, "__file__", None)
                and (name.split(".")[0] in ("VietLawAssist_Cloud_V2", "engine")
                     or name in ("research.v3.unified.academic", "research.v3.unified.legal_corpus"))),
            "backend outside the chosen package")
    checksum = digest(output.read_bytes())
    if phase != "legacy":
        require(output.read_bytes() == volume.durable.read_bytes(), "committed volume differs")
        shutil.copyfile(output, destination)
    records = _verified_records(output, checksum)
    stamps, counts, version = summarize(records)
    total = sum(len(user["history"]) for user in users)
    require(counts["answers"] == counts["feedback"] == total and counts["notes"] == 10, "wrong row totals")
    require(counts["replays"] == {"legacy": 0, "pilot": 2}.get(phase, 12), "wrong replay counts")
    require(version == (1 if phase == "legacy" else 2), "wrong schema")
    if phase == "reopened":
        for key in ("answers", "notes", "feedback", "replays"):
            require(data["before"][key] == stamps[key], "unexpected mutation on readback")
    return {"phase": phase, "account_schema": version, "snapshot_sha256": checksum,
            "counts": counts, "readback": stamps, "users": users, **metrics}


def trial(old, new, pin, bridge, bridge_pin, output):
    from importlib.util import find_spec
    import time
    verify(old, new, pin, bridge, bridge_pin)
    stage = stage_bundle.verify(new, pin)
    for folder in (old, new, bridge):
        require(not output.resolve().is_relative_to(folder.resolve()), "output inside a package")
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    output.mkdir(parents=True)
    users = [{"name": f"Exercise{n}", "password": secrets.token_urlsafe(18), "history": {}}
             for n in range(1, 11)]
    libraries = []
    for name in ("tokenizers", "jinja2", "markupsafe"):
        spec = find_spec(name)
        require(spec is not None, "missing library " + name)
        libraries.append(str(Path(spec.origin).parent.parent))
    before = previous = None
    report = {"synthetic_only": True, "acceptance_evidence": False, "cloud": False, "gpu": False,
              "deployment_authorized": False, "bridge_sha256": bridge_pin, "package_sha256": pin,
              "source_bundle_sha256": BUNDLE, "runner_sha256": digest(Path(__file__).read_bytes()),
              "drain_sha256": digest(Path(__file__).with_name("rollback_drain.py").read_bytes()),
              "observed_epoch": int(time.time()), "phases": []}
    with TemporaryDirectory(prefix="synthetic-rollback-") as scratch:
        state = Path(scratch)
        for phase in PHASES:
            candidate = phase in ("pilot", "expanded", "reopened")
            if phase == "fallback":
                verify(old, new, pin, bridge, bridge_pin)
            if phase == "incompatible":
                verified_files(old)
            if candidate:
                stage_bundle.verify(new, pin)
            sandbox = state / phase
            sandbox.mkdir()
            root = sandbox / "webroot"
            source = new if candidate else bridge if phase == "fallback" else old
            started = perf_counter()
            shutil.copytree(source / "webroot", root)
            env = {}
            if candidate:
                env = {key: str(root / value[6:]) if value.startswith("/root/") else value
                       for key, value in stage["runtime"]["env"].items()}
                env["VIETLAW_V3_ACCOUNTS"] = ",".join("pilot" + str(i) for i in range(1, 3 if phase == "pilot" else 11))
            if phase == "fallback":
                # Explicitly prove that the restored current generation contains the last V3 write.
                image = state / "snapshots.zip"
                require(digest(image.read_bytes()) == previous, "backup out of date")
                backup = state / "replacement.zip"
                shutil.copyfile(image, backup)
                require(digest(backup.read_bytes()) == previous, "backup damaged")
                backup.replace(image)
            payload = {"users": users, "phase": phase, "state": str(state), "root": str(root), "env": env,
                       "before": before, "previous_sha256": previous, "libraries": sorted(set(libraries))}
            proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "_phase"],
                                  input=encode(payload), cwd=sandbox, env=child_environment(sandbox),
                                  capture_output=True, timeout=240)
            if proc.returncode:
                error = proc.stderr.decode("utf-8", "replace")
                reasons = re.findall(r"^ValueError: Rollback check failed: ([a-zA-Z0-9 _-]+)\r?$", error, re.M)
                lines = re.findall(r'File "[^"]*rollback.py", line (\d+)', error)
                reason = reasons[-1] if reasons else "isolated execution"
                kinds = re.findall(r"^([a-zA-Z.]+Error):", error, re.M)
                raise RuntimeError(f"{phase} failed ({reason}, lines {lines}, errors {kinds})")
            item = json.loads(proc.stdout)
            users = item.pop("users")
            item["elapsed_seconds"] = round(perf_counter() - started, 3)
            require(item["phase"] == phase, "wrong phase")
            if phase != "incompatible":
                before = item.pop("readback")
                previous = item["snapshot_sha256"]
            report["phases"].append(item)
            print(phase, item, flush=True)
    verify(old, new, pin, bridge, bridge_pin)
    require(report["phases"][-1]["counts"]["answers"] == 31, "incomplete exercise")
    report["restored_acknowledged_answers"] = 31
    report["fallback_elapsed_seconds_local"] = report["phases"][-2]["elapsed_seconds"]
    report["public_rto_verified"] = False
    with (output / "evidence.json").open("xb") as result:
        result.write(encode(report))
    return digest(encode(report))


def main():
    if sys.argv[1:] == ["_phase"] and sys.flags.isolated:
        from contextlib import redirect_stdout
        with redirect_stdout(sys.stderr):
            result = _child(json.loads(sys.stdin.buffer.read()))
        sys.stdout.buffer.write(encode(result))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "verify", "trial"):
        action = actions.add_parser(name)
        for arg in ("old", "new", "bridge"):
            action.add_argument("--" + arg, type=Path, required=True)
        action.add_argument("--pin", required=True)
        if name != "prepare":
            action.add_argument("--bridge-pin", required=True)
        if name == "trial":
            action.add_argument("--output", type=Path, required=True)
    kwargs = vars(parser.parse_args())
    cmd = kwargs.pop("command")
    result = {"prepare": prepare, "verify": verify, "trial": trial}[cmd](**kwargs)
    print("Verified fallback" if cmd == "verify" else result)


if __name__ == "__main__":
    main()
