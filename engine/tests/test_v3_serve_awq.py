from hashlib import sha256
import json
import sys
from types import SimpleNamespace

import pytest

from VietLawAssist_Cloud_V2.training.v3.checkpoint import canonical_json
from VietLawAssist_Cloud_V2.training.v3.inputs import TASKS
from research.v3.unified import serve_awq as awq

PIN = "2" * 64
MERGED = "3" * 64
ADAPTER = "4" * 64


def frozen():
    rows = []
    for index, task in enumerate(TASKS):
        for n in range(64):
            train = n < 56
            ids = (index * 100 + n,) + (500,) * 62 + (151645,)
            rows.append(SimpleNamespace(row_id=f"case-{index}-{n}", family=f"f-{index}-{n}", task=task,
                                        split="train" if train else "validation",
                                        c3=SimpleNamespace(input_ids=ids),
                                        c4=SimpleNamespace(input_ids=(ids[0], 700, *ids[2:]))))
    return SimpleNamespace(pairs=SimpleNamespace(rows=rows), recipe=SimpleNamespace(version="V2", seed=3407),
                           verification={"spot_checked": 77}, sha256=PIN)


def test_calibration_balances_tasks_and_uses_only_train():
    data = frozen()
    receipt, tokens = awq.calibration(data, "C4", MERGED, ADAPTER)
    assert receipt["dataset"] == "V2"
    assert receipt["split"] == "train"
    assert receipt["tasks"] == dict.fromkeys(TASKS, 16)
    assert receipt["samples"] == 128
    assert receipt["tokens"] == 8192
    assert receipt["expected_blocks"] == 4
    assert len(set(t[0] for t in tokens)) == 128
    assert all(t[0] % 100 < 56 and t[1] == 700 for t in tokens)
    assert receipt["ordered_tokens_sha256"] == sha256(canonical_json(tokens)).hexdigest()
    data.pairs.rows.reverse()
    assert awq.calibration(data, "C4", MERGED, ADAPTER) == (receipt, tokens)
    assert b"case-" not in canonical_json(receipt)


@pytest.mark.parametrize("tamper", ["unknown-split", "changed-recipe", "too-few-spots", "duplicate", "leaked-family"])
def test_rejects_unapproved_calibration_data(tamper):
    data = frozen()
    if tamper == "unknown-split":
        data.pairs.rows[-1].split = "D80"
    if tamper == "changed-recipe":
        data.recipe.version = "V1"
    if tamper == "too-few-spots":
        data.verification["spot_checked"] = 76
    if tamper == "duplicate":
        data.pairs.rows[1].row_id = data.pairs.rows[0].row_id
    if tamper == "leaked-family":
        data.pairs.rows[0].family = data.pairs.rows[63].family
    with pytest.raises(ValueError):
        awq.calibration(data, "C4", MERGED, ADAPTER)


def test_bundle_and_adapter_must_match_verified_source(tmp_path, monkeypatch):
    base = tmp_path / "merged"
    base.mkdir()
    manifest = tmp_path / "merged.json"
    adapter = tmp_path / "receipt.json"
    bundle = tmp_path / "training.gz"
    calls = []

    def verify_model(root, path, pin):
        calls.append((root, path, pin))
        return {"format": "merged-16bit", "lineage": {"adapter_receipt_sha256": ADAPTER}}

    monkeypatch.setattr(awq, "verify_model", verify_model)
    monkeypatch.setattr(awq.dev_adapter, "verify_adapter_receipt", lambda *args, **kwargs: {
        "bundle_sha256": PIN,
    })
    monkeypatch.setattr(awq.kaggle_release, "read_frozen", lambda *args: frozen())
    args = dict(merged=base, merged_manifest=manifest, merged_sha256=MERGED, adapter_receipt=adapter,
                adapter_sha256=ADAPTER, bundle=bundle, arm="C3", seed=3407)
    assert awq.prepare(**args)[0]["arm"] == "C3"
    assert calls == [(base, manifest, MERGED)]
    monkeypatch.setattr(awq.dev_adapter, "verify_adapter_receipt", lambda *args, **kwargs: {
        "bundle_sha256": "f" * 64,
    })
    with pytest.raises(ValueError, match="bundle"):
        awq.prepare(**args)
    monkeypatch.setattr(awq, "verify_model", lambda *args: {
        "format": "merged-16bit", "lineage": {"adapter_receipt_sha256": "e" * 64},
    })
    with pytest.raises(ValueError, match="lineage"):
        awq.prepare(**args)


def test_package_publishes_only_after_verify(tmp_path, monkeypatch):
    source = tmp_path / "base"
    source.mkdir()
    destination = tmp_path / "output"
    receipt, tokens = awq.calibration(frozen(), "C3", MERGED, ADAPTER)
    pin = sha256(canonical_json(receipt)).hexdigest()
    events = []

    def run(model, output, rows, seed):
        assert model == source and rows == tokens and seed == 3407
        assert not destination.exists()
        output.mkdir()
        (output / "model.safetensors").write_bytes(b"fixture")
        return {"quantizer": "synthetic test"}

    def inventory(model, manifest, *, format, lineage):
        events.append(lineage)
        assert format == "awq"
        assert (model / "model.safetensors").is_file()
        assert not destination.exists()
        manifest.write_bytes(canonical_json(lineage))
        return sha256(manifest.read_bytes()).hexdigest()

    monkeypatch.setattr(awq, "run_autoawq", run)
    monkeypatch.setattr(awq, "write_model_manifest", inventory)
    with pytest.raises(ValueError, match="calibration"):
        awq.publish(source, destination, receipt, tokens, "a" * 64)
    assert not destination.exists()

    def broken_inventory(*args, **kwargs):
        raise ValueError("synthetic wrong output")

    monkeypatch.setattr(awq, "write_model_manifest", broken_inventory)
    with pytest.raises(ValueError, match="wrong output"):
        awq.publish(source, destination, receipt, tokens, pin)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["base"]

    monkeypatch.setattr(awq, "write_model_manifest", inventory)
    result = awq.publish(source, destination, receipt, tokens, pin)
    assert list((destination / "model").iterdir())[0].name == "model.safetensors"
    assert {p.name for p in destination.iterdir()} == {"model", "manifest.json", "calibration.json", "quantization.json"}
    assert events == [{"merged_manifest_sha256": MERGED, "calibration_sha256": pin}]
    assert result["manifest_sha256"] == sha256((destination / "manifest.json").read_bytes()).hexdigest()
    with pytest.raises(FileExistsError):
        awq.publish(source, destination, receipt, tokens, pin)


def test_upstream_autoawq_uses_exact_tokens_and_preserves_runtime_metadata(tmp_path, monkeypatch):
    model = tmp_path / "merged"
    model.mkdir()
    token_files = (*awq.SOURCE_METADATA, "chat_template.jinja", "special_tokens_map.json", "LICENSE")
    for name in token_files:
        (model / name).write_bytes(b"original")
    (model / "config.json").write_bytes(canonical_json({
        "dtype": "bfloat16", "torch_dtype": "bfloat16", "use_cache": True, "max_position_embeddings": 32768,
    }))
    _, tokens = awq.calibration(frozen(), "C4", MERGED, ADAPTER)
    dest = tmp_path / "awq"
    calls = []
    torch = SimpleNamespace(version=SimpleNamespace(cuda="12.4"),
                            cuda=SimpleNamespace(is_available=lambda: True, device_count=lambda: 1,
                                                 get_device_name=lambda _: "stub"),
                            manual_seed=lambda seed: calls.append(("seed", seed)), float16="stub-dtype")
    quant_config = {"bits": 4, "group_size": 128, "version": "gemm", "zero_point": True, "quant_method": "awq"}

    class Model:
        def quantize(self, tokenizer, **kwargs):
            assert tokenizer == "stub"
            assert kwargs == dict(quant_config=awq.QUANT_CONFIG, calib_data=tokens, split="train",
                                  max_calib_samples=128, max_calib_seq_len=2048, n_parallel_calib_samples=1,
                                  max_chunk_memory=awq.CHUNK_BYTES)

        def save_quantized(self, directory, *, safetensors, shard_size):
            assert directory == str(dest) and safetensors and shard_size == "5GB"
            dest.mkdir()
            (dest / "config.json").write_bytes(canonical_json({
                "quantization_config": quant_config, "use_cache": False, "torch_dtype": "float16",
            }))
            (dest / "generation_config.json").write_bytes(b"generated")

    def load_model(path, *, trust_remote_code, local_files_only, safetensors, torch_dtype, device_map, use_cache):
        assert path == str(model)
        assert trust_remote_code is False and local_files_only is True
        assert safetensors and torch_dtype == "stub-dtype" and device_map == {"": "cpu"} and use_cache
        calls.append(("load_model", path))
        return Model()

    def load_tokenizer(path, *, trust_remote_code, local_files_only):
        assert path == str(model)
        assert trust_remote_code is False and local_files_only is True
        return "stub"

    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    for key in ("HF_DATASETS_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "TOKENIZERS_PARALLELISM"):
        monkeypatch.setenv(key, "")
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "awq", SimpleNamespace(AutoAWQForCausalLM=SimpleNamespace(
        from_pretrained=load_model,
    )))
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(AutoTokenizer=SimpleNamespace(
        from_pretrained=load_tokenizer,
    )))
    monkeypatch.setattr(awq, "runtime_versions", lambda: awq.REQUIRED_VERSIONS)
    monkeypatch.setattr(awq, "random", SimpleNamespace(seed=lambda seed: calls.append(("random", seed))))

    out = awq.run_autoawq(model, dest, tokens, 3407)
    assert calls == [("seed", 3407), ("random", 3407), ("load_model", str(model))]
    assert out["quantizer"] == "AutoAWQ"
    assert out["quantization"] == awq.QUANT_CONFIG
    assert all((dest / name).read_bytes() == b"original" for name in token_files)
    assert json.loads((dest / "config.json").read_bytes()) == {
        "dtype": "float16", "torch_dtype": "float16", "use_cache": True,
        "max_position_embeddings": 32768, "quantization_config": quant_config,
    }


def test_cli_rebuilds_calibration_and_honors_pin(tmp_path, monkeypatch, capsys):
    receipt, tokens = awq.calibration(frozen(), "C3", MERGED, ADAPTER)

    def prepare(**kwargs):
        assert kwargs["arm"] == "C3"
        assert kwargs["merged"] == tmp_path / "model"
        return receipt, tokens

    monkeypatch.setattr(awq, "prepare", prepare)
    cli_args = ["--merged", str(tmp_path / "model"), "--merged-manifest", "manifest.json",
                "--merged-sha256", MERGED, "--adapter-receipt", "adapter.json", "--adapter-sha256", ADAPTER,
                "--bundle", "bundle.gz", "--arm", "C3", "--seed", "3407"]
    output = tmp_path / "calibration.json"
    assert awq.main(["calibration", *cli_args, "--output", str(output)]) == 0
    pin = capsys.readouterr().out.strip()
    assert pin == sha256(output.read_bytes()).hexdigest()
    with pytest.raises(SystemExit) as broken:
        awq.main(["quantize", *cli_args, "--output", str(tmp_path / "release"), "--calibration-sha256", "f" * 64])
    assert broken.value.code == 1
    assert "calibration" in capsys.readouterr().err


def test_parallel_publish_reserves_destination_before_gpu_start(tmp_path, monkeypatch):
    merged = tmp_path / "source"
    merged.mkdir()
    output = tmp_path / "output"
    receipt, rows = awq.calibration(frozen(), "C4", MERGED, ADAPTER)
    pin = awq.digest(receipt)
    (tmp_path / ".output.lock").mkdir()

    def should_not_run(*_):
        pytest.fail("an already reserved destination must prevent GPU work")

    monkeypatch.setattr(awq, "run_autoawq", should_not_run)
    with pytest.raises(FileExistsError, match="lock"):
        awq.publish(merged, output, receipt, rows, pin)
    assert (tmp_path / ".output.lock").is_dir() and not output.exists()
