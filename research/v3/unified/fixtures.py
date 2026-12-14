"""Restore public-law QA fixtures by their foundation SHA-256 digests."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


PINNED_INPUTS = {
    "engine/app/data/law_corpus.db": "dafd0aef07cecd534eaf73fde9eb0ea4d42010d062269c0cb3eadbedd09709a9",
    "engine/data/db/law_corpus.db": "dafd0aef07cecd534eaf73fde9eb0ea4d42010d062269c0cb3eadbedd09709a9",
    "VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db": "e6287e6d7e30cbb568229c54ad2bdd9c6a5b710af8699b9f2d95b9b147eaad1e",
    "VietLawAssist_Cloud_V2/runtime_data/indices/dense_index_meta.json": "c93419780332a2d9587fa1ddb577cddb6e9f992925bb38da8cef2b2e72410227",
    "VietLawAssist_Cloud_V2/runtime_data/indices/embeddings_bge_m3.npy": "2428b1400cd20251ae7dc22e2d5dbf7a61d693cf4f5374bfe60d311adccf7400",
}


class FixtureError(ValueError):
    """A local fixture does not match its pin or destination policy."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def contained_file(root: Path, relative_path: str) -> Path:
    root = root.resolve(strict=True)
    path = root / relative_path
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise FixtureError(f"fixture path is outside its root: {relative_path}")
    if resolved != path:
        raise FixtureError(f"redirected fixture path: {relative_path}")
    return path


def assert_ignored(root: Path, relative_path: str) -> None:
    result = subprocess.run(
        ["git", "-C", str(root), "check-ignore", "-q", "--", relative_path],
        check=False,
    )
    if result.returncode != 0:
        raise FixtureError(f"destination is not ignored by Git: {relative_path}")


def _check_file(path: Path, digest: str, purpose: str, relative_path: str) -> None:
    if not path.is_file():
        raise FixtureError(f"missing or invalid {purpose} fixture: {relative_path}")
    if sha256_file(path) != digest:
        raise FixtureError(f"{purpose} SHA-256 mismatch: {relative_path}")


def _publish(source: Path, target: Path, digest: str, relative_path: str) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".fixture-copy-", dir=target.parent) as temp_dir:
        temporary_file = Path(temp_dir) / target.name
        shutil.copyfile(source, temporary_file)
        _check_file(temporary_file, digest, "copied", relative_path)
        try:
            # Publish a complete file with exclusive destination ownership.
            os.link(temporary_file, target)
        except FileExistsError:
            _check_file(target, digest, "existing", relative_path)
            return "present"
    return "copied"


def prepare(repo: Path, source_root: Path) -> dict[str, dict[str, str]]:
    """Validate the complete fixture set and populate missing ignored paths."""
    if repo.resolve(strict=True) == source_root.resolve(strict=True):
        raise FixtureError("the QA source and checkout must be distinct")
    verified: dict[str, tuple[Path, Path, str]] = {}
    for relative_path, digest in PINNED_INPUTS.items():
        source = contained_file(source_root, relative_path)
        target = contained_file(repo, relative_path)
        assert_ignored(repo, relative_path)
        _check_file(source, digest, "source", relative_path)
        if target.exists():
            _check_file(target, digest, "existing", relative_path)
        verified[relative_path] = (source, target, digest)

    result = {}
    for relative_path, (source, target, digest) in verified.items():
        if target.exists():
            _check_file(target, digest, "existing", relative_path)
            status = "present"
        else:
            status = _publish(source, target, digest, relative_path)
        result[relative_path] = {"sha256": digest, "status": status}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Foundation qa-frozen directory")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Destination Git worktree")
    args = parser.parse_args(argv)
    try:
        prepared = prepare(args.repo, args.source)
    except (FixtureError, OSError) as exc:
        parser.exit(1, f"QA fixtures: {exc}\n")
    print(json.dumps(prepared, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
