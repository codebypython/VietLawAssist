"""CPU-only private staging rehearsal with new, single-use mounts."""
import asyncio
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from research.v3.unified import stage_volume as sv
from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots


@pytest.mark.parametrize("cost", ["NaN", "-1", "16.808", "21", "Infinity"])
def test_profile_and_spending(cost):
    with pytest.raises(ValueError):
        sv.check_scope(sv.WS, sv.ENV, cost)
    with pytest.raises(ValueError):
        sv.check_scope(sv.WS, "main", "0")
    with pytest.raises(ValueError):
        sv.check_scope("other", sv.ENV, "0")
    sv.check_scope(sv.WS, sv.ENV, "0.02")


def test_no_overwriting_mount_or_accepting_other_input(tmp_path):
    (tmp_path / "archive").write_bytes(b"not the synthetic snapshot")
    with pytest.raises(ValueError):
        asyncio.run(sv.cycle(tmp_path, None, "writer", tmp_path / "archive", VolumeSnapshots))
    assert not (tmp_path / "snapshots.zip").exists()


def test_independent_mount_readback(tmp_path):
    if not os.getenv("VLA_V3_DATA_HOME"):
        pytest.skip("requires private synthetic backup")
    path = Path(os.environ["VLA_V3_DATA_HOME"]) / "unified/restore-final-005/latest-synthetic-snapshots.zip"
    if not path.is_file():
        pytest.skip("synthetic backup unavailable")
    published = []

    async def commit():
        published.append((tmp_path/"snapshots.zip").read_bytes())

    fake = SimpleNamespace(commit=SimpleNamespace(aio=commit))
    run = lambda mode: asyncio.run(sv.cycle(tmp_path, fake, mode, path, VolumeSnapshots))
    import sys
    if sys.platform == "linux":
        path = sv.linux_archive(path, tmp_path / "unix.zip")
    expected = sv.checksum(path)
    with pytest.raises(ValueError):
        run("reader")
    assert run("writer") == expected
    with pytest.raises(ValueError):
        run("writer")
    assert run("reader") == expected
    assert published == [path.read_bytes()]
    (tmp_path/"snapshots.zip").write_bytes(b"damaged")
    with pytest.raises(ValueError):
        run("reader")
    with pytest.raises(ValueError):
        run("erase")


def test_same_container_does_not_count_as_an_independent_check():
    old = dict(task="ta-abc", sha256=sv.LINUX, role="writer")
    new = dict(task="ta-def", sha256=sv.LINUX, role="reader")
    sv.crosscheck(old, new)
    for stale in (old, {**new, "task":old["task"]}, {**new,"sha256":"a"*64}, {**new,"task":""}):
        with pytest.raises(ValueError):
            sv.crosscheck(old,stale)


def test_linux_preparation_rechecks_raw_and_canonical_bytes(tmp_path):
    from zipfile import ZipFile
    if not os.getenv("VLA_V3_DATA_HOME"):
        pytest.skip("requires private synthetic archive")
    path = Path(os.environ["VLA_V3_DATA_HOME"]) / "unified/restore-final-005/latest-synthetic-snapshots.zip"
    if not path.is_file():
        pytest.skip("needs synthetic snapshot")
    output = tmp_path / "unix.zip"
    assert sv.linux_archive(path, output) == output
    assert sv.checksum(output) == sv.LINUX and sv.checksum(path) == sv.SYNTHETIC
    with ZipFile(path) as before, ZipFile(output) as after:
        assert before.namelist() == after.namelist()
        for name in before.namelist():
            assert after.getinfo(name).create_system == 3 and before.read(name) == after.read(name)
    with pytest.raises(FileExistsError):
        sv.linux_archive(path, output)
    bad = tmp_path / "bad.zip"
    bad.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError):
        sv.linux_archive(bad, tmp_path / "unsafe.zip")
