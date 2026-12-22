"""Package already graded D80 runs and validate them with the comparison contract."""

from __future__ import annotations

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from . import dev_matrix as matrix


def copy_evidence(source: Path, destination: Path, expected_pin: str | None = None) -> str:
    """Take an exact, bounded snapshot of an input file and return its hash."""
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"{source}: expected an evidence file")
    with source.open("rb") as stream:
        data = stream.read(matrix.MAX_BYTES + 1)
    if not data or len(data) > matrix.MAX_BYTES:
        raise ValueError(f"{source}: invalid evidence size")
    pin = matrix.digest(data)
    if expected_pin is not None and expected_pin != pin:
        raise ValueError(f"{source}: SHA-256 mismatch")
    with destination.open("xb") as stream:
        stream.write(data)
    return pin


def copy_stage(predictions: Path, grading: Path, destination: Path, stage: str) -> dict:
    return {
        "predictions": copy_evidence(predictions, destination / f"{stage}.predictions.jsonl"),
        "grades": copy_evidence(grading / "grades.jsonl", destination / f"{stage}.grades.jsonl"),
        "summary": copy_evidence(grading / "summary.json", destination / f"{stage}.summary.json"),
    }


def copy_p18(results: Path, grading: Path, destination: Path) -> dict:
    destination.mkdir()
    files = {
        member: copy_evidence(source, destination / source.name)
        for member, source in matrix.p18_artifacts(results).items()
    }
    files["final"] = copy_stage(results / "judge-predictions.jsonl", grading / "final", destination, "final")
    return files


def copy_variant(source: Path, grading: Path, destination: Path) -> dict:
    destination.mkdir()
    observed = destination / "observations.jsonl"
    files = {
        "runtime": copy_evidence(source / "runtime.json", destination / "runtime.json"),
        "observations": copy_evidence(source / "observations.jsonl", observed),
        "provenance": copy_evidence(source / "provenance.json", destination / "provenance.json"),
        **{key: copy_evidence(source / name, destination / name)
           for key, name in matrix.VARIANT_RECEIPTS.items()},
    }
    rows = matrix.table(observed.read_bytes(), context=f"{source.name} observations")
    for stage in matrix.STAGES:
        predictions = source / f"{stage}.predictions.jsonl"
        grade = grading / stage
        if stage == "final" or any(row.get(stage) is True for row in rows.values()):
            files[stage] = copy_stage(predictions, grade, destination, stage)
        else:
            if predictions.exists() or predictions.is_symlink() or grade.exists() or grade.is_symlink():
                raise ValueError(f"{source.name} {stage}: no emitted artifact")
            files[stage] = None
    return files


def _copy_colab(source: Path, plan: dict, pin: str, grades: Path, staging: Path) -> None:
    from . import dev_colab

    files = {"colab-plan.json": pin, "stage-manifest.json": plan["stage_manifest_sha256"],
             "stage-controls.json": plan["controls_sha256"], "judge-calibration.json": plan["judge_calibration_sha256"]}
    if dev_colab.uses_colab_direct(plan):
        files["direct-inputs.json"] = plan["direct_inputs_sha256"]
    for name, expected in files.items():
        copy_evidence(source / name, staging / name, expected)
    for label, pins in plan["runs"].items():
        target = staging / "colab" / label
        target.mkdir(parents=True)
        native_files = dict(dev_colab.NATIVE_FILES)
        if label in dev_colab.dev_colab_direct.ARMS:
            native_files.update(dev_colab.dev_colab_direct.PACKET_FILES)
        for name, key in native_files.items():
            copy_evidence(source / "colab" / label / name, target / name, pins[key])
        for stage in matrix.STAGES:
            stage_pins = plan["grading"][label].get(stage)
            source_grade = grades / label / stage
            if stage_pins is None:
                if source_grade.exists() or source_grade.is_symlink():
                    raise ValueError(f"{label}: grades for absent stage")
                continue
            stage_folder = target / stage
            stage_folder.mkdir()
            for kind, filename in (("grades", "grades.jsonl"), ("summary", "summary.json")):
                copy_evidence(source_grade / filename, stage_folder / filename, stage_pins[kind])


def package(
    *,
    dispatch: Path,
    dispatch_sha256: str,
    scoring: Path,
    scoring_sha256: str,
    p18_results: Path,
    variants: Path,
    grades: Path,
    seed: int,
    judge_model: str,
    observed_judge_model: str,
    corpus_sha256: list[str],
    output: Path,
    colab_evidence: Path | None = None,
    colab_plan_sha256: str | None = None,
) -> str:
    """Write a verified comparison in a new directory and return the matrix SHA-256."""
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Output already exists: {output}")
    if (any(not matrix.PIN.fullmatch(pin) for pin in (dispatch_sha256, scoring_sha256, *corpus_sha256))
            or not corpus_sha256 or type(seed) is not int or seed not in matrix.SEEDS):
        raise ValueError("Use the registered seed and SHA-256 pins")
    if (colab_evidence is None) != (colab_plan_sha256 is None):
        raise ValueError("Supply both Colab evidence and its plan SHA-256")
    plan = None
    if colab_evidence is not None:
        from . import dev_colab
        plan = dev_colab.load_plan(colab_evidence, colab_plan_sha256)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".dev-assemble-") as scratch:
        staging = Path(scratch) / "collection"
        staging.mkdir()
        copy_evidence(dispatch, staging / "d80.dispatch.jsonl", dispatch_sha256)
        copy_evidence(scoring, staging / "d80.scoring.jsonl", scoring_sha256)
        manifest = {
            "version": matrix.MATRIX_VERSION,
            "phase": "D80",
            "seed": seed,
            "dispatch_sha256": dispatch_sha256,
            "cohort_sha256": scoring_sha256,
            "judge": {
                "requested_model": judge_model, "observed_model": observed_judge_model,
                "corpus_sha256": corpus_sha256,
            },
            "arms": {"P18": copy_p18(p18_results, grades / "P18", staging / "P18")},
        }
        arms = matrix.ARMS[1:]
        if plan is not None:
            _copy_colab(colab_evidence, plan, colab_plan_sha256, grades, staging)
            manifest["version"] = dev_colab.VERSION
            manifest["colab_plan_sha256"] = colab_plan_sha256
            arms = () if dev_colab.uses_colab_direct(plan) else dev_colab.BASELINES[1:]
        for arm in arms:
            manifest["arms"][arm] = copy_variant(variants / arm, grades / arm, staging / arm)
        raw_manifest = matrix.json_bytes(manifest)
        pin = matrix.digest(raw_manifest)
        (staging / "matrix.json").write_bytes(raw_manifest)
        data, report = matrix.assemble(staging, pin, allow_colab_development=plan is not None)
        comparison = matrix.json_bytes(data)
        report["comparison_input_sha256"] = matrix.digest(comparison)
        (staging / "comparison-input.json").write_bytes(comparison)
        (staging / "report.json").write_bytes(matrix.json_bytes(report))
        if output.exists() or output.is_symlink():
            raise FileExistsError(f"Output already exists: {output}")
        staging.rename(output)
    return pin


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dispatch", type=Path, required=True, help="original D80 JSONL")
    parser.add_argument("--dispatch-sha256", required=True)
    parser.add_argument("--scoring", type=Path, required=True, help="corrected D80 scoring JSONL")
    parser.add_argument("--scoring-sha256", required=True)
    parser.add_argument("--p18-results", type=Path, required=True, help="live modal_p18 results directory")
    parser.add_argument("--variants", type=Path, required=True, help="parent of collected C0 to C4 directories")
    parser.add_argument("--grades", type=Path, required=True, help="parent of judge output directories ARM/STAGE")
    parser.add_argument("--seed", type=int, choices=sorted(matrix.SEEDS), required=True)
    parser.add_argument("--judge-model", required=True, help="requested independent model")
    parser.add_argument("--observed-judge-model", required=True, help="model identifier observed in grader receipts")
    parser.add_argument("--corpus-sha256", required=True, action="append", help="one per catalog, in judging order")
    parser.add_argument("--output", type=Path, required=True, help="new verified collection directory")
    parser.add_argument("--colab-evidence", type=Path, help="directory of verified Colab development evidence")
    parser.add_argument("--colab-plan-sha256", help="independently recorded SHA-256 of the Colab evidence plan")
    args = parser.parse_args(argv)
    try:
        pin = package(**vars(args))
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(pin)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
