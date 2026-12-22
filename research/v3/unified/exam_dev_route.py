"""Measure complex-exam routing without passing expected labels into the code under test."""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from . import exam_dev


def compare_routes(cases: Iterable[Mapping[str, Any]], observations: list[dict]) -> dict:
    """Report exact demand count, ordered modes and labels when present."""
    by_id = {row["id"]: row for row in observations}
    if len(by_id) != len(observations):
        raise ValueError("duplicate runtime observation")
    results = []
    for case in cases:
        row_id = case["id"]
        try:
            actual = by_id.pop(row_id)
        except KeyError as exc:
            raise ValueError(f"missing runtime observation for {row_id}") from exc
        wanted = case["demands"]
        item = {"id": row_id, "expected_demands": len(wanted), "returned_demands": len(actual["modes"]),
                "expected_modes": [part["mode"] for part in wanted], "returned_modes": actual["modes"],
                "expected_labels": [part["label"] for part in wanted], "returned_labels": actual.get("labels"),
                "primary_mode": actual.get("primary_mode")}
        results.append(item)
    if by_id:
        raise ValueError("unexpected runtime observations")
    return {
        "acceptance_evidence": False, "scope": "understanding_only", "case_count": len(results),
        "exact_counts": sum(row["expected_demands"] == row["returned_demands"] for row in results),
        "exact_modes": sum(row["expected_modes"] == row["returned_modes"] for row in results),
        "label_observation_count": sum(row["returned_labels"] is not None for row in results),
        "exact_labels": sum(row["expected_labels"] == row["returned_labels"] for row in results),
        "results": results,
    }


_DEFAULT_ENTRYPOINT = "VietLawAssist_Cloud_V2.backend.question_understanding:understand"
_DRIVER = """
import importlib
import json
import sys

module, name = sys.argv[1].split(":")
understand = getattr(importlib.import_module(module), name)
observations = []
for row in json.load(sys.stdin):
    value = understand(row["question"])
    if value is None:
        observations.append({"id": row["id"], "modes": [], "labels": []})
        continue
    result = value if isinstance(value, dict) else value.as_dict()
    demands = result["demands"]
    item = {"id": row["id"], "modes": [part["mode"] for part in demands], "primary_mode": result.get("mode")}
    if all("label" in part for part in demands):
        item["labels"] = [part["label"] for part in demands]
    observations.append(item)
sys.stdout.write(json.dumps(observations, ensure_ascii=False))
"""


def measure(runtime: Path, entrypoint: str, *, include_variants: bool = False) -> dict:
    runtime = runtime.resolve(strict=True)
    cases = exam_dev.read_jsonl(exam_dev.CASES)
    variants = exam_dev.read_jsonl(exam_dev.VARIANTS)
    rows = exam_dev.project(cases, variants, include_variants=include_variants)
    # Empty PYTHONPATH keeps the selected runtime checkout ahead of the analysis checkout.
    # Imports can still use the active interpreter's installed dependencies.
    env = {**os.environ, "PYTHONPATH": "", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
           "VIETLAW_AUTO_SPAWN_DAEMON": "0", "CUDA_VISIBLE_DEVICES": "-1"}
    git = ["git", "--no-optional-locks", "-C", str(runtime)]
    before = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dirty_before = subprocess.check_output([*git, "status", "--porcelain=v1"], text=True)
    process = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", _DRIVER, entrypoint],
                             cwd=runtime, env=env, input=json.dumps(rows, ensure_ascii=False),
                             encoding="utf-8", capture_output=True, check=True, timeout=60)
    after = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dirty_after = subprocess.check_output([*git, "status", "--porcelain=v1"], text=True)
    if before != after or dirty_before != dirty_after:
        raise RuntimeError("runtime checkout changed during measurement")
    report = compare_routes(cases + variants if include_variants else cases, json.loads(process.stdout))
    return {"source_git_revision": before, "working_tree_clean": not dirty_before, "entrypoint": entrypoint,
            "input_sha256": sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
            **report}


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--runtime-worktree", type=Path, required=True)
    cli.add_argument("--entrypoint", default=_DEFAULT_ENTRYPOINT,
                     help="import:callable accepting the question and returning demand modes and optional labels")
    cli.add_argument("--include-variants", action="store_true")
    cli.add_argument("--out", type=Path, required=True, help="new JSON record outside the worktree")
    args = cli.parse_args(argv)
    report = measure(args.runtime_worktree, args.entrypoint, include_variants=args.include_variants)
    exam_dev._write_new(args.out, [report])
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
