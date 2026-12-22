import copy
from types import SimpleNamespace as Ns

import pytest

from research.v3.unified import serve_adapter_runtime as rt


def pin(letter):
    return letter * 64


def artifacts(monkeypatch):
    adapter = dict(adapter_sha256=pin("a"), adapter_config_sha256=pin("b"))
    monkeypatch.setattr(rt.dev_adapter, "verify_adapter_receipt", lambda *a, **kw: adapter)
    tokenizer = {name: {"sha256": checksum, "size": 10 + index}
                 for index, (name, checksum) in enumerate(rt.serve_inventory.TOKENIZER_PINS.items())}
    base = {"files": {**tokenizer, "config.json": {"size": 1, "sha256": pin("b")}}}
    merged = {"files": {**tokenizer, "config.json": {"size": 2, "sha256": pin("c")}},
              "format": "merged-16bit", "dtype": "BF16", "lineage": {"adapter_receipt_sha256": pin("c")}}
    awq = {"files": {**tokenizer, "config.json": {"size": 3, "sha256": pin("d")}},
           "format": "awq", "dtype": "F16",
           "lineage": {"merged_manifest_sha256": pin("d"), "calibration_sha256": pin("e")}}
    monkeypatch.setattr(rt.dev_worker, "read_inventory", lambda *a: base)
    monkeypatch.setattr(rt.serve_inventory, "verify", lambda root, *a: {"merged": merged, "awq": awq}[root])
    options = dict(arm="C3", manifest_sha256=pin("f"), base_inventory=("base", pin("1")),
                   adapter_receipt=("receipt", pin("c")), research_adapter_weights_sha256=pin("a"),
                   research_adapter_config_sha256=pin("b"), merged=("merged", "manifest", pin("d")),
                   awq=("awq", "manifest", pin("2")), calibration_sha256=pin("e"),
                   worker_source_sha256=pin("3"), decoding_sha256=pin("4"))
    return options, adapter, merged, awq


def test_bind_three_distinct_runtimes_and_keep_lineage_separate(monkeypatch):
    options, _, _, _ = artifacts(monkeypatch)
    specs = rt.bind_variants(**options)
    assert set(specs) == {"detached", "merged", "awq"}
    assert len({spec.runtime_sha256 for spec in specs.values()}) == 3
    assert len({spec.model_files_sha256 for spec in specs.values()}) == 3
    assert len({spec.tokenizer_sha256 for spec in specs.values()}) == 1
    assert specs["detached"].active_adapter_sha256 == pin("a")
    assert all(specs[name].active_adapter_sha256 is None for name in ("merged", "awq"))
    assert all(spec.adapter_receipt_sha256 == pin("c") for spec in specs.values())
    assert specs["awq"].quantization == "awq_marlin"


@pytest.mark.parametrize("problem", ["wrong_adapter", "wrong_merge", "wrong_calibration", "wrong_tokenizer", "wrong_format"])
def test_refuse_crossed_lineage(monkeypatch, problem):
    options, adapter, merged, awq = artifacts(monkeypatch)
    if problem == "wrong_adapter":
        adapter["adapter_sha256"] = pin("9")
    if problem == "wrong_merge":
        awq["lineage"]["merged_manifest_sha256"] = pin("9")
    if problem == "wrong_calibration":
        options["calibration_sha256"] = pin("9")
    if problem == "wrong_tokenizer":
        awq["files"]["merges.txt"] = {"sha256": pin("9"), "size": 22}
    if problem == "wrong_format":
        merged["dtype"] = "FP16"
    with pytest.raises(ValueError):
        rt.bind_variants(**options)


@pytest.mark.parametrize("variant", ["detached", "merged", "awq"])
def test_match_loaded_model_and_per_request_lora(tmp_path, monkeypatch, variant):
    options, _, _, _ = artifacts(monkeypatch)
    spec = rt.bind_variants(**options)[variant]
    model = tmp_path / "model"
    adapter = tmp_path / "adapter" if variant == "detached" else None
    cfg = Ns(model=str(model), tokenizer=str(model), dtype=f"torch.{spec.dtype}", quantization=spec.quantization)
    req = (Ns(lora_int_id=1, lora_name=f"vla_{pin('a')[:16]}", lora_path=str(adapter))
           if adapter else None)
    engine = Ns(model_config=cfg, lora_config=Ns() if adapter else None,
                list_loras=lambda: {1} if adapter else pytest.fail("Disabled LoRA has no manager"))
    assert rt.verify_loaded_engine(spec, engine, model_path=model, adapter_path=adapter, lora=req) == req
    rt.verify_generation_adapter(spec, Ns(lora_request=req, finished=True), loaded_lora=req, control="active")
    for key, bad in (("model", str(tmp_path / "other")), ("dtype", "float64"), ("quantization", "gptq")):
        broken = copy.copy(engine)
        broken.model_config = Ns(**{**vars(cfg), key: bad})
        with pytest.raises(ValueError):
            rt.verify_loaded_engine(spec, broken, model_path=model, adapter_path=adapter, lora=req)
    if adapter:
        with pytest.raises(ValueError, match="LoRA"):
            rt.verify_generation_adapter(spec, Ns(lora_request=None, finished=True), loaded_lora=req, control="active")
        rt.verify_generation_adapter(spec, Ns(lora_request=None, finished=True), loaded_lora=req, control="disabled")
    else:
        with pytest.raises(ValueError, match="LoRA"):
            rt.verify_generation_adapter(spec, Ns(lora_request=Ns(lora_int_id=1), finished=True),
                                         loaded_lora=None, control="active")


def test_ablation_binds_prompt_lease_worker_and_round_trip(monkeypatch):
    options, _, _, _ = artifacts(monkeypatch)
    spec = rt.bind_variants(**options)["detached"]
    worker = dict(app_id="ap-ABCDEFGHIJ", task_id="ta-ABCDEFGHIJ", process_id="example-process")
    rows = [
        dict(**worker, runtime_sha256=spec.runtime_sha256, request_id=f"00000000-0000-4000-8000-00000000000{i}",
             prompt_sha256=pin("5"), seed=3407, control=control,
             lora_sha256=spec.active_adapter_sha256 if control != "disabled" else None,
             lora_config_sha256=spec.active_adapter_config_sha256 if control != "disabled" else None,
             output_tokens_sha256=pin(output), finish_reason="stop", admitted_ms=1000 + i, ended_ms=1001 + i)
        for i, (control, output) in enumerate((("active", "6"), ("disabled", "7"), ("restored", "6")))
    ]
    args = dict(expected_worker=worker, expected_prompts={pin("5")}, opened_ms=1000, expires_ms=2000)
    result = rt.verify_ablation(spec, rows, **args)
    assert result["changed"] == 1 and result["matched"] == 1
    for index, key, bad in ((1, "task_id", "ta-other"), (1, "prompt_sha256", pin("8")),
                            (1, "seed", 3408), (1, "runtime_sha256", pin("8")),
                            (1, "request_id", rows[0]["request_id"]), (1, "admitted_ms", 1000),
                            (1, "ended_ms", 2001), (1, "output_tokens_sha256", pin("6")),
                            (1, "lora_sha256", pin("a")), (1, "lora_config_sha256", pin("b")),
                            (2, "output_tokens_sha256", pin("8")), (2, "finish_reason", "abort")):
        broken = copy.deepcopy(rows)
        broken[index][key] = bad
        with pytest.raises(ValueError):
            rt.verify_ablation(spec, broken, **args)



@pytest.mark.parametrize("variant", ["detached", "merged", "awq"])
def test_verify_mounted_artifacts(tmp_path, monkeypatch, variant):
    options, _, _, _ = artifacts(monkeypatch)
    spec = rt.bind_variants(**options)[variant]
    calls = []
    monkeypatch.setattr(rt.dev_worker, "file_pin", lambda path: spec.worker_source_sha256)
    monkeypatch.setattr(rt.dev_worker, "verify_model", lambda *args: calls.append("base"))
    monkeypatch.setattr(rt.dev_worker, "verify_adapter", lambda *args: calls.append("adapter"))
    local = dict(model_path=variant, artifact_manifest=tmp_path / "manifest.json",
                 worker_source=tmp_path / "worker.py", observed_decoding_sha256=spec.decoding_sha256,
                 adapter_path=tmp_path / "adapter" if variant == "detached" else None)
    assert rt.verify_worker_artifacts(spec, **local) == spec.runtime_sha256
    assert calls == (["base", "adapter"] if variant == "detached" else [])
    with pytest.raises(ValueError, match="decoding"):
        rt.verify_worker_artifacts(spec, **{**local, "observed_decoding_sha256": pin("9")})
    with pytest.raises(ValueError, match="adapter"):
        rt.verify_worker_artifacts(spec, **{**local, "adapter_path": None if variant == "detached" else tmp_path})
    monkeypatch.setattr(rt.dev_worker, "file_pin", lambda path: pin("9"))
    with pytest.raises(ValueError, match="source"):
        rt.verify_worker_artifacts(spec, **local)
