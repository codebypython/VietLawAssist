"""Copy immutable checkpoints from the training scratch directory to a Modal Volume."""
from __future__ import annotations

import hashlib
import re
import shutil


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{group}{number}" for group in ("COM", "LPT") for number in range(1, 10)
}


def valid_file(name):
    return (isinstance(name, str)
            and re.fullmatch(r"(?:step-[0-9]{6}/)?[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,127}", name)
            and not name.endswith(".")
            and name.rsplit("/", 1)[-1].split(".", 1)[0].upper() not in WINDOWS_DEVICES)


def publish(source, target, seen=None, final=True):
    """Skip hidden temporary files and copy each registered checkpoint member once."""
    seen = {} if seen is None else seen
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if any(part.startswith(".") for part in relative.parts):
            continue
        if path.is_symlink():
            raise ValueError("Link in checkpoint")
        if not path.is_file():
            continue
        name = relative.as_posix()
        if not valid_file(name):
            raise ValueError("Unrecognized exported file")
        if not final and (len(relative.parts) != 2 or name in seen):
            continue
        remote = target / relative
        remote.parent.mkdir(parents=True, exist_ok=True)
        fingerprint = file_sha(path)
        if not remote.exists():
            with path.open("rb") as stream, remote.open("xb") as output:
                shutil.copyfileobj(stream, output, 4 * 1024 * 1024)
        if file_sha(remote) != fingerprint:
            raise ValueError("Checkpoint copy differs")
        seen[name] = fingerprint
    return seen
