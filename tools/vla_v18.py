"""Rebuild the frozen V15 Beta v18 webroot offline, independently of HEAD."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DIST = "VietLawAssist_Cloud_V2/frontend/dist/"
DIGEST = "71a62de13d1299815affe74959f586e936513822a9cdfe2a0f3bc8dbfd022763"
ENGINE = "6f3131c63fb38168ce73f25fe6f836a24705064e"


def lock():
    data = json.loads(Path(__file__).with_name("v18.lock.json").read_bytes())
    raw = json.dumps(data["files"], sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(raw).hexdigest() != DIGEST or data["bundle_sha256"] != DIGEST:
        raise ValueError("Invalid production manifest")
    return data


def static_sets(data):
    legacy = set(data["legacy_assets"])
    static = {k for k in data["files"] if k.startswith(DIST)}
    if not legacy <= static or len(legacy) != 78 or len(static) != 230:
        raise ValueError("Invalid asset list")
    return static - legacy, legacy


def checked(raw, expected, text=True):
    if hashlib.sha256(raw).hexdigest() == expected:
        return raw
    if text:
        lf = raw.replace(b"\r\n", b"\n")
        for candidate in (lf, lf.replace(b"\n", b"\r\n")):
            if hashlib.sha256(candidate).hexdigest() == expected:
                return candidate
    raise ValueError("SHA-256 mismatch")


def stage(output, inputs, dist):
    if output.exists():
        raise FileExistsError(output)
    data = lock()
    current, legacy = static_sets(data)
    if dist is None:
        dist = ROOT / DIST
    if {DIST + p.relative_to(dist).as_posix() for p in dist.rglob("*") if p.is_file()} != current:
        raise ValueError("Expected the exact 152-file V18 build in dist")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        release = Path(tmp) / "release"
        for name, digest in data["files"].items():
            target = release / "webroot" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            external = name in legacy or name == "civil.db"
            if external:
                raw = (inputs / name).read_bytes()
            elif name in current:
                raw = (dist / name[len(DIST):]).read_bytes()
            else:
                revision = data["sha"]
                if name.endswith(("/backend/app.py", "/backend/study_scope.py")):
                    revision = ENGINE
                elif name.endswith("/deploy/pilot_accounts.py"):
                    revision = data["legacy_account_module"]
                raw = subprocess.check_output(["git", "cat-file", "blob", revision + ":" + name], cwd=ROOT)
            try:
                target.write_bytes(checked(raw, digest, not external and name not in current))
            except ValueError as exc:
                raise ValueError(name) from exc
        (release / "receipt.json").write_text(json.dumps(data, indent=2), encoding="utf8")
        release.rename(output)
    print(DIGEST, len(data["files"]), output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory outside the checkout")
    parser.add_argument("inputs", type=Path, help="Root with civil.db and the 78 legacy assets")
    parser.add_argument("--dist", type=Path, help="Fresh V18 Vite output")
    args = parser.parse_args()
    stage(args.output, args.inputs, args.dist)
