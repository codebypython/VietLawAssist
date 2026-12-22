"""Integration tests for assembling collected D80 research runs."""
from pathlib import Path
import shutil

import pytest

from research.v3.unified import dev_assemble, dev_collect, dev_matrix
from engine.tests.test_v3_dev_matrix import collection, edit


@pytest.fixture
def inputs(collection):
    source, manifest = collection
    results = source / "p18-run/results"
    results.mkdir(parents=True)
    grades = source / "judge"
    variants = source / "collected"
    for arm, files in manifest["arms"].items():
        root = source / arm
        if arm == "P18":
            for filename in ("manifest.json", "report.json", "observations.jsonl"):
                shutil.copyfile(root / filename, results / filename)
            for filename in ("binding.json", "reservation.json", "close.json"):
                shutil.copyfile(root / filename, results.parent / filename)
            shutil.copyfile(root / "final.predictions.jsonl", results / "judge-predictions.jsonl")
        else:
            output = variants / arm
            output.mkdir(parents=True)
            for filename in ("runtime.json", "observations.jsonl", "provenance.json",
                             "reservation.json", "identity.json", "close.json", "collection.json"):
                shutil.copyfile(root / filename, output / filename)
        for stage in dev_matrix.STAGES:
            if files.get(stage) is None:
                continue
            grade = grades / arm / stage
            grade.mkdir(parents=True)
            for filename in ("summary.json", "grades.jsonl"):
                shutil.copyfile(root / f"{stage}.{filename}", grade / filename)
            if arm != "P18":
                shutil.copyfile(root / f"{stage}.predictions.jsonl", output / f"{stage}.predictions.jsonl")
    argv = [
        "--dispatch", str(source / "d80.dispatch.jsonl"), "--dispatch-sha256", manifest["dispatch_sha256"],
        "--scoring", str(source / "d80.scoring.jsonl"), "--scoring-sha256", manifest["cohort_sha256"],
        "--p18-results", str(results), "--variants", str(variants), "--grades", str(grades),
        "--seed", str(manifest["seed"]), "--judge-model", manifest["judge"]["requested_model"],
        "--observed-judge-model", manifest["judge"]["observed_model"],
        "--corpus-sha256", manifest["judge"]["corpus_sha256"][0], "--output", str(source / "output"),
    ]
    return source, manifest, argv


def test_packages_byte_identical_evidence_and_comparison(inputs, capsys):
    source, manifest, argv = inputs
    output = source / "output"
    assert dev_assemble.main(argv) == 0
    pin = dev_matrix.digest((output / "matrix.json").read_bytes())
    assert capsys.readouterr().out.strip() == pin
    assert (output / "matrix.json").read_bytes() == dev_matrix.json_bytes(manifest)
    assert (output / "P18/final.predictions.jsonl").read_bytes() == (
        source / "p18-run/results/judge-predictions.jsonl"
    ).read_bytes()
    assert (output / "C0/draft.grades.jsonl").read_bytes() == (
        source / "judge/C0/draft/grades.jsonl"
    ).read_bytes()
    assert not (output / "C0/repair.predictions.jsonl").exists()
    for receipt in ("reservation.json", "identity.json", "close.json", "collection.json"):
        assert (output / "C0" / receipt).read_bytes() == (source / "collected/C0" / receipt).read_bytes()
    data, report = dev_matrix.assemble(output, pin)
    assert (output / "comparison-input.json").read_bytes() == dev_matrix.json_bytes(data)
    report["comparison_input_sha256"] = dev_matrix.digest(dev_matrix.json_bytes(data))
    assert (output / "report.json").read_bytes() == dev_matrix.json_bytes(report)


@pytest.mark.parametrize(("relative", "updates", "lines", "message"), [
    ("p18-run/results/report.json", {"fixture": True}, False, "P18 is simulated"),
    ("p18-run/close.json", {"stop_confirmed": False}, False, "P18 teardown"),
    ("collected/C2/observations.jsonl", {"simulation": True}, True, "collection does not bind"),
    ("judge/C1/final/summary.json", {"smoke": True}, False, "grade summary or coverage"),
    ("judge/C3/draft/grades.jsonl", {"judge_model_observed": "another-model"}, True, "mismatched grade"),
    ("d80.scoring.jsonl", {"gold": "changed"}, True, "SHA-256 mismatch"),
])
def test_rejects_incomplete_or_simulated_evidence_atomically(inputs, capsys, relative, updates, lines, message):
    source, _, argv = inputs
    target = Path(relative)
    target_parent = source / target.parent
    edit(target_parent, target.name, updates, lines=lines)
    with pytest.raises(SystemExit) as error:
        dev_assemble.main(argv)
    assert error.value.code == 2
    assert message in capsys.readouterr().err
    assert not (source / "output").exists()


def test_rejects_missing_grade_even_if_predictions_exist(inputs, capsys):
    source, _, argv = inputs
    (source / "judge/C2/draft/grades.jsonl").unlink()
    with pytest.raises(SystemExit) as error:
        dev_assemble.main(argv)
    assert error.value.code == 2
    assert "grades.jsonl" in capsys.readouterr().err
    assert not (source / "output").exists()


@pytest.mark.parametrize("relative", ["p18-run/close.json", "collected/C4/close.json",
                                    "collected/C3/identity.json", "collected/C2/reservation.json",
                                    "collected/C1/collection.json"])
def test_rejects_missing_receipt_even_if_all_grades_exist(inputs, capsys, relative):
    source, _, argv = inputs
    (source / relative).unlink()
    with pytest.raises(SystemExit) as error:
        dev_assemble.main(argv)
    assert error.value.code == 2
    assert Path(relative).name in capsys.readouterr().err
    assert not (source / "output").exists()


def test_collect_checks_the_same_p18_receipts_before_gpu_use(inputs, monkeypatch):
    source, manifest, _ = inputs
    results = source / "p18-run/results"
    cases = dev_matrix.roster((source / "d80.dispatch.jsonl").read_bytes(), (source / "d80.scoring.jsonl").read_bytes())
    monkeypatch.setattr(dev_collect, "DISPATCH", manifest["dispatch_sha256"])
    expected = {k: pin for k, pin in manifest["arms"]["P18"].items() if k != "final"}
    assert dev_collect.check_baseline(results, cases) == expected
    edit(results.parent, "close.json", {"failure": "measurement_failed"}, lines=False)
    with pytest.raises(ValueError, match="P18 teardown"):
        dev_collect.check_baseline(results, cases)
    (results.parent / "close.json").unlink()
    with pytest.raises(OSError, match="close.json"):
        dev_collect.check_baseline(results, cases)


def test_rejects_stage_file_if_no_inference_emitted_that_stage(inputs, capsys):
    source, _, argv = inputs
    (source / "collected/C1/repair.predictions.jsonl").write_bytes(b"")
    with pytest.raises(SystemExit) as error:
        dev_assemble.main(argv)
    assert error.value.code == 2
    assert "no emitted artifact" in capsys.readouterr().err
    assert not (source / "output").exists()


def test_refuses_to_write_into_existing_destination(inputs, capsys):
    source, _, argv = inputs
    output = source / "output"
    output.mkdir()
    prior = output / "prior.txt"
    prior.write_bytes(b"preserve")
    with pytest.raises(SystemExit) as error:
        dev_assemble.main(argv)
    assert error.value.code == 2
    assert "already exists" in capsys.readouterr().err
    assert list(output.iterdir()) == [prior] and prior.read_bytes() == b"preserve"
