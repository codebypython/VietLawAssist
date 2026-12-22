"""Validate Modal image evidence on small synthetic files."""
from hashlib import sha256
import json

import pytest

from research.v3.unified import awq_image as check


def fixture(root):
    pins = {}
    for name in check.FILES:
        blob = b"test " + name.encode()
        if name == "model.safetensors.index.json":
            blob = json.dumps({"weight_map": {"a": check.SHARDS[0], "b": check.SHARDS[1]}}).encode()
        (root / name).write_bytes(blob)
        pins[name] = {"size": len(blob), "sha256": sha256(blob).hexdigest()}
    return pins


def test_all_nine_image_files_are_measured(tmp_path):
    pins = fixture(tmp_path)
    image = check.measure(tmp_path)
    check.validate(image, pins)
    assert len(image) == 9
    for item in image.values():
        assert item.keys() == {"size", "sha256"}


@pytest.mark.parametrize("change", ["different", "missing", "extra", "index", "inventory"])
def test_mismatched_artifacts_fail(tmp_path, change):
    pins = fixture(tmp_path)
    part = tmp_path / check.SHARDS[1]
    if change == "different":
        part.write_bytes(b"X" * part.stat().st_size)
    elif change == "missing":
        part.unlink()
    elif change == "extra":
        (tmp_path / "adapter.safetensors").write_bytes(b"extra")
    elif change == "index":
        (tmp_path / "model.safetensors.index.json").write_bytes(b'{"weight_map":{}}')
    elif change == "inventory":
        del pins["tokenizer_config.json"]
    with pytest.raises(ValueError):
        check.validate(check.measure(tmp_path), pins)


def test_workspace_and_cap():
    check.allow("vietlawassist-research", "vla-v3-research", "0.001")
    for ws, env, used in [("kien1152005", "main", 0), ("vietlawassist-research", "main", 0),
                          ("vietlawassist-research", "vla-v3-research", "16.808"),
                          ("vietlawassist-research", "vla-v3-research", "NaN")]:
        with pytest.raises(ValueError):
            check.allow(ws, env, used)
