import hashlib
from zipfile import ZipFile

import pytest

from research.v3.execution.environment_lock import (
    EnvironmentLockError,
    assert_exact_distributions,
    cpu_only,
    lock_wheelhouse,
)


def make_wheel(directory, name="example", version="1.2.3"):
    directory.mkdir(exist_ok=True)
    path = directory / f"{name}-{version}-py3-none-any.whl"
    with ZipFile(path, "w") as wheel:
        wheel.writestr(
            f"{name}-{version}.dist-info/METADATA",
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
        )
    return path


def test_lock_uses_real_sha_and_canonicalizes(tmp_path):
    wheel = make_wheel(tmp_path, name="example_pkg")
    items = lock_wheelhouse(tmp_path, ["Example-Pkg==1.2.3"])
    assert [item.requirement for item in items] == [
        "example-pkg==1.2.3 --hash=sha256:"
        + hashlib.sha256(wheel.read_bytes()).hexdigest()
    ]
    assert items[0].bytes == wheel.stat().st_size
    assert items[0].filename == wheel.name


@pytest.mark.parametrize(
    "specs",
    [
        ["example==1.2.2"],
        ["example>=1.2.3"],
        ["example==1.2.3", "Example==1.2.3"],
        ["example==1.2.3", "missing==1.0"],
        [],
    ],
)
def test_missing_extra_unpinned_or_duplicate_failed(tmp_path, specs):
    make_wheel(tmp_path)
    with pytest.raises(EnvironmentLockError):
        lock_wheelhouse(tmp_path, specs)


def test_ambiguous_wheels_failed(tmp_path):
    wheel = make_wheel(tmp_path)
    alt = tmp_path / wheel.name.replace("-any", "-win_amd64")
    alt.write_bytes(wheel.read_bytes())
    with pytest.raises(EnvironmentLockError):
        lock_wheelhouse(tmp_path, ["example==1.2.3"])


def test_inconsistent_filename_and_wheel_metadata_fails(tmp_path):
    wheel = make_wheel(tmp_path)
    wheel.rename(tmp_path / wheel.name.replace("1.2.3", "1.2.4"))
    with pytest.raises(EnvironmentLockError):
        lock_wheelhouse(tmp_path, ["example==1.2.3"])


def test_distribution_verification_allows_named_bootstrap_only():
    installed = {"test_rig": "2.1", "pip": "24.0"}
    assert_exact_distributions(installed, {"Test-Rig": "2.1"}, {"pip"})
    with pytest.raises(EnvironmentLockError):
        assert_exact_distributions({**installed, "torch": "2.5.1"}, {"test-rig": "2.1"}, {"pip"})
    with pytest.raises(EnvironmentLockError):
        assert_exact_distributions({"test-rig": "2.2"}, {"test-rig": "2.1"}, {"pip"})


def test_cpu_guard_rejects_inherited_gpu_or_network_flags():
    env = {"CUDA_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1", "VIETLAW_AUTO_SPAWN_DAEMON": "0"}
    cpu_only(env)
    for key in env:
        with pytest.raises(EnvironmentLockError):
            cpu_only({**env, key: "unexpected"})
