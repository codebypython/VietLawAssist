"""Verify the immutable P18 offline bundle and its separately pinned worker."""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import subprocess

FOUNDATION = "44f2f5db6c670c2e6866373b7e626d57704a10b3"
P18 = "4a366391c89bfc61ef4bcbc5906dac3357c23413"
BUNDLE = "71a62de13d1299815affe74959f586e936513822a9cdfe2a0f3bc8dbfd022763"
PACKAGE_RECEIPT = "7d667bed2ea16248fec122243c9c85de2c08bbe28e44081d25ffe9f87f1cf139"
PLAN = "7b07ca923d338a820d5f0506272d14569e43bb472a30c982c67e2f60d6dd44ca"
ACCOUNT = "VietLawAssist_Cloud_V2/deploy/pilot_accounts.py"
WORKER = "VietLawAssist_Cloud_V2/deploy/modal_inference.py"
EXCEPTIONS = {
    "VietLawAssist_Cloud_V2/backend/app.py": "6f3131c63fb38168ce73f25fe6f836a24705064e",
    "VietLawAssist_Cloud_V2/backend/study_scope.py": "6f3131c63fb38168ce73f25fe6f836a24705064e",
    ACCOUNT: "4791cc5e28b7a809d67509f634a3fbb407eea0cf",
}
ROOT = Path(__file__).resolve().parents[3]


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _unique(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError(f"duplicate key {key!r}")
        values[key] = value
    return values


def read_json(path: Path):
    return json.loads(path.read_bytes(), object_pairs_hook=_unique)


def _link(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _checked_hash(path: Path) -> str:
    if _link(path) or not path.is_file():
        raise ValueError(f"expected an ordinary file: {path}")
    return digest(path.read_bytes())


def verify_webroot(root: Path, expected: dict[str, str]) -> dict[str, str]:
    root = root.absolute()
    if any(_link(parent) for parent in (root, *root.parents)) or not root.is_dir():
        raise ValueError("expected an ordinary webroot")
    for name, sha in expected.items():
        rel = PurePosixPath(name)
        if (not name or rel.as_posix() != name or rel.is_absolute() or ".." in rel.parts
                or "\\" in name or ":" in name or PureWindowsPath(name).is_reserved()):
            raise ValueError(f"unsafe path in manifest: {name!r}")
        if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise ValueError(f"invalid SHA-256 for {name!r}")

    def walk_error(error):
        raise error

    files: dict[str, Path] = {}
    for folder, directories, names in os.walk(root, onerror=walk_error):
        for directory in directories:
            if _link(Path(folder) / directory):
                raise ValueError("webroot contains a directory link")
        for name in names:
            path = Path(folder) / name
            files[path.relative_to(root).as_posix()] = path
    if files.keys() != expected.keys():
        missing = sorted(expected.keys() - files.keys())
        extra = sorted(files.keys() - expected.keys())
        raise ValueError(f"webroot inventory mismatch: {missing=}, {extra=}")

    hashes = {name: _checked_hash(files[name]) for name in sorted(files)}
    changed = [name for name in hashes if hashes[name] != expected[name]]
    if changed:
        raise ValueError(f"webroot hash mismatch: {changed}")
    return hashes


def same_source(left: bytes, right: bytes) -> bool:
    return left.replace(b"\r\n", b"\n") == right.replace(b"\r\n", b"\n")


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", "--no-optional-locks", *args], cwd=repo,
    )


def git_blob(repo: Path, revision: str, name: str) -> bytes:
    return _git(repo, "cat-file", "blob", f"{revision}:{name}")


def _assignments(tree: ast.Module) -> dict[str, ast.expr]:
    return {
        target.id: node.value
        for node in tree.body if isinstance(node, ast.Assign)
        for target in node.targets if isinstance(target, ast.Name)
    }


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    return next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == name)


def worker_profile(raw: bytes) -> dict:
    """Read the source declaration without importing the Modal SDK."""
    tree = ast.parse(raw)
    names = _assignments(tree)
    command = next(item.value for item in _function(tree, "serve_command").body
                   if isinstance(item, ast.Return))
    assert isinstance(command, ast.List)
    args = [ast.literal_eval(names[item.id] if isinstance(item, ast.Name) else item)
            for item in command.elts]
    options = dict(zip(args[3::2], args[4::2], strict=False))
    registration = [call for call in ast.walk(_function(tree, "register"))
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)]
    cls = next(item for item in registration if item.func.attr == "cls")
    concurrent = next(item for item in registration if item.func.attr == "concurrent")
    keywords = {arg.arg: arg.value for arg in cls.keywords}
    limits = {
        "model": ast.literal_eval(names["MODEL"]),
        "revision": ast.literal_eval(names["MODEL_REVISION"]),
        "image": ast.literal_eval(names["VLLM_IMAGE"]),
        "quantization": options["--quantization"],
        "dtype": options["--dtype"],
        "max_model_len": int(options["--max-model-len"]),
        "max_num_seqs": int(options["--max-num-seqs"]),
        "max_output_tokens": ast.literal_eval(names["MAX_TOKENS"]),
        "max_inputs": ast.literal_eval(concurrent.keywords[0].value),
        "gpu": ast.literal_eval(keywords["gpu"]),
        "max_containers": ast.literal_eval(keywords["max_containers"]),
        "min_containers": ast.literal_eval(keywords["min_containers"]),
    }
    expected = {
        "model": "Qwen/Qwen2.5-7B-Instruct-AWQ",
        "revision": "b25037543e9394b818fdfca67ab2a00ecc7dd641",
        "image": "vllm/vllm-openai@sha256:8672d9356d4f4474695fd69ef56531d9e482517da3b31feb9c975689332a4fb0",
        "quantization": "awq_marlin", "dtype": "half",
        "max_model_len": 8192, "max_num_seqs": 4, "max_output_tokens": 2048,
        "max_inputs": 4, "gpu": "L4", "max_containers": 1, "min_containers": 0,
    }
    if limits != expected:
        raise ValueError("worker declaration drift")
    return {
        **limits, "path": WORKER, "source_sha256": digest(raw), "in_webroot": False,
        "serve_command": args, "runtime_verified": False,
        "live_image_id": None, "live_weight_digests": None, "tokenizer_digest": None,
    }


def account_schema(raw: bytes) -> int:
    return ast.literal_eval(_assignments(ast.parse(raw))["_SCHEMA_VERSION"])


def create_lock(vla_root: Path, repo: Path = ROOT) -> dict:
    """Bind the verified package to its Git provenance without starting inference."""
    audit = vla_root / "01-foundation"
    plan = vla_root / "02-planning" / "PLAN-MANIFEST.json"
    package = vla_root / "rebuilt-v18"
    webroot = package / "webroot"
    receipt = package / "receipt.json"
    if _checked_hash(plan) != PLAN or _checked_hash(receipt) != PACKAGE_RECEIPT:
        raise ValueError("plan or archived package receipt drift")
    pinned_package = git_blob(repo, FOUNDATION, "tools/v18.lock.json")
    original = read_json(receipt)
    if original != json.loads(pinned_package, object_pairs_hook=_unique):
        raise ValueError("packaged receipt differs from the foundation lock")

    if _git(repo, "rev-parse", f"{FOUNDATION}^").decode().strip() != P18:
        raise ValueError("foundation parent differs")
    if _git(repo, "diff", "--name-only", P18, FOUNDATION, "--",
            "VietLawAssist_Cloud_V2", "engine/app").strip():
        raise ValueError("application source differs between P18 and F")
    if _git(repo, "merge-base", "HEAD", FOUNDATION).decode().strip() != FOUNDATION:
        raise ValueError("integration checkout does not descend from foundation")

    expected = original["files"]
    metadata = json.dumps(expected, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    if len(expected) != 309 or original["bundle_sha256"] != BUNDLE or digest(metadata.encode()) != BUNDLE:
        raise ValueError("309-file bundle pin does not match")
    files = verify_webroot(webroot, expected)
    p18_tree = set(_git(repo, "ls-tree", "-r", "--name-only", "-z", P18).decode().split("\x00"))
    comparison = {"exact": 0, "only_line_endings": 0, "outside_git": 0}
    exceptions = {}
    for name, sha in files.items():
        if name not in p18_tree:
            comparison["outside_git"] += 1
            continue
        released = (webroot / name).read_bytes()
        source = git_blob(repo, P18, name)
        if source == released:
            comparison["exact"] += 1
        elif same_source(source, released):
            comparison["only_line_endings"] += 1
        elif name in EXCEPTIONS:
            pin = git_blob(repo, EXCEPTIONS[name], name)
            if not same_source(pin, released):
                raise ValueError(f"package exception {name} does not match its pinned source")
            exceptions[name] = {
                "source_ref": EXCEPTIONS[name], "p18_webroot_sha256": sha,
                "p18_git_sha256": digest(source), "pinned_git_sha256": digest(pin),
                "exact_pinned_bytes": pin == released,
            }
        else:
            raise ValueError(f"unregistered content difference: {name}")
    if exceptions.keys() != EXCEPTIONS.keys() or comparison != {
        "exact": 7, "only_line_endings": 68, "outside_git": 231,
    }:
        raise ValueError("P18 Git parity drift")

    worker = git_blob(repo, FOUNDATION, WORKER)
    if WORKER in files or worker != git_blob(repo, P18, WORKER):
        raise ValueError("worker must be pinned apart from webroot at the same Git source")
    schemas = {
        "p18_webroot": account_schema((webroot / ACCOUNT).read_bytes()),
        "p18_git": account_schema(git_blob(repo, P18, ACCOUNT)),
        "foundation": account_schema(git_blob(repo, FOUNDATION, ACCOUNT)),
    }
    if schemas != {"p18_webroot": 1, "p18_git": 2, "foundation": 2}:
        raise ValueError("account schema drift")
    history = read_json(audit / "regression.json")
    return {
        "version": "3.0-plan.2",
        "scope": "offline P18 bundle and Git worker declaration",
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "foundation": {"sha": FOUNDATION, "parent": P18, "account_schema": schemas["foundation"]},
        "p18": {
            "git_sha": P18, "git_account_schema": schemas["p18_git"],
            "account_schema": schemas["p18_webroot"], "files_verified": len(files),
            "files": files, "bundle_sha256": BUNDLE, "package_receipt_sha256": PACKAGE_RECEIPT,
            "git_lock_sha256": digest(pinned_package),
            "root": webroot.as_posix(), "git_comparison": comparison,
            "source_exceptions": exceptions, "flags": original["flags"],
            "admin": original["admin"], "book_rag": original["book_rag"],
            "corpus": {"path": "civil.db", "sha256": files["civil.db"],
                       "articles": original["articles"], "clauses": original["clauses"]},
            "worker": worker_profile(worker),
        },
        "known_failures": {"p18_git": history["control-cloud"]["failed"],
                           "foundation": history["same-cloud"]["failed"]},
        "runtime": {
            "probe_kind": "loopback fixture only",
            "mock_qualified_for_e05": False,
            "model_loaded": False,
            "isolated_store": "disposable temporary root; in-memory backing; synthetic accounts",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vla_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    record = create_lock(args.vla_root)
    with args.output.open("x", encoding="utf-8", newline="\n") as target:
        json.dump(record, target, ensure_ascii=False, indent=2)
        target.write("\n")
    print(f"verified {record['p18']['files_verified']} files, {record['p18']['bundle_sha256']}")


if __name__ == "__main__":
    main()
