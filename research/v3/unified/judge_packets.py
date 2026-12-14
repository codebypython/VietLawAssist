"""Prepare and reconcile independent offline grading for D80, V1 and V2.

Use 'prepare' with the locked inputs, then assign each packet's role-labeled
messages to the designated independent model. Collect its JSON grade using
the response envelope described in manifest.json. Run 'collect' with the same
inputs and all existing response batches to produce a fresh report at any time.
Offline model identities are reported by the submitter and have no live-release
evidence status.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import judge, judge_checks, judge_remote, judge_schema, judge_sources
from .dev_release import json_bytes, jsonl_bytes
from .judge import _record, dataset_counts, spotcheck
from .judge_checks import deterministic_check
from .judge_remote import Rubric, _messages, ensure_independent, validate_grade
from .judge_schema import Case, MODES, Prediction, digest_file, read_rows, strict_json
from .judge_sources import SourceCatalog


VERSION = "offline-judge-packets/1"
SPLITS = {"D80": {"development": 10}, "V1": {"train": 20, "validation": 4},
          "V2": {"train": 56, "validation": 8}}
SHA_PATTERN = r"^[0-9a-f]{64}$"


def digest_json(value) -> str:
    return sha256(json_bytes(value)).hexdigest()


@dataclass(frozen=True)
class PacketInputs:
    dataset: str
    cases: Path
    corpora: tuple[Path, ...]
    predictions: Path | None
    as_of: date | None
    judge_model: str
    target_model: str


class Response(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    manifest_sha256: str = Field(pattern=SHA_PATTERN)
    packet_sha256: str = Field(pattern=SHA_PATTERN)
    kind: Literal["independent_agent", "fixture"]
    model: str = Field(min_length=1, max_length=200)
    invocation_id: str = Field(pattern=r"^[A-Za-z0-9_.:/-]{1,200}$")
    grade: dict


def _input_digests(spec: PacketInputs) -> dict:
    if not spec.corpora:
        raise ValueError("Supply the locked source catalog with --corpus.")
    for path in spec.corpora:
        if path.suffix.lower() in {".sqlite", ".sqlite3", ".db"}:
            if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
                raise ValueError("A source database has a journal or WAL sidecar.")
    return {
        "cases": digest_file(spec.cases),
        "predictions": digest_file(spec.predictions) if spec.predictions else None,
        "corpus": [digest_file(path) for path in spec.corpora],
    }


def _case_rows(spec: PacketInputs) -> tuple[dict[str, Case], dict[str, str]]:
    if spec.dataset not in SPLITS:
        raise ValueError("Unsupported dataset for offline packets.")
    expected = SPLITS[spec.dataset]
    cases, hashes = {}, {}
    actual = Counter()
    with spec.cases.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, start=1):
            if len(line) > 200_000:
                raise ValueError(f"Invalid case on line {number}.")
            raw = strict_json(line)
            if not isinstance(raw, dict) or raw.get("split") not in expected:
                raise ValueError(f"Case on line {number} falls outside the permitted split.")
            if raw.get("synthetic") is not True:
                raise ValueError(f"Case on line {number} lacks a synthetic-data marker.")
            row = Case.model_validate(raw)
            if row.id in cases:
                raise ValueError(f"Duplicate case ID on line {number}.")
            cases[row.id] = row
            hashes[row.id] = digest_json(raw)
            actual[row.mode, raw["split"]] += 1
    dataset_counts(cases, spec.dataset)
    if actual != {(mode, split): count for mode in MODES for split, count in expected.items()}:
        raise ValueError("Case counts by mode and split do not match the dataset.")
    if len({case.family_id for case in cases.values()}) != len(cases):
        raise ValueError("Case families must be unique within the packet run.")
    return cases, hashes


def _build(spec: PacketInputs):
    ensure_independent(spec.judge_model, spec.target_model, None)
    input_hashes = _input_digests(spec)
    cases, row_hashes = _case_rows(spec)
    authored = spec.predictions is None
    predictions = (
        {row.id: Prediction(id=row.id, answer=row.gold, citations=row.required_sources, as_of=row.as_of)
         for row in cases.values()}
        if authored else read_rows(spec.predictions, Prediction)
    )
    if cases.keys() != predictions.keys():
        raise ValueError("Predictions must cover exactly the case IDs.")
    rubric = Rubric.load()
    catalog = SourceCatalog.load(list(spec.corpora))
    config = {
        "dataset": spec.dataset,
        "graded_target": "authored_reference" if authored else "candidate_predictions",
        "as_of": spec.as_of.isoformat() if spec.as_of is not None else None,
        "judge_model_requested": spec.judge_model,
        "target_model": spec.target_model,
        "rubric_sha256": digest_file(judge_remote._CONTRACT),
        "packet_code_sha256": digest_file(Path(__file__)),
        "grading_code_sha256": {
            Path(module.__file__).name: digest_file(Path(module.__file__))
            for module in (judge, judge_checks, judge_remote, judge_schema, judge_sources)
        },
    }
    run_hash = digest_json({
        "version": VERSION, "config": config, "input_sha256": input_hashes,
    })
    files, entries = {}, []
    for ordinal, case in enumerate(cases.values(), start=1):
        prediction = predictions[case.id]
        ensure_independent(spec.judge_model, spec.target_model, prediction.model_revision)
        checks = deterministic_check(case, prediction, catalog, spec.as_of, authored=authored)
        messages = _messages(case, prediction, rubric, checks, catalog, spec.as_of, authored=authored)
        prompt = json.loads(messages[1]["content"])
        packet = {
            "id": case.id,
            "run_sha256": run_hash,
            "row_sha256": row_hashes[case.id],
            "prediction_sha256": digest_json(prediction.model_dump(mode="json")),
            "evidence_sha256": digest_json(prompt["sources"]),
            "messages": messages,
        }
        filename = f"packets/{ordinal:04d}.json"
        content = json_bytes(packet)
        files[filename] = content
        entries.append({"id": case.id, "mode": case.mode, "file": filename,
                        "sha256": sha256(content).hexdigest()})
    if _input_digests(spec) != input_hashes:
        raise ValueError("Input files changed while building packets.")
    manifest = {
        "version": VERSION,
        "config_sha256": digest_json(config),
        "config": config,
        "input_sha256": input_hashes,
        "run_sha256": run_hash,
        "cases": len(cases),
        "packets": entries,
        "response_envelope": {
            "manifest_sha256": "SHA-256 of exact manifest.json bytes",
            "packet_sha256": "sha256 from the manifest entry for this case",
            "kind": "independent_agent or fixture",
            "model": "designated independent model identifier, as reported by the submitter",
            "invocation_id": "opaque run or agent task reference, without credentials",
            "grade": "the model's JSON response object, without editing",
        },
    }
    files["manifest.json"] = json_bytes(manifest)
    return manifest, files, cases, predictions, rubric, catalog


def _verify_outbox(outbox: Path, files: dict[str, bytes]) -> None:
    names = ("manifest.json", *(name for name in files if name != "manifest.json"))
    for name in names:
        content = files[name]
        path = outbox / name
        if not path.is_file() or path.read_bytes() != content:
            label = "Manifest" if name == "manifest.json" else "Packet"
            raise ValueError(f"{label} does not match locked inputs: {name}")


def _publish(files: dict[str, bytes], output: Path) -> None:
    if output.exists():
        raise ValueError("Output already exists.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".judge-packets-", dir=output.parent) as tmp:
        staging = Path(tmp) / "complete"
        for name, content in files.items():
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        if output.exists():
            raise ValueError("Output already exists.")
        staging.rename(output)


def prepare(spec: PacketInputs, outbox: Path) -> dict:
    manifest, files, *_ = _build(spec)
    if outbox.exists():
        _verify_outbox(outbox, files)
    else:
        _publish(files, outbox)
    return manifest


def _load_responses(batches, entries, manifest_hash):
    responses, batch_hashes = {}, []
    for path in batches:
        content = path.read_bytes()
        batch_hashes.append(sha256(content).hexdigest())
        for number, line in enumerate(content.decode("utf-8").split("\n"), start=1):
            if not line.strip():
                continue
            if len(line) > 100_000:
                raise ValueError(f"Offline response is too long on line {number}.")
            response = Response.model_validate(strict_json(line))
            if response.manifest_sha256 != manifest_hash:
                raise ValueError(f"Offline response manifest mismatch on line {number}.")
            row_id = response.grade.get("id")
            if not isinstance(row_id, str) or row_id not in entries:
                raise ValueError(f"Unknown offline response ID on line {number}.")
            if entries[row_id]["sha256"] != response.packet_sha256:
                raise ValueError(f"Offline response packet mismatch on line {number}.")
            if row_id in responses:
                raise ValueError(f"Duplicate offline response for {row_id}.")
            responses[row_id] = response
    return responses, sorted(batch_hashes)


class _ImportedGrade:
    def __init__(self, response: Response):
        self.response = response
        self.fixture = response.kind == "fixture"

    def grade(self, case, prediction, rubric, checks, catalog, as_of, *, authored=False):
        return validate_grade(json_bytes(self.response.grade).decode("utf-8"), case, rubric, checks)


def collect(spec: PacketInputs, outbox: Path, batches: list[Path], output: Path) -> dict:
    manifest, files, cases, predictions, rubric, catalog = _build(spec)
    _verify_outbox(outbox, files)
    manifest_hash = sha256(files["manifest.json"]).hexdigest()
    entries = {entry["id"]: entry for entry in manifest["packets"]}
    responses, batch_hashes = _load_responses(batches, entries, manifest_hash)
    scores = []
    for case in cases.values():
        response = responses.get(case.id)
        prediction = predictions[case.id]
        if response is not None:
            if response.model != spec.judge_model and not response.model.startswith(spec.judge_model + "-"):
                raise ValueError(f"Offline response judge model differs from the designated model for {case.id}.")
            ensure_independent(response.model, spec.target_model, prediction.model_revision)
        record = _record(
            case, prediction, _ImportedGrade(response) if response is not None else None,
            rubric, catalog, spec.as_of, authored=spec.predictions is None,
        )
        if response is not None and record["judge_error"]:
            raise ValueError(f"Invalid offline grade for {case.id}: {record['judge_error']}")
        if record["verification_status"] == "auto_verified":
            record["verification_status"] = "offline_verified"
        elif record["verification_status"] == "auto_reviewed_failed":
            record["verification_status"] = "offline_reviewed_failed"
        record.update({
            "packet_sha256": entries[case.id]["sha256"],
            "judge_model_reported": response.model if response is not None else None,
            "invocation_id_reported": response.invocation_id if response is not None else None,
            "response_kind": response.kind if response is not None else None,
            "response_sha256": digest_json(response.model_dump(mode="json")) if response is not None else None,
        })
        scores.append(record)
    report_files = {
        "responses.jsonl": jsonl_bytes(responses[row_id].model_dump(mode="json")
                                      for row_id in cases if row_id in responses),
        "grades.jsonl": jsonl_bytes(scores),
        "spotcheck.json": json_bytes(spotcheck(scores)),
    }
    inputs = manifest["input_sha256"]
    summary = {
        "dataset": spec.dataset,
        "live": False,
        "smoke": any(response.kind == "fixture" for response in responses.values()),
        "acceptance_evidence": False,
        "graded_target": manifest["config"]["graded_target"],
        "judge_model_requested": spec.judge_model,
        "manifest_sha256": manifest_hash,
        "case_sha256": inputs["cases"],
        "predictions_sha256": inputs["predictions"],
        "corpus_sha256": inputs["corpus"],
        "cases": len(cases),
        "received": len(responses),
        "pending": len(cases) - len(responses),
        "pending_ids": [row_id for row_id in cases if row_id not in responses],
        "response_kinds": dict(Counter(response.kind for response in responses.values())),
        "per_mode": dict(Counter(record["mode"] for record in scores)),
        "statuses": dict(Counter(record["verification_status"] for record in scores)),
        "critical": sum(row["critical"] for row in scores),
        "disagreements": sum(row["disagreement"] for row in scores),
        "response_batch_sha256": batch_hashes,
        "report_sha256": {name: sha256(content).hexdigest() for name, content in report_files.items()},
    }
    report_files["summary.json"] = json_bytes(summary)
    _publish(report_files, output)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "collect"):
        command = subcommands.add_parser(name)
        command.add_argument("--dataset", choices=tuple(SPLITS), required=True)
        command.add_argument("--cases", type=Path, required=True)
        command.add_argument("--corpus", type=Path, action="append", required=True)
        command.add_argument("--as-of", type=date.fromisoformat)
        command.add_argument("--judge-model", required=True)
        command.add_argument("--target-model", default="Qwen/Qwen2.5-7B-Instruct")
        command.add_argument("--outbox", type=Path, required=True)
        target = command.add_mutually_exclusive_group(required=True)
        target.add_argument("--authored", action="store_true")
        target.add_argument("--predictions", type=Path)
        if name == "collect":
            command.add_argument("--responses", action="append", type=Path, default=[])
            command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    spec = PacketInputs(args.dataset, args.cases, tuple(args.corpus), args.predictions, args.as_of,
                        args.judge_model, args.target_model)
    try:
        if args.command == "prepare":
            result = prepare(spec, args.outbox)
            result = {"cases": result["cases"], "manifest_sha256": digest_file(args.outbox / "manifest.json")}
        else:
            result = collect(spec, args.outbox, args.responses, args.output)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
