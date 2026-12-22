"""Test the same transfer code that executes in the private Colab notebook."""
import hashlib
import json
from pathlib import Path
import subprocess
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from research.v3.unified import colab_transfer as transfer


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture()
def batch(tmp_path, monkeypatch):
    launcher = tmp_path / "vietlaw-v2-segment-launch.py"
    launcher.write_bytes(b"reviewed code")
    monkeypatch.setattr(transfer, "LAUNCHER_PIN", digest(launcher.read_bytes()))
    return tmp_path


def package(folder, *, start=0, resume=None, arm="C3", run="vla-test-pair"):
    prefix = f"{run}-{arm.lower()}-{start:03d}-{start+28:03d}"
    source = folder / "vla-test-private-input.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("job.json", json.dumps(dict(
            run_id=run, arm=arm, segment_start=start, segment_end=start+28, resume_zip_sha256=resume,
        )))
    return source, digest(source.read_bytes()), folder / (prefix+"-results.zip")


@pytest.mark.parametrize("arm", ["C3", "C4"])
def test_files_upload_launch_auto_download_and_retry_without_retraining(batch, monkeypatch, capsys, arm):
    source, pin, output = package(batch, arm=arm)
    events = []

    def start(args, *, check):
        assert check and args[1:3] == ["-I", "-B"]
        assert args[3:] == [str(batch / "vietlaw-v2-segment-launch.py"), str(source), pin]
        events.append("run")
        output.write_bytes(b"training-result")

    monkeypatch.setattr(subprocess, "run", start)
    transfer.run_segment(batch, pin.upper(), events.append)
    assert events == ["run", str(output)]
    assert digest(output.read_bytes()) in capsys.readouterr().out
    transfer.download_segment(batch, pin, events.append)
    assert events == ["run", str(output), str(output)]


@pytest.mark.parametrize("problem", ["wrong-pin", "bad-launcher", "missing-resume", "wrong-resume",
                                     "duplicate", "stale-output", "unsafe-name", "partial-upload"])
def test_input_errors_never_start_gpu_or_download(batch, monkeypatch, problem):
    resume = digest(b"resume") if "resume" in problem else None
    source, pin, output = package(batch, start=28 if resume else 0, resume=resume,
                                  run="../escape" if problem == "unsafe-name" else "vla-test-pair")
    if problem == "wrong-pin":
        pin = "a"*64
    if problem == "bad-launcher":
        (batch / "vietlaw-v2-segment-launch.py").write_bytes(b"changed")
    if problem == "wrong-resume":
        (batch / "capsule.zip").write_bytes(b"elsewhere")
    if problem == "duplicate":
        (batch / "vla-more-private-input.zip").write_bytes(source.read_bytes())
    if problem == "stale-output":
        output.write_bytes(b"prior")
    if problem == "partial-upload":
        source.write_bytes(b"")
    worker = Mock()
    download = Mock()
    monkeypatch.setattr(subprocess, "run", worker)
    with pytest.raises(ValueError):
        transfer.run_segment(batch, pin, download)
    worker.assert_not_called()
    download.assert_not_called()


def test_resumed_job_uses_only_matching_capsule_and_labels_diagnostics(batch, monkeypatch, capsys):
    source, pin, output = package(batch, start=28, resume=digest(b"resume"))
    capsule = batch / "vla-c3-028-resume.zip"
    capsule.write_bytes(b"resume")
    diagnostics = output.with_name(output.stem + "-diagnostics.zip")
    (batch / "vla-other-results.zip").write_bytes(b"other")

    def launch(args, *, check):
        assert args[-2:] == ["--resume", str(capsule)]
        diagnostics.write_bytes(b"diagnostics only")

    monkeypatch.setattr(subprocess, "run", launch)
    download = Mock()
    transfer.run_segment(batch, pin, download)
    download.assert_called_once_with(str(diagnostics))
    assert "chẩn đoán" in capsys.readouterr().out


def test_failed_download_preserves_hash_and_does_not_retry_training(batch, monkeypatch, capsys):
    _, pin, output = package(batch)
    worker = Mock(side_effect=lambda *args, **kwargs: output.write_bytes(b"archive"))
    monkeypatch.setattr(subprocess, "run", worker)
    with pytest.raises(OSError):
        transfer.run_segment(batch, pin, Mock(side_effect=OSError("connection lost")))
    assert digest(b"archive") in capsys.readouterr().out
    transfer.download_segment(batch, pin, Mock())
    worker.assert_called_once()


@pytest.mark.parametrize("which", ["absent", "ambiguous", "empty", "unrelated"])
def test_refuse_unknown_result(batch, which):
    _, pin, output = package(batch)
    if which == "ambiguous":
        output.write_bytes(b"result")
        output.with_name(output.stem + "-diagnostics.zip").write_bytes(b"diagnostics")
    if which == "empty":
        output.touch()
    if which == "unrelated":
        (batch / "vla-old-c3-000-028-results.zip").write_bytes(b"unrelated")
    with pytest.raises(ValueError):
        transfer.download_segment(batch, pin, Mock())


def test_build_private_notebook_keeps_sealed_cells_and_compiles(tmp_path, monkeypatch):
    cells = [dict(id=k, source=["pass\n"], metadata={"id": k}, cell_type="code",
                  outputs=[], execution_count=None) for k in ("instructions","session-pin","launcher","launch","download")]
    raw = json.dumps(dict(cells=cells, metadata={"accelerator":"GPU", "colab":{
        "private_outputs":True, "gpuType":"T4"}})).encode()
    monkeypatch.setattr(transfer, "TEMPLATE_PIN", digest(raw))
    with pytest.raises(ValueError):
        transfer.notebook(raw+b" ")
    result = json.loads(transfer.notebook(raw))
    assert result["cells"][1:3] == cells[1:3]
    assert result["metadata"]["colab"]["private_outputs"] is True
    run = "".join(result["cells"][3]["source"])
    repeat = "".join(result["cells"][4]["source"])
    for text in [run, repeat]:
        compile(text, "colab", "exec")
        assert "files.upload(" not in text and "drive.mount" not in text
    assert "files.download" in run and "files.download" in repeat
    assert "run_segment(" not in repeat
