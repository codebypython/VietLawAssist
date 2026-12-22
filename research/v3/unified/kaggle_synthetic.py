"""Private Kaggle hardware check. Only one fixed synthetic fixture, never a train release."""
from __future__ import annotations

import argparse
from base64 import b64encode
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import zlib

from VietLawAssist_Cloud_V2.training.v3 import kaggle_job as job

FIXTURE = "f95c99324bba3d2b3213c0b9e49d0055ac904a3efa3d50931658bb2e0469d25d"
WHEELS = "7f3490763e65f4a829e0956a193a7a5fb45f97b15e8e16bf5b7d699d9a765fc6"
PACKAGE = "VietLawAssist_Cloud_V2"
SOURCES = ("__init__", "kaggle_release", "kaggle_job", "registration", "qlora", "inputs", "masking",
           "checkpoint", "preflight", "tokenizer_probe", "dry_run", "paired_cpu")
CANON = job.canonical_json


def sha(raw):
    return sha256(raw).hexdigest()


def reserve(raw, now, limit, other):
    """Read the exact Kaggle 2.2.4 quota table, allowing for its 0.01 hour display resolution."""
    rows = [s.split() for s in raw.decode("utf-8-sig").splitlines() if s.strip().startswith("GPU")]
    if len(rows) != 1 or len(rows[0]) != 5 or rows[0][0] != "GPU":
        raise ValueError("expected one GPU quota record")
    if not all(re.fullmatch(r"\d{1,3}\.\d{2}h", x) for x in rows[0][1:4]):
        raise ValueError("unrecognized provider units")
    used, remaining, total = [Decimal(x[:-1]) for x in rows[0][1:4]]
    if used + remaining != total or type(limit) is not int or not 1 <= limit <= 3600:
        raise ValueError("inconsistent quota or lease")
    charged = int(((used + Decimal("0.005")) * 3600).to_integral_value(rounding=ROUND_CEILING))
    receipt = dict(plan=job.release.PLAN, provider="kaggle-free", evidence_sha256=sha(raw),
                   bundle_sha256=FIXTURE, issued_at=now, launch_before=now+1800,
                   weekly_quota_seconds=int(total * 3600), used_seconds=charged,
                   other_reserved_seconds=other, preflight_seconds=limit, arm_seconds={"C3": 0, "C4": 0})
    return job.validate_budget(receipt, bundle_sha256=FIXTURE, now=now)


def validate(receipt, evidence, now):
    job.validate_budget(receipt, bundle_sha256=FIXTURE, now=now)
    expected = reserve(evidence, receipt["issued_at"], receipt["preflight_seconds"],
                       receipt["other_reserved_seconds"])
    if CANON(expected) != CANON(receipt):
        raise ValueError("quota changed or full arm requested")


def fixture(path):
    frozen = job.release.read_frozen(path, FIXTURE, job.QWEN_EOS_ID)
    if frozen.verification["spot_checked"] != 0 or frozen.recipe != job.qlora.Recipe("V1", 23, "T4"):
        raise ValueError("not the original synthetic test")
    return frozen


def launch_metadata(owner, name):
    if not re.fullmatch("[a-z0-9_-]+", owner) or not re.fullmatch("vietlaw-v3-t4-[0-9-]+", name):
        raise ValueError("use a new private probe name")
    return dict(id=f"{owner}/{name}", title=name, kernel_type="script", language="python",
                code_file="bootstrap.py", is_private=True, enable_gpu=True, enable_tpu=False,
                enable_internet=True, dataset_sources=[], competition_sources=[], kernel_sources=[], model_sources=[])


def verify(result):
    if (result["synthetic"] is not True or result["gpu_probe"] is not True
            or result["resume_verified"] is not True or result["eligible_for_comparison"] is not False
            or result["arm"] != "C4" or result["bundle_sha256"] != FIXTURE or result["source_sha256"] != job.source_pin()
            or not re.fullmatch("[0-9a-f]{64}", result["checkpoint_sha256"])
            or result["device"] not in ("Tesla T4", "NVIDIA T4") or result["visible_devices"] != 1):
        raise ValueError("invalid synthetic probe identity")
    for key in ("update", "resumed_update"):
        stats = result[key]
        norms = stats["group_norms"]
        if (norms.keys() != set(job.qlora.TARGETS)
                or not all(type(x) in (int, float) and math.isfinite(x) and x > 0
                           for x in (*norms.values(), stats["gradient_norm"], stats["mean_nll"]))
                or not 0 < stats["vram_peak_bytes"] <= stats["vram_reserved_bytes"] <= 16 * 2**30):
            raise ValueError("GPU gradient or memory check failed")


def run_once(folder, dest, deadline):
    if ("ipykernel" in sys.modules or sys.version_info[:2] != (3, 11) or sys.platform != "linux"
            or os.environ.get("CUDA_VISIBLE_DEVICES") != "0" or os.getenv("WORLD_SIZE", "1") != "1"):
        raise RuntimeError("expected one isolated Linux Python 3.11 process")
    raw = (folder / "quota.txt").read_bytes()
    receipt = json.loads((folder / "quota.json").read_bytes())
    validate(receipt, raw, time.time())
    source = job.source_pin()
    if (source != (folder / "source.txt").read_text() or sha((folder / "lock.txt").read_bytes()) != WHEELS
            or any(version(k) != v for k, v in {**job.qlora.VERSIONS, "safetensors":"0.5.3", "numpy":"1.26.4"}.items())):
        raise RuntimeError("code or environment drift")
    frozen = fixture(folder / "synthetic.gz")
    import torch
    device = torch.cuda.get_device_name(0)
    if torch.cuda.device_count() != 1 or device not in ("Tesla T4", "NVIDIA T4") or torch.version.cuda != "12.4":
        raise RuntimeError("expected one T4 and CUDA 12.4")
    print("Device confirmed", device, flush=True)
    quota_pin = sha(CANON(receipt))
    pair = job.identities(frozen, run_id="synthetic-" + quota_pin[:16], budget_sha256=quota_pin)
    job.registration.registration_pin(pair)
    end = min(deadline, time.monotonic() + receipt["preflight_seconds"])
    def live():
        return time.monotonic() < end
    base = folder / "base"
    job.ensure_disk(base, folder / "scratch", fetch=True)
    print("Checking base", flush=True)
    job.download_base(base, live)
    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    data = job.qlora.partition(frozen.pairs, "C4", job.QWEN_EOS_ID)
    schedule = job.qlora.schedule(len(data.train), frozen.recipe)
    print("Running probe and restarting from checkpoint", flush=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix="probe-") as work:
        result = job._probe_cycle(data, schedule, pair["C4"], Path(work), live,
                                  lambda: job.qlora.load_fresh(base, frozen.recipe, len(schedule), live))
    result.update(synthetic=True, bundle_sha256=FIXTURE, quota_sha256=quota_pin, source_sha256=source,
                  device=device, visible_devices=torch.cuda.device_count(), lock_sha256=WHEELS,
                  model_revision=job.REVISION, runner_sha256=sha(Path(__file__).read_bytes()),
                  acceptance_evidence=False, training_authorized=False)
    verify(result)
    job.qlora.require_live(live)
    with dest.open("xb") as stream:
        stream.write(CANON(result))
    print("Probe receipt", sha(CANON(result)), flush=True)


def pack(folder, bundle, wheels, evidence, owner, name, limit, other):
    fixture(bundle)
    if sha(wheels.read_bytes()) != WHEELS:
        raise ValueError("unexpected Linux package lock")
    observations = evidence.read_bytes()
    if not re.fullmatch(rb"GPU[ \t]+[.0-9h \t]+[0-9T:-]+[ \t]*\r?\n?", observations):
        raise ValueError("package only the selected GPU row")
    receipt = reserve(observations, int(time.time()), limit, other)
    meta = launch_metadata(owner, name)
    package = Path(job.__file__).resolve().parent
    files = {f"{PACKAGE}/training/v3/{p}.py":(package / (p + ".py")).read_bytes() for p in SOURCES}
    files.update({f"{PACKAGE}/__init__.py": b"", f"{PACKAGE}/training/__init__.py": b"",
                  "probe.py": Path(__file__).read_bytes(), "source.txt":job.source_pin().encode(),
                  "synthetic.gz":bundle.read_bytes(), "lock.txt":wheels.read_bytes(),
                  "quota.txt":observations, "quota.json":CANON(receipt)})
    payload = {k: b64encode(zlib.compress(v, 9)).decode() for k, v in files.items()}
    bootstrap = "LIMIT = " + str(limit) + "\nFILES = " + repr(payload) + "\n" + START
    compile(bootstrap, "bootstrap.py", "exec")
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "kernel-metadata.json").write_bytes(CANON(meta))
    (folder / "bootstrap.py").write_bytes(bootstrap.encode())
    return dict(step="synthetic", name=meta["id"], source=job.source_pin(), quota=receipt,
                runner=sha(files["probe.py"]), script=sha(bootstrap.encode()), quota_sha256=sha(CANON(receipt)))


START = r'''
from base64 import b64decode
import json, os, subprocess, sys, time, tempfile, zlib
from pathlib import Path

deadline = time.monotonic() + LIMIT - 90
dest = Path("/kaggle/working/vla-probe.json")
with tempfile.TemporaryDirectory(dir="/tmp", prefix="vla-hw-") as tmp:
    root = Path(tmp)
    for name, encoded in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(zlib.decompress(b64decode(encoded, validate=True)))
    info = json.loads((root / "quota.json").read_bytes())
    if not (info["issued_at"] <= time.time() < info["launch_before"] and LIMIT == info["preflight_seconds"]):
        raise RuntimeError("quota receipt expired")
    env = {k:os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH", "LANG", "NVIDIA_VISIBLE_DEVICES",
                                     "SSL_CERT_FILE", "NVIDIA_DRIVER_CAPABILITIES") if k in os.environ}
    env.update(HOME=tmp, CUDA_VISIBLE_DEVICES="0", PYTHONNOUSERSITE="1", UV_NO_CACHE="1",
               PIP_NO_CACHE_DIR="1", HF_HUB_DISABLE_TELEMETRY="1", PYTHONUNBUFFERED="1",
               TOKENIZERS_PARALLELISM="false", UV_HTTP_TIMEOUT="120")
    def run(*argv):
        remaining = deadline-time.monotonic()
        if remaining < 2:
            raise TimeoutError("lease ended")
        subprocess.run(argv, check=True, cwd=tmp, timeout=remaining, env=env)
    (root / "uv.txt").write_text("uv==0.8.15 --hash=sha256:07765f99fd5fd3b257d7e210e8d0844c0a8fd111612e31fcca66a85656cc728e\n")
    print("Installing isolated Python and CUDA dependencies", flush=True)
    run(sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", "--require-hashes",
        "--only-binary", ":all:", "--no-deps", "--target", str(root / "tools"), "-r", "uv.txt")
    uv = root / "tools/bin/uv"
    python = root / "env/bin/python"
    run(uv, "venv", "--python", "3.11", "env")
    run(uv, "pip", "install", "--python", python, "--require-hashes", "--only-binary", ":all:", "-r", "lock.txt")
    run(uv, "pip", "check", "--python", python)
    run(python, "-B", "probe.py", "_gpu", str(dest), str(deadline))
'''


def main():
    if sys.argv[1:2] == ["_gpu"]:
        run_once(Path(__file__).resolve().parent, Path(sys.argv[2]), float(sys.argv[3]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("folder", "bundle", "wheels", "evidence"):
        parser.add_argument("--" + arg, type=Path, required=True)
    for arg in ("owner", "name"):
        parser.add_argument("--" + arg, required=True)
    for arg in ("limit", "other"):
        parser.add_argument("--" + arg, type=int, required=True)
    print(CANON(pack(**vars(parser.parse_args()))).decode().strip())


if __name__ == "__main__":
    main()
