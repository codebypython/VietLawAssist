"""Run an existing pytest entry point with disposable, run-owned scratch."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


EVIDENCE_SUFFIXES = {".ckpt", ".gguf", ".pt", ".pth", ".safetensors", ".log", ".onnx"}
EVIDENCE_NAMES = {
    "adapter_config.json", "adapter_model.bin", "pytorch_model.bin", "checkpoint", "checkpoints", "metrics.json",
    "receipt.json", "training_args.bin", "trainer_state.json",
}
PYTEST_PATH_FLAGS = ("--basetemp", "--junitxml", "--junit-xml")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def ensure_plain(path):
    """Reject links and reparse points even if they lie above the requested path."""
    for component in (path, *path.parents):
        try:
            details = component.lstat()
        except FileNotFoundError:
            continue
        if is_link(details):
            raise ValueError(f"Path crosses a symbolic link or reparse point: {component}")


def is_link(details):
    return stat.S_ISLNK(details.st_mode) or bool(
        getattr(details, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def jot(path, data):
    with path.open("x", encoding="utf-8") as target:
        json.dump(data, target, ensure_ascii=False, indent=2)
        target.write("\n")
        target.flush()
        os.fsync(target.fileno())


def digest(path):
    with path.open("rb") as source:
        state = hashlib.sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            state.update(chunk)
        return state.hexdigest()


def has_junit_tests(report):
    ensure_plain(report)
    if not report.is_file():
        return False
    try:
        root = ET.parse(report).getroot()
        suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
        return root.tag in {"testsuite", "testsuites"} and any(
            int(item.get("tests", "0")) > 0 and item.find("testcase") is not None
            for item in suites
        )
    except (ET.ParseError, ValueError):
        return False


def inspect_scratch(path, expected):
    ensure_plain(path)
    if not os.path.samestat(path.stat(), expected):
        raise ValueError("Scratch folder identity changed")
    recovered = 0
    suspicious = set()
    pending = [path]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                details = entry.stat(follow_symlinks=False)
                if is_link(details):
                    raise ValueError(f"Scratch contains a symbolic link or reparse point: {entry.name}")
                name = entry.name.lower()
                if (name in EVIDENCE_NAMES or name.startswith("checkpoint-")
                        or Path(name).suffix in EVIDENCE_SUFFIXES):
                    suspicious.add(name)
                if stat.S_ISDIR(details.st_mode):
                    pending.append(Path(entry.path))
                elif stat.S_ISREG(details.st_mode):
                    recovered += details.st_size
                else:
                    raise ValueError(f"Unexpected file type in scratch: {entry.name}")
    return recovered, suspicious


def validate_arguments(command):
    if not command or "--" in command:
        raise ValueError("Pass a Python pytest entry point without any additional argument separator")
    inherited = os.environ.get("PYTEST_ADDOPTS", "")
    for flag in PYTEST_PATH_FLAGS:
        if (any(item == flag or item.startswith(flag + "=") for item in command)
                or re.search(r"\s" + re.escape(flag) + r"(?=[=\s])", " " + inherited + " ")):
            raise ValueError(f"Managed option already supplied: {flag}")


def manage(output, command):
    validate_arguments(command)
    output = Path(os.path.abspath(output))
    ensure_plain(output)
    output.mkdir(parents=True, exist_ok=True)
    ensure_plain(output)
    logfile = output / "pytest.log"
    junit = output / "junit.xml"
    receipt = output / "pytest-lifecycle.json"
    for path in (logfile, junit, receipt):
        ensure_plain(path)
        if path.exists():
            raise FileExistsError(f"Keep existing output: {path}")
    started = utc_now()
    child_exit = None
    issue = None
    # Exclusive creation stops two launches from sharing an output directory.
    with logfile.open("xb") as log:
        scratch = Path(tempfile.mkdtemp(prefix=".pytest-scratch-", dir=output))
        original = scratch.stat()
        proc_temp = scratch / "process"
        proc_temp.mkdir()
        environment = {
            **os.environ, "TEMP": str(proc_temp), "TMP": str(proc_temp), "TMPDIR": str(proc_temp),
            "VLA_QA_EVIDENCE_DIR": str(output), "PYTHONDONTWRITEBYTECODE": "1",
        }
        argv = [
            sys.executable, *command, "--basetemp", str(scratch / "fixtures"),
            "--junitxml", str(junit),
        ]
        try:
            child_exit = subprocess.run(argv, env=environment, stdout=log, stderr=subprocess.STDOUT).returncode
        except (OSError, KeyboardInterrupt) as exc:
            issue = type(exc).__name__
            log.write(f"\nRunner interrupted: {issue}\n".encode())
        finally:
            log.flush()
            os.fsync(log.fileno())
    outcome = "retained_incomplete"
    size_removed = 0
    protected = []
    junit_sha = None
    try:
        report_ready = has_junit_tests(junit)
        junit_sha = digest(junit) if report_ready else None
        if child_exit in (0, 1) and report_ready:
            total, potential = inspect_scratch(scratch, original)
            if potential:
                protected = sorted(potential)
                outcome = "retained_evidence"
            else:
                ensure_plain(scratch)
                if not os.path.samestat(scratch.stat(), original):
                    raise ValueError("Scratch folder changed before collection")
                try:
                    shutil.rmtree(scratch)
                    outcome = "removed"
                    size_removed = total
                except OSError as exc:
                    outcome = "cleanup_error"
                    issue = str(exc)
    except (OSError, ValueError) as exc:
        outcome = "retained_unsafe"
        issue = str(exc)

    ensure_plain(receipt)
    jot(receipt, {
        "schema": "vietlaw-pytest-lifecycle/1", "started_utc": started,
        "completed_utc": utc_now(), "test_exit_code": child_exit, "scratch": str(scratch),
        "scratch_cleanup": outcome, "logical_bytes_removed": size_removed,
        "protected_names": protected, "reason": issue,
        "log_sha256": digest(logfile), "junit_sha256": junit_sha,
    })
    if outcome != "removed":
        print(f"Scratch retained or cleanup incomplete: {scratch} ({outcome})", file=sys.stderr)
    if child_exit is None or (child_exit == 0 and outcome != "removed"):
        return 2
    return child_exit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="Directory for this run's evidence and its disposable scratch")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Existing Python pytest invocation after --")
    options = parser.parse_args()
    if not options.command or options.command.pop(0) != "--":
        parser.error("Expected -- followed by the existing Python pytest invocation")
    try:
        return manage(options.output, options.command)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Managed pytest: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
