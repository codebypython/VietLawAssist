"""Pin and exercise the Windows CPU-only data, scorer and tokenizer environments."""
from __future__ import annotations

import argparse
from datetime import date
from fractions import Fraction
import hashlib
import importlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import struct
import sys
import unicodedata
from urllib.parse import urlsplit

PYTHON = "3.11.9"
PROFILES = {
    "data": {"pip": "24.0", "pydantic": "2.10.4", "pytest": "8.3.4", "jsonschema": "4.23.0"},
    "scorer": {"pip": "24.0", "numpy": "2.1.3", "scipy": "1.14.1", "pytest": "8.3.4"},
    "tokenizer-cpu": {"pip": "24.0", "transformers": "4.51.3", "tokenizers": "0.21.1", "jinja2": "3.1.6", "pytest": "8.3.4"},
}


class ProbeError(ValueError):
    pass


def file_sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def requirements_from_report(report: dict) -> tuple[list[str], list[dict]]:
    """Convert a PyPI resolver report into a lock for the resolved host."""
    found: dict[str, dict] = {}
    for row in report["install"]:
        download = row["download_info"]
        url = urlsplit(download["url"])
        sha = download["archive_info"]["hashes"].get("sha256")
        filename = url.path.rsplit("/", 1)[-1]
        if (
            url.scheme != "https" or url.netloc != "files.pythonhosted.org"
            or url.query or url.fragment or not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl", filename)
            or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)
        ):
            raise ProbeError("PYPI_HASHED_WHEEL_REQUIRED")
        name = re.sub(r"[-_.]+", "-", row["metadata"]["name"]).lower()
        version = row["metadata"]["version"]
        if name in found or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
            raise ProbeError("PACKAGE_ID")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+!-]*", version):
            raise ProbeError("PACKAGE_VERSION")
        found[name] = {"name": name, "version": version, "filename": filename, "sha256": sha, "url": download["url"]}
    if not found:
        raise ProbeError("EMPTY_LOCK")
    records = [found[key] for key in sorted(found)]
    lines = [f"{row['name']}=={row['version']} --hash=sha256:{row['sha256']}" for row in records]
    return lines, records


def verify_lock_wheels(path: Path, wheels: list[dict]) -> None:
    by_name = {record["filename"]: record for record in wheels}
    if len(by_name) != len(wheels) or {p.name for p in path.iterdir()} != set(by_name):
        raise ProbeError("WHEEL_INVENTORY")
    for filename, record in by_name.items():
        wheel = path / filename
        stat = wheel.lstat()
        if (
            not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl", filename) or wheel.is_symlink()
            or getattr(stat, "st_file_attributes", 0) & 0x0400
            or not wheel.is_file() or stat.st_size != record["bytes"] or file_sha256(wheel) != record["sha256"]
        ):
            raise ProbeError(f"WHEEL_DIGEST {filename}")


def assert_pins(profile: str) -> dict[str, str]:
    if platform.python_version() != PYTHON or struct.calcsize("P") != 8 or sys.prefix == sys.base_prefix:
        raise ProbeError("ISOLATED_CPYTHON_64_REQUIRED")
    if os.getenv("CUDA_VISIBLE_DEVICES") != "-1" or os.getenv("VIETLAW_AUTO_SPAWN_DAEMON") != "0":
        raise ProbeError("CPU_ENV_REQUIRED")
    forbidden = ("torch", "torchaudio", "bitsandbytes", "peft", "tensorflow", "jax")
    for package in forbidden:
        try:
            metadata.version(package)
        except metadata.PackageNotFoundError:
            continue
        raise ProbeError(f"MODEL_FRAMEWORK_PRESENT {package}")
    versions = {name: metadata.version(name) for name in PROFILES[profile]}
    if versions != PROFILES[profile]:
        raise ProbeError(f"PROFILE_VERSION_MISMATCH {profile}")
    for package in versions.keys() - {"pip"}:
        importlib.import_module(package)
    return versions


def validity_contains(day: date, valid_from: date, valid_until_exclusive: date | None) -> bool:
    if valid_until_exclusive is not None and valid_until_exclusive <= valid_from:
        raise ProbeError("EMPTY_VALIDITY")
    return valid_from <= day and (valid_until_exclusive is None or day < valid_until_exclusive)


def require_distinct_split(rows: list[tuple[str, str]]) -> None:
    assigned: dict[str, str] = {}
    for family, split in rows:
        if assigned.setdefault(family, split) != split:
            raise ProbeError("CROSS_SPLIT")


def require_right(status: str) -> None:
    if status != "ALLOWED":
        raise ProbeError("SOURCE_RIGHT_REQUIRED")


def _rejected(operation, expected: type[Exception]) -> bool:
    try:
        operation()
    except expected:
        return True
    return False


def data_fixture_probe() -> dict:
    """Exercise build-level capabilities on generated inputs only."""
    accented = "Quyền thừa kế"
    nfc = unicodedata.normalize("NFC", unicodedata.normalize("NFD", accented))
    with sqlite3.connect(":memory:") as db:
        db.executescript(
            "PRAGMA foreign_keys=ON;"
            "CREATE TABLE article(id TEXT PRIMARY KEY NOT NULL);"
            "CREATE TABLE span(id TEXT PRIMARY KEY, article TEXT NOT NULL REFERENCES article(id));"
            "CREATE VIRTUAL TABLE passage USING fts5(text, tokenize='unicode61 remove_diacritics 2');"
            "INSERT INTO article VALUES('article.2');"
        )
        db.execute("INSERT INTO passage(text) VALUES (?)", (accented,))
        count = db.execute("SELECT count(*) FROM passage WHERE passage MATCH ?", ('"thừa kế"',)).fetchone()[0]
        unique = _rejected(lambda: db.execute("INSERT INTO article VALUES('article.2')"), sqlite3.IntegrityError)
        reference = _rejected(lambda: db.execute("INSERT INTO span VALUES('span.1','missing')"), sqlite3.IntegrityError)
        compile_options = sorted(row[0] for row in db.execute("PRAGMA compile_options"))
    start, end = date(2025, 1, 1), date(2025, 1, 3)
    checks = {
        "unicode_nfc": accented == nfc and unicodedata.is_normalized("NFC", accented),
        "fts5_vietnamese": count == 1,
        "unique_id": unique,
        "broken_reference_rejected": reference,
        "cross_split_rejected": _rejected(
            lambda: require_distinct_split([("f", "train"), ("f", "validation")]), ProbeError,
        ),
        "unknown_right_rejected": _rejected(lambda: require_right("UNKNOWN"), ProbeError),
        "validity_boundary": [
            validity_contains(day, start, end)
            for day in (date(2024, 12, 31), start, date(2025, 1, 2), end, date(2025, 1, 4))
        ] == [False, True, True, False, False],
        "fraction": Fraction(2, 3) * Fraction(15, 4) == Fraction(5, 2),
    }
    if not all(checks.values()):
        raise ProbeError("DATA_FIXTURE_FAILED")
    return {"checks": checks, "sqlite_version": sqlite3.sqlite_version, "sqlite_compile_options": compile_options}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, required=True)
    args = parser.parse_args()
    report = {"profile": args.profile, "python": platform.python_version(), "imports": assert_pins(args.profile)}
    if args.profile == "data":
        report.update(data_fixture_probe())
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
