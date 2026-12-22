"""Build and verify an immutable, local V3 staging preflight."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

CLOUD = "VietLawAssist_Cloud_V2"
FRONTEND = f"{CLOUD}/frontend"
DIST = f"{FRONTEND}/dist"
TOKEN_DIR = f"{CLOUD}/runtime_data/tokenizer"
SCHEMA = "vietlaw-staging-preflight-v1"
MODEL_REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
TOKEN_DIGESTS = {
    "tokenizer.json": "c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
    "tokenizer_config.json": "5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583",
}
STAGING_ENV = "vla-v3-staging"
MODULE_ROOTS = (
    f"{CLOUD}.deploy.dashboard",
    f"{CLOUD}.deploy.student_web",
    f"{CLOUD}.deploy.volume_snapshots",
    "research.v3.unified.academic",
    "research.v3.unified.legal_corpus",
)
STATIC = {"index.html", "homepage.html", "account-entry.js", "account-entry.css"}
ASSET = re.compile(r"assets/[a-zA-Z0-9_.-]+\.(?:css|js|mjs|woff2?|ttf|svg|png|webp)")
MODULE = re.compile(
    rf"(?:{CLOUD}(?:/(?:backend|contracts|data|deploy|rag|symbolic))?|"
    r"research(?:/v3(?:/(?:knowledge|unified))?)?)/[a-z_][a-z_0-9]*\.py"
)
FRONTEND_ROOT = {
    "index.html", "package.json", "package-lock.json", "postcss.config.js",
    "tailwind.config.js", "tokens.json", "tsconfig.json", "vite.config.ts",
}
FRONTEND_SOURCE_ASSETS = {"src/VietLaw-on-tap.pdf", "src/VietLaw-8-bai.html"}
FRONTEND_SRC = re.compile(r"src/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_.-]+\.(?:css|json|svg|ts|tsx)")
REQUIRED = {
    "civil.db", "academic.sqlite", "requirements.txt", f"{CLOUD}/data/study_concepts.json",
    *(f"{TOKEN_DIR}/{name}" for name in TOKEN_DIGESTS),
    *(f"{DIST}/{name}" for name in STATIC),
    *(f"{name.replace('.', '/')}.py" for name in MODULE_ROOTS),
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def _file(path: Path, *, root: Path | None = None) -> Path:
    if not path.is_file() or _link(path):
        raise ValueError(f"Expected a regular file: {path.name}")
    if root is not None:
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"File escapes its input root: {path.name}")
        for parent in path.parents:
            if parent == root:
                break
            if _link(parent):
                raise ValueError(f"Linked input directory: {parent.name}")
    return path


def _tree(root: Path) -> dict[str, Path]:
    if not root.is_dir() or _link(root):
        raise ValueError("Expected a regular artifact directory")
    paths = {}
    for path in root.rglob("*"):
        if _link(path) or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Linked artifact: {path.name}")
        if not path.is_dir():
            paths[path.relative_to(root).as_posix()] = _file(path, root=root)
    return paths


def _record(path: Path) -> dict:
    return {"sha256": _file_sha(path), "bytes": path.stat().st_size}


def _runtime_file(name: str) -> bool:
    if name in REQUIRED or MODULE.fullmatch(name):
        return True
    return name.startswith(DIST + "/") and ASSET.fullmatch(name[len(DIST)+1:]) is not None


def _inventory(root: Path) -> dict[str, dict]:
    paths = _tree(root)
    unexpected = sorted(name for name in paths if not _runtime_file(name))
    if unexpected:
        raise ValueError(f"Unexpected runtime files: {unexpected}")
    missing = sorted(REQUIRED - paths.keys())
    if missing:
        raise ValueError(f"Missing runtime files: {missing}")
    if not any(name.startswith(f"{DIST}/assets/") and name.endswith(".js") for name in paths):
        raise ValueError("Frontend has no compiled JavaScript")
    return {name: _record(path) for name, path in sorted(paths.items())}


def _legal_source(file: Path, report: Path, key: str) -> dict:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = file.with_name(file.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("Snapshot still has a SQLite sidecar")
    expected = json.loads(_file(report).read_bytes()).get(key)
    digest = _file_sha(_file(file))
    if expected != digest:
        raise ValueError("Corpus audit does not match the database")
    with sqlite3.connect(file.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
    return {"sha256": digest, "audit_sha256": _file_sha(report)}


def _modules(root: Path) -> dict[str, Path]:
    """Follow local imports from the ASGI gateway and the two corpus loaders."""
    pending = list(MODULE_ROOTS)
    inspected: set[str] = set()
    modules: dict[str, Path] = {}
    while pending:
        module = pending.pop()
        if module in inspected or module.split(".")[0] not in {CLOUD, "research"}:
            continue
        inspected.add(module)
        parts = module.split(".")
        stem = "/".join(parts)
        candidates = [f"{stem}.py", f"{stem}/__init__.py"]
        name = next((candidate for candidate in candidates if (root / candidate).is_file()), None)
        if name is None:
            if module in MODULE_ROOTS:
                raise ValueError(f"Required runtime module is missing: {module}")
            continue
        if not MODULE.fullmatch(name):
            raise ValueError(f"Runtime imports outside the package allowlist: {name}")
        path = _file(root / name, root=root)
        modules[name] = path
        package = parts if name.endswith("/__init__.py") else parts[:-1]
        pending.extend(".".join(parts[:end]) for end in range(1, len(parts)))
        for node in ast.walk(ast.parse(path.read_bytes(), filename=name)):
            if isinstance(node, ast.Import):
                pending.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = package[:len(package) + 1 - node.level] if node.level else []
                suffix = (node.module or "").split(".") if node.module else []
                source = ".".join(base + suffix)
                if source:
                    pending.append(source)
                    pending.extend(f"{source}.{alias.name}" for alias in node.names if alias.name != "*")
    return modules


def _copy_verified(source: Path, target: Path, digest: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    if _file_sha(target) != digest:
        raise ValueError(f"Input changed during the copy: {source.name}")


def _frontend(root: Path, build: Path, runtime: Path) -> dict:
    source = root / FRONTEND
    paths = {name: _file(source / name, root=source) for name in FRONTEND_ROOT}
    for directory in ("src", "public"):
        for name, path in _tree(source / directory).items():
            relative = f"{directory}/{name}"
            if (relative in FRONTEND_SOURCE_ASSETS or FRONTEND_SRC.fullmatch(relative)
                    or (directory == "public" and name in STATIC - {"index.html"})):
                paths[relative] = path
    if not ({"src/main.tsx", *FRONTEND_SOURCE_ASSETS, *(f"public/{name}" for name in STATIC - {"index.html"})} <= paths.keys()):
        raise ValueError("Frontend source tree is incomplete")
    sources = {name: _file_sha(path) for name, path in sorted(paths.items())}
    for name, path in paths.items():
        _copy_verified(path, build / name, sources[name])
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    node = shutil.which("node")
    if not npm or not node:
        raise ValueError("Node.js and npm are required to build the frontend")
    subprocess.run([npm, "ci", "--offline", "--no-audit", "--no-fund"], cwd=build, check=True)
    subprocess.run([npm, "run", "typecheck"], cwd=build, check=True)
    subprocess.run([npm, "run", "build"], cwd=build, check=True)
    for name, path in _tree(build / "dist").items():
        if name not in STATIC and not ASSET.fullmatch(name):
            raise ValueError(f"Unexpected compiled frontend file: {name}")
        _copy_verified(path, runtime / DIST / name, _file_sha(path))
    if any(_file_sha(path) != sources[name] for name, path in paths.items()):
        raise ValueError("Frontend source changed during the build")
    return {"node": subprocess.check_output([node, "--version"], text=True).strip(),
            "npm": subprocess.check_output([npm, "--version"], text=True).strip(), "inputs": sources}


def _manifest_env(files: dict[str, dict]) -> dict[str, str]:
    return {
        "VIETLAW_V3_ENABLED": "1",
        "VIETLAW_V3_ACCOUNTS": "pilot1,pilot2",
        "VIETLAW_V3_LEGAL_DB": "/root/civil.db",
        "VIETLAW_V3_LEGAL_SHA256": files["civil.db"]["sha256"],
        "VIETLAW_V3_ACADEMIC_DB": "/root/academic.sqlite",
        "VIETLAW_V3_ACADEMIC_SHA256": files["academic.sqlite"]["sha256"],
        "VIETLAW_V3_TOKENIZER_PATH": "/root/" + TOKEN_DIR,
        "VIETLAW_LOAD_NEURAL_MODELS": "0",
    }


def prepare(repo: Path, output: Path, legal: Path, academic: Path, tokenizer: Path) -> str:
    """Copy allowlisted inputs, build a clean frontend and publish one new directory."""
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Output already exists: {output.name}")
    if not output.parent.is_dir():
        raise ValueError("Output parent must already exist")
    repo = repo.resolve()
    git = lambda *args: subprocess.check_output(["git", *args], cwd=repo, text=True).strip()
    if Path(git("rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("Expected the repository root")
    revision = git("rev-parse", "HEAD")
    worktree_dirty = bool(git("status", "--porcelain"))
    legal_pin = _legal_source(legal, legal.with_name("audit.json"), "sqlite_sha256")
    academic_pin = _legal_source(academic, academic.with_name("audit.json"), "academic_sqlite_sha256")
    with tempfile.TemporaryDirectory(prefix="vla-stage-", dir=output.parent) as temporary:
        scratch = Path(temporary)
        package = scratch / "package"
        runtime = package / "webroot"
        runtime.mkdir(parents=True)
        frontend = _frontend(repo, scratch / "frontend-build", runtime)
        source_files = _modules(repo)
        catalog = f"{CLOUD}/data/study_concepts.json"
        source_files[catalog] = _file(repo / catalog, root=repo)
        source_digests = {name: _file_sha(path) for name, path in source_files.items()}
        requirements = _file(repo / f"{CLOUD}/deploy/requirements-backend.txt", root=repo).read_bytes()
        if b"tokenizers==" in requirements or b"jinja2==" in requirements.lower():
            raise ValueError("V3 requirements must be declared only once")
        (runtime / "requirements.txt").write_bytes(
            requirements.rstrip() + b"\nJinja2==3.1.6\ntokenizers==0.21.1\n"
        )
        for name, path in source_files.items():
            _copy_verified(path, runtime / name, source_digests[name])
        _copy_verified(legal, runtime / "civil.db", legal_pin["sha256"])
        _copy_verified(academic, runtime / "academic.sqlite", academic_pin["sha256"])
        for name, digest in TOKEN_DIGESTS.items():
            _copy_verified(_file(tokenizer / name, root=tokenizer), runtime / TOKEN_DIR / name, digest)
        if (git("rev-parse", "HEAD") != revision
                or _modules(repo).keys() != source_files.keys() - {catalog}
                or any(_file_sha(path) != source_digests[name] for name, path in source_files.items())):
            raise ValueError("Backend source changed during packaging")
        files = _inventory(runtime)
        manifest = {
            "schema": SCHEMA, "source": {"git_revision": revision, "worktree_dirty": worktree_dirty},
            "purpose": "local-preflight", "deployment_authorized": False,
            "runtime": {"python": "3.11", "neural_retrieval": False, "env": _manifest_env(files)},
            "staging": {"modal_profile": "vietlawassist-research", "modal_environment": STAGING_ENV},
            "frontend": frontend, "corpora": {"legal": legal_pin, "academic": academic_pin},
            "model": {"expected_repository": "Qwen/Qwen2.5-7B-Instruct",
                      "expected_revision": MODEL_REVISION, "worker": None, "adapter": None},
            "files": files,
        }
        record = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        (package / "manifest.json").write_bytes(record)
        verify(package, _sha(record))
        package.rename(output)
    return _sha(record)


def verify(package: Path, expected_manifest_sha256: str) -> dict:
    """Verify exact files against an independently recorded manifest hash."""
    if {path.name for path in package.iterdir()} != {"manifest.json", "webroot"} or _link(package):
        raise ValueError("Unexpected artifact layout")
    record = _file(package / "manifest.json", root=package).read_bytes()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_manifest_sha256) or _sha(record) != expected_manifest_sha256:
        raise ValueError("Manifest hash mismatch")
    manifest = json.loads(record)
    files = _inventory(package / "webroot")
    if (manifest["schema"] != SCHEMA or manifest["purpose"] != "local-preflight"
            or manifest["deployment_authorized"] is not False or manifest["files"] != files
            or manifest["runtime"]["env"] != _manifest_env(files)):
        raise ValueError("Runtime does not match the preflight manifest")
    for name, digest in TOKEN_DIGESTS.items():
        if files[f"{TOKEN_DIR}/{name}"]["sha256"] != digest:
            raise ValueError("Unexpected tokenizer revision")
    for kind, name in (("academic", "academic.sqlite"), ("legal", "civil.db")):
        if manifest["corpora"][kind]["sha256"] != files[name]["sha256"]:
            raise ValueError("Unexpected corpus revision")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    build = commands.add_parser("prepare")
    for flag in ("repo", "output", "legal", "academic", "tokenizer"):
        build.add_argument("--" + flag, required=True, type=Path)
    check = commands.add_parser("verify")
    check.add_argument("package", type=Path)
    check.add_argument("manifest_sha256")
    args = parser.parse_args()
    if args.action == "prepare":
        print(prepare(args.repo, args.output, args.legal, args.academic, args.tokenizer))
    else:
        print(f"Verified {len(verify(args.package, args.manifest_sha256)['files'])} files")


if __name__ == "__main__":
    main()
