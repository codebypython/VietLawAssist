"""Check the already-built AWQ image in a single CPU-only, read-only research RPC."""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

WORKSPACE = "vietlawassist-research"
ENV = "vla-v3-research"
SHARDS = tuple(f"model-{i:05d}-of-00002.safetensors" for i in (1, 2))
FILES = ("config.json", "generation_config.json", "model.safetensors.index.json",
         "tokenizer.json", "tokenizer_config.json", "merges.txt", "vocab.json", *SHARDS)
REPO = "Qwen/Qwen2.5-7B-Instruct-AWQ"
REVISION = "b25037543e9394b818fdfca67ab2a00ecc7dd641"


def measure(root: Path):
    if root.is_symlink() or {f.name for f in root.iterdir() if f.name != ".cache"} != set(FILES):
        raise ValueError("Unexpected model directory")
    sizes = {}
    for name in FILES:
        f = root / name
        if f.is_symlink() or not f.is_file():
            raise ValueError("Unexpected model artifact")
        with f.open("rb") as stream:
            sizes[name] = {"size": f.stat().st_size, "sha256": file_digest(stream, "sha256").hexdigest()}
    index = json.loads((root / "model.safetensors.index.json").read_bytes())
    if set(index["weight_map"].values()) != set(SHARDS):
        raise ValueError("Shard index differs")
    return sizes


def inspect_image():
    return {"files": measure(Path("/opt/vietlaw/qwen-awq")),
            "python": sys.version.split()[0], "versions": {n: version(n) for n in
                ("torch", "vllm", "transformers", "tokenizers", "safetensors")},
            "script_sha256": sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()}


def validate(image, pins):
    if set(image) != set(FILES) or set(pins) != set(FILES):
        raise ValueError("Incomplete image evidence")
    for name in FILES:
        if image[name] != {field: pins[name][field] for field in ("size", "sha256")}:
            raise ValueError(f"Unexpected model artifact {name}")


def allow(workspace, environment, cost):
    used = Decimal(str(cost))
    if ((workspace, environment) != (WORKSPACE, ENV) or not used.is_finite() or used < 0
            or used + Decimal("0.01") >= Decimal("16.808")):
        raise ValueError("Invalid workspace, environment or research budget")


def run(inventory: Path, digest: str, image_id: str, dest: Path):
    import modal

    raw = inventory.read_bytes()
    if sha256(raw).hexdigest() != digest or version("modal") != "1.7.0":
        raise ValueError("Inventory or SDK mismatch")
    inventory_data = json.loads(raw)
    if (inventory_data["model"], inventory_data["revision"]) != (REPO, REVISION):
        raise ValueError("Unexpected repository or revision")
    if not image_id.startswith("im-") or dest.exists() or dest.is_symlink():
        raise ValueError("Expected a cached image and a new destination")
    allow(os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT"), 0)
    ws = modal.Workspace.from_context()
    ws.hydrate()
    used = ws.billing.summary().metered_cost
    allow(ws.name, ENV, used)
    # Import by module name in the worker's native Python version, with no project/data mounts.
    if __name__ == "__main__":
        raise RuntimeError("Import this module by name")
    image = modal.Image.from_id(image_id)
    if image.object_id != image_id:
        raise ValueError("Cached image mismatch")
    script = Path(__file__)
    expected_script = sha256(script.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    image = image.add_local_file(script, "/root/" + __name__.replace(".", "/") + ".py")
    app = modal.App("vietlaw-v3-image-" + uuid4().hex[:10], include_source=False)
    check = app.function(image=image, cpu=(1, 1), memory=(1024, 1024), block_network=True,
                         min_containers=0, max_containers=1, buffer_containers=0, retries=0,
                         scaledown_window=10, timeout=150, startup_timeout=90,
                         include_source=False, serialized=False)(inspect_image)
    with app.run(detach=False, interactive=False, environment_name=ENV):
        try:
            allow(ws.name, ENV, ws.billing.summary().metered_cost)
            observed = check.remote()
        finally:
            app.stop()
    validate(observed["files"], inventory_data["files"])
    if observed["script_sha256"] != expected_script:
        raise ValueError("Mismatched remote script")
    receipt = {"workspace": ws.name, "environment": ENV, "app": app.name, "cached_image": image_id,
               "inventory_sha256": digest, "model": REPO, "revision": REVISION,
               "cpu_only": True, "gpu_verified": False, "generation_exercised": False,
               "acceptance_evidence": False, "explicit_stop": True, "metered_before": str(used),
               "metered_after_subject_to_lag": str(ws.billing.summary().metered_cost),
               "observed_utc": datetime.now(timezone.utc).isoformat(), **observed}
    with dest.open("x", encoding="utf8") as target:
        json.dump(receipt, target, indent=2)
    return receipt
