import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from research.v3.unified import serve_inventory as inv


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, data):
    path.write_bytes(encoded(data))


def config(fmt, *, width=128, layers=1, dtype="bfloat16"):
    result = dict(inv._CONFIG, hidden_size=width, intermediate_size=width * 2, num_hidden_layers=layers,
                  max_window_layers=layers, vocab_size=64, num_attention_heads=1, num_key_value_heads=1,
                  bos_token_id=62, eos_token_id=63, torch_dtype=dtype)
    if fmt == "awq":
        result["quantization_config"] = dict(bits=4, group_size=128, version="gemm", zero_point=True,
                                             quant_method="awq", modules_to_not_convert=["lm_head"])
    return result


def tensors(path, specification, *, dtype_replace=None, mutate=None):
    specs = {"__metadata__": {"format": "pt"}}
    cursor = 0
    for name, (dtype, shape) in specification.items():
        if dtype_replace:
            dtype = dtype_replace
        length = (2 if dtype != "I32" else 4)
        for axis in shape:
            length *= axis
        specs[name] = {"dtype": dtype, "shape": shape, "data_offsets": [cursor, cursor + length]}
        cursor += length
    if mutate:
        mutate(specs)
    raw = encoded(specs)
    # Safetensors writers pad the JSON header to an 8 byte boundary.
    raw += b" " * (-len(raw) % 8)
    path.write_bytes(len(raw).to_bytes(8, "little") + raw + bytes(cursor))
    return cursor


def produce_model(tmp_path, monkeypatch, fmt, *, sharded):
    folder = tmp_path / "model"
    folder.mkdir()
    cfg = config(fmt, dtype="float16" if fmt == "awq" else "bfloat16")
    for key in ("hidden_size", "intermediate_size", "num_hidden_layers", "max_window_layers", "vocab_size",
                "num_attention_heads", "num_key_value_heads", "bos_token_id", "eos_token_id"):
        monkeypatch.setitem(inv._CONFIG, key, cfg[key])
    write_json(folder / "config.json", cfg)
    fixed = {}
    for name in inv.TOKENIZER_PINS:
        data = (name + "\n").encode()
        if name == "tokenizer_config.json":
            data = encoded({"chat_template": "pinned template", "eos_token": "<end>",
                            "additional_special_tokens": ["<end>"], "added_tokens_decoder": {"63": {
                                "content": "<end>", "special": True, "normalized": False, "lstrip": False,
                                "rstrip": False, "single_word": False}}})
        (folder / name).write_bytes(data)
        fixed[name] = digest(data)
    monkeypatch.setattr(inv, "TOKENIZER_PINS", fixed)
    generation = encoded(dict(eos_token_id=[63, 62]))
    (folder / "generation_config.json").write_bytes(generation)
    monkeypatch.setattr(inv, "GENERATION_PIN", digest(generation))
    specs = inv._expected_tensors(cfg, fmt, "F16" if fmt == "awq" else "BF16")
    mapping = {}
    if sharded:
        items = list(specs.items())
        split = len(items) // 2
        total = 0
        for seq, shard in enumerate([dict(items[:split]), dict(items[split:])], 1):
            name = f"model-{seq:05d}-of-00002.safetensors"
            total += tensors(folder / name, shard)
            mapping.update(dict.fromkeys(shard, name))
        write_json(folder / inv.INDEX, {"metadata": {"total_size": total}, "weight_map": mapping})
    else:
        tensors(folder / "model.safetensors", specs)
    lineage = {"calibration_sha256": "a"*64, "merged_manifest_sha256": "b"*64} if fmt == "awq" else {
        "adapter_receipt_sha256": "c"*64}
    return folder, cfg, lineage


@pytest.mark.parametrize("fmt", ["merged-16bit", "awq"])
@pytest.mark.parametrize("sharded", [True, False])
def test_seal_and_verify_while_rejecting_same_size_changes(tmp_path, monkeypatch, fmt, sharded):
    model, _, lineage = produce_model(tmp_path, monkeypatch, fmt, sharded=sharded)
    manifest = tmp_path / "manifest.json"
    reference = inv.write(model, manifest, format=fmt, lineage=lineage)
    assert inv.verify(model, manifest, reference) == json.loads(manifest.read_bytes())
    result = inv.verify(model, manifest, reference)
    assert result["lineage"] == lineage
    assert result["format"] == fmt
    assert len(result["files"]) == (9 if sharded else 7)
    assert result["model"] == inv.REPOSITORY and result["base_revision"] == inv.REVISION
    assert result["tensor_count"] == (29 if fmt == "awq" else 15)
    with pytest.raises(FileExistsError):
        inv.write(model, manifest, format=fmt, lineage=lineage)
    weights = sorted(model.glob("*.safetensors"))[-1]
    with weights.open("r+b") as stream:
        stream.seek(-1, 2)
        stream.write(b"1")
    with pytest.raises(ValueError, match="artifact"):
        inv.verify(model, manifest, reference)


@pytest.mark.parametrize("corrupt", ["spurious", "dtype", "offset", "shape", "missing", "link", "tokenizer",
                                    "generation", "config", "alternate_weights", "remote_code", "index_map",
                                    "index_total", "quant_config", "module_skip", "duplicate_json", "extra_weight",
                                    "attention_bias", "rope_scaling", "layer_types"])
def test_invalid_model_cannot_be_sealed(tmp_path, monkeypatch, corrupt):
    fmt = "awq" if corrupt in ("quant_config", "module_skip") else "merged-16bit"
    sharded = corrupt.startswith("index_")
    model, cfg, lineage = produce_model(tmp_path, monkeypatch, fmt, sharded=sharded)
    path = model / "model.safetensors"
    specs = inv._expected_tensors(cfg, fmt, "BF16")
    name = "model.layers.0.self_attn.q_proj.weight"
    if corrupt == "spurious":
        (model / "pytorch_model.bin").write_bytes(b"untrusted")
    elif corrupt == "dtype":
        tensors(path, specs, dtype_replace="F16")
    elif corrupt == "offset":
        tensors(path, specs, mutate=lambda d: d[name]["data_offsets"].__setitem__(0, 1))
    elif corrupt == "shape":
        tensors(path, specs, mutate=lambda d: d[name].__setitem__("shape", [128, 127]))
    elif corrupt == "missing":
        specs.pop(name)
        tensors(path, specs)
    elif corrupt == "link":
        path.rename(tmp_path / "outside")
        from os import link
        link(tmp_path / "outside", path)
    elif corrupt == "tokenizer":
        (model / "tokenizer.json").write_bytes(b"changed token bytes")
    elif corrupt == "generation":
        write_json(model / "generation_config.json", {"eos_token_id": 0})
    elif corrupt == "duplicate_json":
        (model / "config.json").write_bytes(b'{"model_type":"evil","model_type":"qwen2"}')
    elif corrupt == "config":
        write_json(model / "config.json", dict(cfg, hidden_size=cfg["hidden_size"] * 2))
    elif corrupt == "attention_bias":
        write_json(model / "config.json", dict(cfg, attention_bias=False))
    elif corrupt == "rope_scaling":
        write_json(model / "config.json", dict(cfg, rope_scaling={"factor": 2}))
    elif corrupt == "layer_types":
        write_json(model / "config.json", dict(cfg, layer_types=["sliding_attention"]))
    elif corrupt == "remote_code":
        write_json(model / "config.json", dict(cfg, auto_map={"AutoModel": "example.Raw"}))
    elif corrupt == "alternate_weights":
        (model / "model-00001-of-00001.safetensors").write_bytes(path.read_bytes())
    elif corrupt == "extra_weight":
        specs["model.layers.1.self_attn.q_proj.weight"] = ("BF16", [128, 128])
        tensors(path, specs)
    elif corrupt == "index_map":
        index = json.loads((model / inv.INDEX).read_bytes())
        index["weight_map"][name] = "model-00001-of-00002.safetensors" if (
            index["weight_map"][name] == "model-00002-of-00002.safetensors") else "model-00002-of-00002.safetensors"
        write_json(model / inv.INDEX, index)
    elif corrupt == "index_total":
        index = json.loads((model / inv.INDEX).read_bytes())
        index["metadata"]["total_size"] += 1
        write_json(model / inv.INDEX, index)
    elif corrupt in ("quant_config", "module_skip"):
        cfg["quantization_config"].update(
            {"group_size": 64} if corrupt == "quant_config" else {"modules_to_not_convert": ["q_proj"]})
        write_json(model / "config.json", cfg)
    manifest = tmp_path / "manifest.json"
    with pytest.raises(ValueError):
        inv.write(model, manifest, format=fmt, lineage=lineage)
    assert not manifest.exists()


def test_manifest_requires_explicit_pin_and_cannot_live_inside_model(tmp_path, monkeypatch):
    model, _, lineage = produce_model(tmp_path, monkeypatch, "merged-16bit", sharded=False)
    with pytest.raises(ValueError, match="outside"):
        inv.write(model, model / "manifest.json", format="merged-16bit", lineage=lineage)
    manifest = tmp_path / "manifest.json"
    sha = inv.write(model, manifest, format="merged-16bit", lineage=lineage)
    for invalid in ("", "0"*64):
        with pytest.raises(ValueError, match="pin"):
            inv.verify(model, manifest, invalid)
    manipulated = json.loads(manifest.read_bytes())
    manipulated["lineage"]["calibration_sha256"] = "a"*64
    write_json(manifest, manipulated)
    with pytest.raises(ValueError, match="pin"):
        inv.verify(model, manifest, sha)
    with pytest.raises(ValueError):
        inv.verify(model, manifest, digest(manifest.read_bytes()))


def test_unpinned_lineage_is_rejected(tmp_path, monkeypatch):
    model, _, _ = produce_model(tmp_path, monkeypatch, "awq", sharded=False)
    with pytest.raises(ValueError, match="lineage"):
        inv.build(model, format="awq", lineage={"adapter_receipt_sha256": "a"*64})
    with pytest.raises(ValueError, match="lineage"):
        inv.build(model, format="awq", lineage={"calibration_sha256": None, "merged_manifest_sha256": "a"*64})


def test_unsigned_fixture_cannot_be_published_by_real_cli(tmp_path, monkeypatch):
    model, _, lineage = produce_model(tmp_path, monkeypatch, "merged-16bit", sharded=False)
    manifest = tmp_path / "manifest.json"
    result = subprocess.run(
        [sys.executable, "-B", "-m", inv.__name__, "build", "--model", str(model), "--manifest", str(manifest),
         "--format", "merged-16bit", "--adapter-receipt-sha256", lineage["adapter_receipt_sha256"]],
        cwd=Path.cwd(), check=False, capture_output=True,
    )
    assert result.returncode == 2
    assert b"Qwen2.5" in result.stderr
    assert not manifest.exists()



def test_compatible_tokenizer_sidecars_and_optional_legacy_pair(tmp_path, monkeypatch):
    model, _, lineage = produce_model(tmp_path, monkeypatch, "merged-16bit", sharded=False)
    config = json.loads((model / "tokenizer_config.json").read_bytes())
    chat = model / "chat_template.jinja"
    chat.write_bytes(config["chat_template"].encode())
    special = model / "special_tokens_map.json"
    token = {**config["added_tokens_decoder"]["63"], "__type": "AddedToken"}
    write_json(special, {"eos_token": token, "additional_special_tokens": ["<end>"]})
    (model / "vocab.json").unlink()
    (model / "merges.txt").unlink()
    receipt = inv.build(model, format="merged-16bit", lineage=lineage)
    assert special.name in receipt["files"] and chat.name in receipt["files"]
    chat.write_bytes(b"alternate template")
    with pytest.raises(ValueError, match="chat template"):
        inv.build(model, format="merged-16bit", lineage=lineage)
    chat.write_bytes(config["chat_template"].encode())
    write_json(special, {"eos_token": {**token, "lstrip": True}})
    with pytest.raises(ValueError, match="special token"):
        inv.build(model, format="merged-16bit", lineage=lineage)


def test_failed_manifest_publish_cleans_up_temporary_file(tmp_path, monkeypatch):
    model, _, lineage = produce_model(tmp_path, monkeypatch, "merged-16bit", sharded=False)
    manifest = tmp_path / "manifest.json"
    def fail(source, target):
        assert source.is_file() and not target.exists()
        raise OSError("publish failed")
    monkeypatch.setattr(inv.os, "link", fail)
    with pytest.raises(OSError, match="publish failed"):
        inv.write(model, manifest, format="merged-16bit", lineage=lineage)
    assert list(tmp_path.iterdir()) == [model]
