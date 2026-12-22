"""Replay Execution receipts without importing application code or opening a dataset."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import subprocess
import tempfile

PLAN = "7b07ca923d338a820d5f0506272d14569e43bb472a30c982c67e2f60d6dd44ca"
AUDIT = "cacd978026aadee4b95254e6c16667956927fc1f2336c5e8b534719ba86cc22d"
FOUNDATION = "44f2f5db6c670c2e6866373b7e626d57704a10b3"
REPO = Path(__file__).resolve().parents[3]
STATES = {"PASS", "BLOCKED", "FAIL", "DEFER", "QUARANTINED"}


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def ordinary(path):
    for node in (path, *path.parents):
        if node.is_symlink() or (node.exists() and getattr(node.lstat(), "st_file_attributes", 0) & 1024):
            raise ValueError(f"link at {node}")
    return path


def local(root: Path, relative: str) -> Path:
    path = PurePosixPath(relative)
    require(relative == path.as_posix() and path.parts and not path.is_absolute()
            and all(s not in (".", "..") and not s.endswith((".", " ")) and not PureWindowsPath(s).is_reserved()
                    and not any(c in s for c in ("\\", ":", "\0")) for s in path.parts), "invalid relative path")
    require(path.parts[0] in {"01-foundation", "02-planning", "03-knowledge", "04-execution", "coordination"},
            "outside evidence scope")
    if path.parts[0] == "03-knowledge":
        require(len(path.parts) > 1 and path.parts[1].casefold() not in
                {"sealed", "drafts", "quarantine", "releases", "tmp"}, "restricted knowledge")
    return ordinary(root / path)


def digest(file):
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def reference(root, path):
    relative = path.relative_to(root).as_posix()
    local(root, relative)
    return {"path": relative, "bytes": path.stat().st_size, "sha256": digest(path)}


def publish(path, data, *, mutable=False):
    """Immutable create by default, replace only caller-designated progress files."""
    ordinary(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    raw = (data if isinstance(data, str) else json.dumps(data, ensure_ascii=False,
                                                         indent=2, allow_nan=False)) + "\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(raw.encode())
        f.flush()
        os.fsync(f.fileno())
    try:
        if mutable:
            os.replace(tmp, path)
        elif os.name == "nt":
            tmp.rename(path)
        else:
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def verify_handoff(root):
    for folder, file, pin, count in (("02-planning", "PLAN-MANIFEST.json", PLAN, 29),
                                      ("01-foundation", "MANIFEST.json", AUDIT, 42)):
        artifact = local(root, f"{folder}/{file}")
        require(digest(artifact) == pin, file)
        manifest = json.loads(artifact.read_bytes())
        require(len(manifest["files"]) == count, "manifest size")
        if folder == "02-planning":
            require(manifest["version"] == "3.0-plan.2" and manifest["status"] == "READY"
                    and len(list(artifact.parent.iterdir())) == 30, "wrong plan")
        for name, meta in manifest["files"].items():
            target = local(root, f"{folder}/{name}")
            require(digest(target) == meta["sha256"] and
                    meta.get("bytes", target.stat().st_size) == target.stat().st_size, name)
    return {task["id"]: task for task in json.loads((root / "02-planning/TASKS.json").read_bytes())["tasks"]}


def check_receipt(root, path, pin):
    require(digest(ordinary(path)) == pin, "receipt digest")
    data = json.loads(path.read_bytes())
    for key in ("start_utc", "end_utc", "dependency_receipts", "rights", "scope",
                "gate_evidence", "unresolved", "next_id", "inputs", "outputs"):
        require(key in data, "missing " + key)
    expected = f"coordination/{data['owner']}/{data['id']}/{data['attempt']}/receipt.json"
    require(path.relative_to(root).as_posix() == expected and data["owner"] in {"03", "04"}, "wrong owner or ID")
    require(data["state"] in STATES and data["plan_manifest_sha256"] == PLAN and
            0 <= data["retry_count"] <= 3 and re.fullmatch("[0-9a-f]{40}", data["code_sha"]), "metadata")
    for entry in data["inputs"] + data["outputs"]:
        target = local(root, entry["path"])
        require(target.stat().st_size == entry["bytes"] and digest(target) == entry["sha256"], entry["path"])
    if data["state"] == "PASS":
        require(data["commands"] and data["outputs"] and data["gate_evidence"], "unsupported pass")
        require(any(item["exit"] == 0 for item in data["commands"]), "no successful check")
    for item in data["commands"]:
        require(item["command"] and type(item["exit"]) is int and
                digest(local(root, item["log"])) == item["log_sha256"], "invalid log")
    return data


def replay(root, plan):
    """Check every local attempt and pinned 03 dependencies. A PASS is scoped to its evidence."""
    verified = {}
    result = {}

    def check(task_id, path, pin, seen):
        require(task_id not in seen, "cycle")
        if (task_id, pin) in verified:
            return
        task = plan[task_id]
        row = check_receipt(root, path, pin)
        require(row["owner"] == task["owner"] and row["id"] == task_id, "task mismatch")
        deps = row["dependency_receipts"]
        if row["state"] == "PASS":
            require(sorted(d["id"] for d in deps) == sorted(task["depends_on"]), "dependency set")
        for dep in deps:
            name = dep["id"]
            require(name in task["depends_on"], "unexpected dependency")
            chain = local(root, f"coordination/{plan[name]['owner']}/{name}")
            matches = [f for f in chain.glob("*/receipt.json") if digest(ordinary(f)) == dep["sha"]]
            require(len(matches) == 1, f"unverified dependency {name}")
            # A blocker can cite a published negative receipt without accessing private inputs.
            if task["owner"] == "04" and row["state"] != "PASS" and plan[name]["owner"] == "03":
                blocked = json.loads(matches[0].read_bytes())
                require(blocked["owner"] == "03" and blocked["id"] == name and
                        blocked["plan_manifest_sha256"] == PLAN, "foreign blocker identity")
                continue
            check(name, matches[0], dep["sha"], seen | {task_id})
            if row["state"] == "PASS":
                require(verified[name, dep["sha"]] == "PASS", f"blocked dependency {name}")
        verified[task_id, pin] = row["state"]
        if task["owner"] == "04":
            result[task_id] = dict(state=row["state"], sha=pin, code_sha=row["code_sha"],
                                   receipt=path.relative_to(root).as_posix())

    for name, task in plan.items():
        if task["owner"] == "04":
            folder = local(root, f"coordination/04/{name}")
            for path in sorted(folder.glob("*/receipt.json"), key=lambda x: int(x.parent.name)):
                check(name, path, digest(ordinary(path)), set())
    return result


def check_index(root, index, rows):
    for task, pin in index.items():
        require(task in rows and rows[task]["sha"] == pin["sha"] and
                rows[task]["receipt"] == pin["receipt"], "index mismatch " + task)
        require(digest(local(root, pin["receipt"])) == pin["sha"], "changed receipt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root.absolute()
    plan = verify_handoff(root)
    rows = replay(root, plan)
    index = json.loads(local(root, "04-execution/EVIDENCE-INDEX.json").read_bytes())
    check_index(root, index["receipts"], rows)
    for sha in {v["code_sha"] for v in rows.values()}:
        for parent, child in ((FOUNDATION, sha), (sha, "HEAD")):
            subprocess.run(["git", "merge-base", "--is-ancestor", parent, child], cwd=REPO, check=True)
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
