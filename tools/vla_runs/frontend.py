"""Install, test and build an isolated frontend with shared offline npm packages."""

import argparse
from pathlib import Path

from .tool_cache import default_root, run_tool

STEPS = (
    ("npm.log", ["ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"]),
    ("frontend.log", ["test"]),
    ("typecheck.log", ["run", "typecheck"]),
    ("build.log", ["run", "build"]),
)


def prepare_frontend(frontend: Path, logs: Path) -> tuple[Path, Path]:
    frontend = frontend.resolve(strict=True)
    for expected in ("package.json", "package-lock.json"):
        if not (frontend / expected).is_file():
            raise FileNotFoundError(frontend / expected)
    installed = frontend / "node_modules"
    if installed.exists() or installed.is_symlink():
        raise FileExistsError("Use a fresh frontend snapshot for npm ci")
    logs = logs.resolve()
    if any((logs / name).exists() for name, _ in STEPS):
        raise FileExistsError(f"Select an evidence directory with no previous run logs: {logs}")
    logs.mkdir(parents=True, exist_ok=True)
    return frontend, logs


def open_log(path: Path):
    return path.open("xb")


def run_frontend(frontend: Path, logs: Path, root: Path) -> int:
    frontend, logs = prepare_frontend(frontend, logs)
    if root.resolve().is_relative_to(frontend) or frontend.is_relative_to(root.resolve()):
        raise ValueError("Use separate frontend and shared cache paths")
    for log, args in STEPS:
        with open_log(logs / log) as output:
            status = run_tool("npm", args, root, cwd=frontend, offline=True, stdout=output)
        if status.returncode:
            return status.returncode
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", type=Path, required=True)
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args()
    try:
        exit_code = run_frontend(args.frontend, args.logs, args.root or default_root())
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    if exit_code:
        print(f"Frontend command returned {exit_code}. Check logs under {args.logs}.")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
