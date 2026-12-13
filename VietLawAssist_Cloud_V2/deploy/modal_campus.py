"""Wiring for a gated, short-lived campus test. No production writes or model endpoint."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import time

PKG = "VietLawAssist_Cloud_V2/"
MOUNT = "/mnt/vietlaw-campus"
STATIC = PKG + "frontend/dist/"
MODULE = re.compile(PKG + r"(?:(?:backend|contracts|deploy|rag|data|symbolic)/)?[a-z_][a-z_0-9]*\.py")
ASSET = re.compile(STATIC + r"assets/[a-zA-Z0-9_.-]+\.(?:css|js|woff2?|ttf|svg|png|webp)")
RUNTIME = ("fastapi==0.115.6", "pydantic==2.10.4", "httpx==0.28.1",
           "numpy==2.1.3", "uvicorn==0.34.0")


def validate_stage(root: Path, files: dict[str, str]) -> None:
    required = {"civil.db", STATIC + "index.html", PKG + "backend/source_provenance.py",
                PKG + "deploy/dashboard.py", PKG + "deploy/volume_snapshots.py"}
    if root.is_symlink() or not required.issubset(files):
        raise ValueError("Incomplete or linked stage")
    actual = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Stage contains external link")
        if path.is_dir():
            continue
        name = path.relative_to(root).as_posix()
        if (name not in {"civil.db", STATIC + "index.html", STATIC + "homepage.html",
                         STATIC + "account-entry.js", STATIC + "account-entry.css", PKG + "data/study_concepts.json"}
                and not MODULE.fullmatch(name) and not ASSET.fullmatch(name)):
            raise ValueError("Unexpected runtime file")
        actual[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != files:
        raise ValueError("Runtime hash mismatch")


def register_trial(app, modal, root, files, volume, credentials, config, label, expiry):
    if not re.fullmatch(r"vl-campus-[a-f0-9]{10}", label) or not 0 < expiry - time.time() <= 3600:
        raise ValueError("Expected a time-bounded test on its own origin")
    validate_stage(root, files)
    db_sha = files["civil.db"]
    image = (modal.Image.debian_slim(python_version="3.11").pip_install(*RUNTIME)
             .env({"PYTHONPATH": "/root", "PYTHONDONTWRITEBYTECODE": "1"})
             .add_local_dir(root, remote_path="/root"))

    @app.function(name="campus", image=image, serialized=True, include_source=False,
                  volumes={MOUNT: volume}, secrets=[credentials], cpu=(.5, 2.0),
                  memory=(768, 2048), min_containers=0, max_containers=1,
                  buffer_containers=0, scaledown_window=20, timeout=150)
    @modal.concurrent(max_inputs=48)
    @modal.asgi_app(label=label)
    def campus():
        import hashlib
        import hmac
        import os
        import time
        from pathlib import Path
        import modal
        from starlette.responses import Response
        from VietLawAssist_Cloud_V2.deploy.dashboard import Portal
        from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

        runtime = Path("/root")
        if hashlib.sha256((runtime / "civil.db").read_bytes()).hexdigest() != db_sha:
            raise RuntimeError("Corpus mismatch")
        origin = config["origin"]
        digest = os.environ.pop("VL_TRIAL_DIGEST")
        admin = (os.environ.pop("VL_ADMIN_NAME"), os.environ.pop("VL_ADMIN_PASSWORD"))
        worker = modal.Cls.from_name("vietlaw-pilot-1213", "VietLawInferenceWorker")()
        store = VolumeSnapshots(Path("/mnt/vietlaw-campus"), volume)
        portal = Portal(runtime, origin, worker, None, store, campus=True, admin=admin)

        async def private(scope, receive, send):
            if scope["type"] == "lifespan":
                return await portal(scope, receive, send)
            if scope["type"] != "http":
                return await send({"type": "websocket.close", "code": 1008})
            headers = scope["headers"]
            proof = dict(headers).get(b"x-vl-run", b"")
            if time.time() >= expiry or not hmac.compare_digest(hashlib.sha256(proof).hexdigest(), digest):
                return await Response(status_code=404, headers={"cache-control": "no-store"})(scope, receive, send)
            clean = [(k,v) for k,v in headers if k != b"x-vl-run"]
            return await portal(dict(scope, headers=clean), receive, send)
        return private
    return campus
