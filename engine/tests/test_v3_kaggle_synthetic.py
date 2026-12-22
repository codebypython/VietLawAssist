from pathlib import Path
import ast
import base64
import zlib
import json
import os
import pytest
from research.v3.unified import kaggle_synthetic as k

QUOTA = b"resource used remaining total refreshAt\nGPU 0.00h 30.00h 30.00h 2026-12-19T00:00:00\n"


def test_reserve_only_short_gpu_probe():
    r = k.reserve(QUOTA, 120, 2700, 60)
    assert (r["weekly_quota_seconds"], r["used_seconds"], r["preflight_seconds"]) == (108000, 18, 2700)
    assert r["other_reserved_seconds"] == 60 and r["arm_seconds"] == {"C3": 0, "C4": 0}
    assert r["bundle_sha256"] == k.FIXTURE and r["evidence_sha256"] == k.sha(QUOTA)
    assert r["launch_before"] - r["issued_at"] <= 1800
    assert k.reserve(QUOTA.replace(b"0.00h 30.00h ", b"0.02h 29.98h ", 1), 120, 1800, 0)["used_seconds"] >= 72


@pytest.mark.parametrize("data", [b"", QUOTA * 2, QUOTA.replace(b"GPU",b"TPU"),
        QUOTA.replace(b"0.00h 30.00h ", b"21.00h 9.00h ", 1),
        QUOTA.replace(b"0.00h 30.00h ", b"24.00h 6.00h ", 1),
        QUOTA.replace(b"30.00h", b"17.00h", 1)])
def test_bad_quota_is_rejected(data):
    with pytest.raises(ValueError):
        k.reserve(data, 120, 2700, 0)


def test_pinned_inputs_only(tmp_path):
    path = tmp_path / "different.gz"
    path.write_bytes(b"not the audited synthetic fixture")
    with pytest.raises(ValueError):
        k.fixture(path)
    with pytest.raises(ValueError):
        k.reserve(QUOTA, 120, 3601, 0)
    assert k.launch_metadata("owner", "vietlaw-v3-t4-20261214-001") == {
        "id":"owner/vietlaw-v3-t4-20261214-001", "title":"vietlaw-v3-t4-20261214-001",
        "kernel_type":"script", "language":"python", "code_file":"bootstrap.py",
        "is_private":True, "enable_gpu":True, "enable_tpu":False, "enable_internet":True,
        "dataset_sources":[], "competition_sources":[], "kernel_sources":[], "model_sources":[]}


def test_pinned_synthetic_cannot_start_a_real_arm(tmp_path):
    if not os.getenv("VLA_V3_DATA_HOME"):
        pytest.skip("local synthetic artifact")
    root = Path(os.environ["VLA_V3_DATA_HOME"]) / "unified/training-smoke"
    files = [p for p in root.glob("synthetic-*/test-bundle.json.gz") if k.sha(p.read_bytes()) == k.FIXTURE]
    if not files:
        pytest.skip("synthetic bundle unavailable")
    f = k.fixture(files[0])
    assert len(f.pairs.rows) == 192 and f.verification["spot_checked"] == 0
    r = k.reserve(QUOTA, 120, 2700, 0)
    k.validate(r, QUOTA, 124)
    with pytest.raises(ValueError):
        k.validate(r, QUOTA+b" ", 124)
    with pytest.raises(ValueError):
        k.validate(r, QUOTA, r["launch_before"])
    for change in ({"arm_seconds":{"C3":1,"C4":0}}, {"weekly_quota_seconds": 150000},
                   {"bundle_sha256":"a"*64}, {"launch_before":9999999}, {"preflight_seconds":9999}):
        with pytest.raises(ValueError):
            k.validate({**r,**change}, QUOTA, 124)


def test_only_fixed_files_can_reach_kaggle(tmp_path):
    if not os.getenv("VLA_V3_DATA_HOME"):
        pytest.skip("requires local hardware fixtures")
    root = Path(os.environ["VLA_V3_DATA_HOME"]) / "unified"
    files = [p for p in root.glob("training-smoke/synthetic-*/test-bundle.json.gz") if k.sha(p.read_bytes()) == k.FIXTURE]
    lock = root / "kaggle-006/cu124-lock.txt"
    if not files or not lock.exists():
        pytest.skip("requires the pinned test bundle and wheel lock")
    row = tmp_path / "gpu.txt"
    row.write_bytes(QUOTA.splitlines(keepends=True)[1])
    dest = tmp_path / "job"
    args = (dest, files[0], lock, row, "owner", "vietlaw-v3-t4-20261214-001", 2700, 0)
    result = k.pack(*args)
    source = (dest / "bootstrap.py").read_bytes()
    assert k.sha(source) == result["script"]
    assert json.loads((dest / "kernel-metadata.json").read_bytes())["is_private"] is True
    payload = ast.literal_eval(ast.parse(source).body[1].value)
    unpacked = {key:zlib.decompress(base64.b64decode(value)) for key,value in payload.items()}
    assert k.sha(unpacked["synthetic.gz"]) == k.FIXTURE
    assert k.sha(unpacked["quota.json"]) == result["quota_sha256"]
    assert set(p for p in unpacked if not p.endswith(".py")) == {
        "quota.txt", "quota.json", "source.txt", "lock.txt", "synthetic.gz"}
    assert not any("sealed" in p or "owner" in p for p in unpacked)
    with pytest.raises(FileExistsError):
        k.pack(*args)
    row.write_bytes(QUOTA+b"secret\\n")
    with pytest.raises(ValueError):
        k.pack(*args)


def test_evidence_requires_t4_resume_and_seven_positive_gradients():
    step = dict(group_norms={name: 0.01 for name in k.job.qlora.TARGETS},
                gradient_norm=.3, vram_peak_bytes=100, vram_reserved_bytes=120, mean_nll=1.0)
    r = dict(synthetic=True, gpu_probe=True, resume_verified=True, eligible_for_comparison=False,
             arm="C4", device="Tesla T4", visible_devices=1, bundle_sha256=k.FIXTURE,
             source_sha256=k.job.source_pin(), update=step, resumed_update=step, checkpoint_sha256="1"*64)
    k.verify(r)
    for change in ({"synthetic":False},{"eligible_for_comparison":True},{"resume_verified":False},
             {"device":"L4"},{"visible_devices":2},{"bundle_sha256":"a"*64},
             {"update":{**step,"gradient_norm":float("nan")}},
             {"resumed_update":{**step,"group_norms":{}}},{"update":{**step,"vram_peak_bytes":0}}):
        with pytest.raises(ValueError):
            k.verify({**r,**change})
