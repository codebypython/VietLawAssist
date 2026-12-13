"""Build the private Qwen class and one gated Modal ASGI endpoint.

Set VIETLAW_RELEASE_DIR to the reviewed private staging directory. Set
VIETLAW_EXPIRES_AT to on_demand or a bounded Unix deadline. Only webroot
and the named, reviewed modules may be added to service images.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Literal

from .modal_inference import ON_DEMAND

APP_NAME = "vietlaw-pilot-1213"
BUNDLE = "7bb66f1b939430db6a81dbdb662ba8e1204eb56d20e00a1052425a11b5059b32"


def deadline(text: str) -> int | Literal["on_demand"]:
    if text == ON_DEMAND:
        return ON_DEMAND
    end = int(text)
    if not 0 < end - time.time() <= 5 * 3600:
        raise ValueError("Expected a future deadline within five hours")
    return end


def verify_release(base: Path):
    root = base / "expanded" / "webroot"
    files = {}
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Only an isolated release root may be used")
    for p in root.rglob("*"):
        if p.is_symlink() or not p.resolve().is_relative_to(root.resolve()):
            raise ValueError("Unsafe linked path")
        if p.is_file():
            files[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != BUNDLE:
        raise ValueError("Stage mismatch, refusing to upload")
    return root, files["civil.db"]


def load_guests(base: Path):
    records = json.loads((base/"pilot-accounts.json").read_bytes())
    if len(records) != 4:
        raise ValueError("Expected four users")
    hashes = {}
    for i, record in enumerate(records, 1):
        if record["name"] != f"pilot{i}" or not re.fullmatch("[A-Za-z0-9_-]{32,64}", record["code"]):
            raise ValueError("Invalid guest records")
        hashes[record["name"]] = hashlib.sha256(record["code"].encode()).hexdigest()
    if len(set(hashes.values())) != 4:
        raise ValueError("Each guest needs a separate credential")
    return json.dumps(hashes)


def build_modal(base: Path, end: int | Literal["on_demand"]):
    import modal
    from VietLawAssist_Cloud_V2.deploy.modal_inference import register
    root, db_hash = verify_release(base)

    app = modal.App(APP_NAME, include_source=False)
    register(app, modal, end)
    expires = None if end == ON_DEMAND else end
    image = (
        modal.Image.debian_slim(python_version="3.11")
        .pip_install("fastapi==0.115.6", "pydantic==2.10.4", "httpx==0.28.1",
                     "numpy==2.1.3", "uvicorn==0.34.0")
        .env({"PYTHONPATH":"/root","PYTHONDONTWRITEBYTECODE":"1"})
        .add_local_dir(root, remote_path="/root")
    )
    for name in ("pilot_gateway.py", "modal_web.py", "dashboard.py", "account_pages.py", "pilot_accounts.py"):
        image = image.add_local_file(Path(__file__).with_name(name),
                                    "/root/VietLawAssist_Cloud_V2/deploy/"+name)

    @app.function(name="web", image=image, serialized=True, include_source=False,
                  cpu=(.5,2.0), memory=(768,2048), min_containers=0, max_containers=1,
                  buffer_containers=0, scaledown_window=20, timeout=150)
    @modal.concurrent(max_inputs=48)
    @modal.asgi_app(label="vietlaw-cloud-v2-pilot")
    def web():
        import hashlib
        from pathlib import Path
        import modal
        from VietLawAssist_Cloud_V2.deploy.dashboard import Portal, Snapshots

        name = "vietlaw-pilot-1213"
        url = modal.Function.from_name(name, "web").get_web_url()
        if not url or not url.rstrip("/").endswith(".modal.run"):
            raise RuntimeError("Unexpected service origin")
        worker = modal.Cls.from_name(name, "VietLawInferenceWorker")()
        root=Path("/root")
        if hashlib.sha256((root/"civil.db").read_bytes()).hexdigest()!=db_hash:
            raise RuntimeError("Unverified legal corpus")
        storage=modal.Dict.from_name("vietlaw-accounts-dec13-noon",create_if_missing=True)
        return Portal(root, url.rstrip("/"), worker, expires, Snapshots(storage))

    return app


if os.environ.get("VIETLAW_PREPARE_MODAL") == "yes":
    app = build_modal(Path(os.environ["VIETLAW_RELEASE_DIR"]),
                      deadline(os.environ["VIETLAW_EXPIRES_AT"]))
