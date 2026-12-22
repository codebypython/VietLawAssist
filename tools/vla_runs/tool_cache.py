"""Use a project-level package cache for child npm and uv processes."""

import argparse
from collections.abc import Mapping, Sequence
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess

TOOLS = ("npm", "uv")


def default_root(env: Mapping[str, str] = os.environ, system: str | None = None) -> Path:
    """A dedicated cache, separate from npm's and uv's user-level caches."""
    if env.get("VLA_TOOL_CACHE_ROOT"):
        return Path(env["VLA_TOOL_CACHE_ROOT"]).expanduser()
    system = system or platform.system()
    if system == "Windows":
        local = env.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        return Path(local) / "VietLawAssist" / "tool-cache"
    cache_home = env.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return Path(cache_home) / "vietlawassist" / "tool-cache"


def cache_path(
    root: Path, tool: str, system: str | None = None, machine: str | None = None
) -> Path:
    if tool not in TOOLS:
        raise ValueError(f"Unknown tool: {tool}")
    identity = f"{system or platform.system()}-{machine or platform.machine()}".lower()
    if not re.fullmatch(r"[a-z0-9_-]+", identity):
        raise ValueError(f"Unsupported platform namespace: {identity}")
    return root.resolve() / identity / tool


def cache_environment(
    tool: str, cache: Path, env: Mapping[str, str], *, offline: bool
) -> dict[str, str]:
    result = dict(env)
    if tool == "uv":
        result["UV_CACHE_DIR"] = str(cache)
        result.setdefault("UV_LINK_MODE", "copy")
        if offline:
            result["UV_OFFLINE"] = "1"
    elif tool == "npm":
        for name in tuple(result):
            if name.lower() == "npm_config_cache" or (offline and name.lower() == "npm_config_offline"):
                del result[name]
        result["NPM_CONFIG_CACHE"] = str(cache)
        if offline:
            result["NPM_CONFIG_OFFLINE"] = "true"
    else:
        raise ValueError(f"Unknown tool: {tool}")
    return result


def executable(tool: str) -> list[str]:
    if tool == "npm" and os.name == "nt":
        # The bundled CLI preserves literal argument boundaries without cmd.exe.
        node_path = shutil.which("node.exe")
        npm_wrapper = shutil.which("npm.cmd")
        if node_path:
            searches = [Path(node_path)]
            if npm_wrapper:
                searches.append(Path(npm_wrapper))
            for launch in searches:
                cli = launch.parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
                if cli.is_file():
                    return [node_path, str(cli)]
        raise FileNotFoundError("The installed Node.js and npm CLI could not be found on PATH")
    path = shutil.which(tool)
    if not path:
        raise FileNotFoundError(f"The installed {tool} could not be found on PATH")
    return [path]


def run_tool(
    tool: str,
    args: Sequence[str],
    root: Path,
    *,
    cwd: Path | None = None,
    offline: bool = False,
    stdout=None,
) -> subprocess.CompletedProcess:
    cache = cache_path(root, tool)
    if any(
        arg.partition("=")[0] in {"--cache", "--cache-dir", "--no-cache", "--no-cache-dir"}
        for arg in args
    ):
        raise ValueError("Choose a cache with the wrapper's --root option")
    env = cache_environment(tool, cache, os.environ, offline=offline)
    return subprocess.run(
        [*executable(tool), *args],
        cwd=cwd,
        env=env,
        stdout=stdout,
        stderr=subprocess.STDOUT if stdout is not None else None,
        check=False,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default_root())
    parser.add_argument("--cwd", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--show-cache", action="store_true", help="Print the selected path and exit.")
    parser.add_argument("tool", choices=TOOLS)
    parser.add_argument("tool_args", nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)
    if options.show_cache:
        if options.tool_args:
            parser.error("--show-cache does not run a child command")
        print(cache_path(options.root, options.tool))
        return 0
    args = options.tool_args
    if args and args[0] == "--":
        args = args[1:]
    if not args:
        parser.error("A tool command is required")
    try:
        return run_tool(
            options.tool, args, options.root, offline=options.offline, cwd=options.cwd
        ).returncode
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
