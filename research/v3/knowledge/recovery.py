"""Validate an owner-03 checkpoint before restarting any dependent job.

This command is deliberately read-only. Unknown release or event state requires
explicit reconciliation, never an automatic reissue or a new checkout.
"""
import hashlib
import math
import json
import os
import re
import stat
import subprocess
from pathlib import Path, PureWindowsPath
from uuid import uuid4

PLAN = "7b07ca923d338a820d5f0506272d14569e43bb472a30c982c67e2f60d6dd44ca"
AUDIT = "cacd978026aadee4b95254e6c16667956927fc1f2336c5e8b534719ba86cc22d"
BASE = "44f2f5db6c670c2e6866373b7e626d57704a10b3"
PARENT = "4a366391c89bfc61ef4bcbc5906dac3357c23413"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def no_links(path):
    for item in [path, *path.parents]:
        if os.path.lexists(item):
            attrs = getattr(item.lstat(), "st_file_attributes", 0)
            require(not item.is_symlink() and not attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    "link or reparse point")


def unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "duplicate field")
    return result


def finite(text):
    number = float(text)
    require(math.isfinite(number), "nonfinite number")
    return number


def load_json(path):
    no_links(path)
    raw = path.read_bytes()
    require(b"\r" not in raw, "non-LF JSON")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_float=finite,
                      parse_constant=lambda _: require(False, "nonfinite number"))


def publish(path, obj, *, mutable=False):
    """Write a trusted destination with atomic no-clobber by default."""
    no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    temp = path.with_name(f".{uuid4().hex}.tmp")
    with temp.open("xb") as fp:
        fp.write(raw)
        fp.flush()
        os.fsync(fp.fileno())
    try:
        if mutable:
            os.replace(temp, path)
        elif os.name == "nt":
            temp.rename(path)
        else:
            os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def checked_path(root, rel):
    require(isinstance(rel, str) and "\\" not in rel, "unsafe path")
    path = root
    no_links(path)
    for part in rel.split("/"):
        require(re.fullmatch(r"[A-Za-z0-9_.+-]+", part) and not part.endswith(".")
                and not PureWindowsPath(part).is_reserved(), "unsafe component")
        require(part in os.listdir(path), "missing or wrong case")
        path = path / part
        no_links(path)
    require(path.is_file(), "not a file")
    return path


def check_files(root, entries):
    seen = set()
    for row in entries:
        name = row["path"]
        require(name.casefold() not in seen, "duplicate entry")
        seen.add(name.casefold())
        path = checked_path(root, name)
        require(path.stat().st_size == row["bytes"] and digest(path) == row["sha256"],
                "size or digest changed")


def verify_plan(root):
    manifest = checked_path(root, "PLAN-MANIFEST.json")
    require(digest(manifest) == PLAN, "wrong plan")
    plan = load_json(manifest)
    require(plan["version"] == "3.0-plan.2" and plan["status"] == "READY"
            and len(plan["files"]) == 29 and len(os.listdir(root)) == 30, "plan inventory")
    check_files(root, [dict(meta, path=name) for name, meta in plan["files"].items()])


def check_dependencies(expected, refs, known):
    require(sorted(expected) == sorted(ref["id"] for ref in refs), "dependency inventory")
    for ref in refs:
        item = known[ref["id"]]
        require(item["state"] == "PASS" and item["receipt_sha256"] == ref["sha"]
                and re.fullmatch("[0-9a-f]{64}", ref["sha"]), "dependency mismatch")


def git(root, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "-C", root, *args],
                                   text=True).strip()


def check_git_paths(paths):
    for p in paths:
        require(p.startswith(("research/v3/knowledge/", "engine/tests/v3_knowledge/"))
                and "\\" not in p and not set(p.split("/")) & {"", ".", ".."}, "ownership drift")


def check_environment(folder):
    meta = load_json(folder / "environment.json")
    req = checked_path(folder, "requirements.txt")
    require(digest(req) == meta["requirements_sha256"], "lock changed")
    entries = [line for line in req.read_text("utf-8").splitlines()
               if line.strip() and not line.startswith("#")]
    expected = ["{name}=={version} --hash=sha256:{sha256}".format(**wheel)
                for wheel in meta["wheels"]]
    require(entries and entries == expected, "wheel list mismatch")
    wheels = folder / "wheels"
    no_links(wheels)
    require(len(os.listdir(wheels)) == len(entries), "wheel inventory")
    check_files(wheels, [dict(r, path=r["filename"]) for r in meta["wheels"]])


def verify(workspace, base):
    plan = base / "02-planning"
    verify_plan(plan)
    owner = load_json(plan / "OWNERSHIP.json")
    branch = owner["branches"]["03"]
    require(workspace.resolve() == Path(branch["worktree"]) and
            git(workspace, "branch", "--show-current") == branch["ref"] and
            git(workspace, "merge-base", BASE, "HEAD") == BASE, "wrong checkout")
    for command in (("diff", "--no-renames", "--name-only", "-z", BASE, "HEAD"),
                    ("diff", "--no-renames", "--name-only", "-z", "HEAD"),
                    ("diff", "--cached", "--no-renames", "--name-only", "-z", "HEAD"),
                    ("ls-files", "--others", "--exclude-standard", "-z")):
        result = subprocess.check_output(["git", "--no-optional-locks", "-C", workspace, *command])
        check_git_paths(result.decode("utf-8").split("\0")[:-1])
    audit = base / "01-foundation"
    manifest = checked_path(audit, "MANIFEST.json")
    require(digest(manifest) == AUDIT, "audit changed")
    inventory = json.loads(manifest.read_text("utf-8-sig"))["files"]
    require(len(inventory) == 42, "audit count")
    for name, meta in inventory.items():
        require(digest(checked_path(audit, name)) == meta["sha256"], "audit file changed")
    f = Path(owner["roots"]["foundation"])
    require(git(f, "branch", "--show-current") == owner["branches"]["foundation"]["ref"]
            and git(f, "rev-parse", "HEAD") == BASE and git(f, "rev-parse", "HEAD^") == PARENT
            and not git(f, "status", "--porcelain"), "foundation mismatch")
    out = base / "03-knowledge"
    for name in owner["owners"]["03"]["progress"]:
        checked_path(out, name)
    state = load_json(out / "STATE.json")
    require(state["owner"] == "03" and state["plan_manifest_sha256"] == PLAN
            and state["foundation_sha"] == BASE and state["branch"] == branch["ref"]
            and state["head"] == git(workspace, "rev-parse", "HEAD"), "checkpoint drift")
    tasks = {t["id"]: t for t in load_json(plan / "TASKS.json")["tasks"] if t["owner"] == "03"}
    known = state["tasks"]
    require(tasks.keys() == known.keys(), "owner graph mismatch")
    for key, item in known.items():
        require(item["depends_on"] == tasks[key]["depends_on"], "graph drift")
        if not item["receipt_sha256"]:
            require(item["state"] in {"PLANNED", "WAITING", "IN_PROGRESS"}, "missing receipt")
            continue
        loc = f"coordination/03/{key}/{item['attempt']}/receipt.json"
        path = checked_path(base, loc)
        require(digest(path) == item["receipt_sha256"], "changed receipt")
        r = load_json(path)
        require((r["owner"], r["id"], r["state"], r["plan_manifest_sha256"], r["attempt"])
                == ("03", key, item["state"], PLAN, item["attempt"]), "receipt mismatch")
        require(re.fullmatch("[0-9a-f]{40}", r["code_sha"]) and
                git(workspace, "merge-base", "HEAD", r["code_sha"]) == r["code_sha"],
                "unrelated code")
        if r["state"] == "PASS":
            check_dependencies(item["depends_on"], r["dependency_receipts"], known)
            require(r["commands"] and r["commands"][-1]["exit"] == 0, "no passing check")
        for field in ["inputs", "outputs"]:
            rows = r[field]
            check_files(base, [x for x in rows if not x["path"].startswith("git/")])
            for entry in rows:
                if entry["path"].startswith("git/"):
                    rel = entry["path"][4:]
                    require(rel.startswith(tuple(owner["owners"]["03"]["git"])), "outside git scope")
                    blob = subprocess.check_output(["git", "-C", workspace, "show",
                                                    r["code_sha"] + ":" + rel])
                    require(len(blob) == entry["bytes"] and
                            hashlib.sha256(blob).hexdigest() == entry["sha256"], "git evidence")
        for cmd in r["commands"]:
            require(digest(checked_path(base, cmd["log"])) == cmd["log_sha256"], "log changed")
    if known["K05"]["state"] == "PASS":
        for profile in ("data", "scorer", "tokenizer-cpu"):
            check_environment(out / "locks" / profile)
    index = load_json(out / "RELEASE-INDEX.json")
    events = [base / "coordination" / actor / "events" for actor in ("03", "04")]
    require(not any(list(root.glob("*/*.json")) for root in events) and not index["releases"]
            and not list((out / "releases").glob("*/*")), "verify offers before resuming")
    return dict(head=state["head"], next_id=state["next_id"], tasks=len(tasks),
                receipts=sum(bool(i["receipt_sha256"]) for i in known.values()),
                dirty=bool(git(workspace, "status", "--porcelain")))


if __name__ == "__main__":
    print(json.dumps(verify(Path.cwd(), Path.home() / ".codex/vietlaw-v3")))
