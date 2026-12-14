"""Bind the three serving formats of a selected fine-tuned arm to frozen artifacts."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import re
from uuid import UUID

from . import dev_adapter, dev_worker, serve_inventory


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _pin(value):
    return isinstance(value, str) and dev_worker.PIN.fullmatch(value) is not None


def _digest(value):
    return dev_worker.digest(dev_worker.canonical(value))


@dataclass(frozen=True, slots=True)
class Variant:
    arm: str
    format: str
    seed: int
    manifest_sha256: str
    base_revision: str
    image: str
    artifact_manifest_sha256: str
    model_files_sha256: str
    tokenizer_sha256: str
    adapter_receipt_sha256: str
    adapter_weights_sha256: str
    adapter_config_sha256: str
    upstream_manifest_sha256: str | None
    calibration_sha256: str | None
    worker_source_sha256: str
    decoding_sha256: str
    dtype: str
    quantization: str | None

    @property
    def runtime_sha256(self):
        return _digest({"schema": "vietlaw-adapter-serving-runtime/1", **asdict(self)})

    @property
    def active_adapter_sha256(self):
        return self.adapter_weights_sha256 if self.format == "detached" else None

    @property
    def active_adapter_config_sha256(self):
        return self.adapter_config_sha256 if self.format == "detached" else None


def bind_variants(*, arm, manifest_sha256, base_inventory, adapter_receipt, research_adapter_weights_sha256,
                  research_adapter_config_sha256, merged, awq, calibration_sha256, worker_source_sha256,
                  decoding_sha256):
    """Verify the selected D80 adapter and model files before constructing runtime identities.

    Each path is paired with an independently supplied pin. The application, worker source
    and decoding pins must come from the verified serving package and configuration.
    """
    base_pin = base_inventory[1]
    receipt_pin = adapter_receipt[1]
    merged_pin, awq_pin = merged[2], awq[2]
    _require(arm in dev_adapter.RECIPES and all(map(_pin, (
        manifest_sha256, base_pin, receipt_pin, merged_pin, awq_pin, calibration_sha256,
        research_adapter_weights_sha256, research_adapter_config_sha256,
        worker_source_sha256, decoding_sha256,
    ))), "Invalid selected arm or artifact pins")
    seed = 3407
    adapter = dev_adapter.verify_adapter_receipt(*adapter_receipt, arm=arm, seed=seed)
    expected_adapter = research_adapter_weights_sha256, research_adapter_config_sha256
    _require((adapter["adapter_sha256"], adapter["adapter_config_sha256"]) == expected_adapter,
             "Serving adapter differs from the selected D80 research adapter")
    base_model = dev_worker.read_inventory(*base_inventory)
    merged_model = serve_inventory.verify(*merged)
    awq_model = serve_inventory.verify(*awq)
    _require((merged_model["format"], merged_model["dtype"]) == ("merged-16bit", "BF16")
             and merged_model["lineage"] == {"adapter_receipt_sha256": receipt_pin},
             "Merged BF16 model differs from the selected adapter")
    _require((awq_model["format"], awq_model["dtype"]) == ("awq", "F16") and awq_model["lineage"] == {
        "merged_manifest_sha256": merged_pin, "calibration_sha256": calibration_sha256,
    }, "AWQ model differs from the selected merged model or calibration")
    tokens = {name: base_model["files"][name] for name in dev_worker.TOKENIZER}
    _require(all(doc["files"].get(name) == entry for doc in (merged_model, awq_model)
                 for name, entry in tokens.items()), "Tokenization differs across serving variants")
    common = dict(arm=arm, seed=seed, manifest_sha256=manifest_sha256, base_revision=dev_worker.REVISION,
                  image=dev_worker.IMAGE, tokenizer_sha256=_digest(tokens), adapter_receipt_sha256=receipt_pin,
                  adapter_weights_sha256=expected_adapter[0], adapter_config_sha256=expected_adapter[1],
                  worker_source_sha256=worker_source_sha256, decoding_sha256=decoding_sha256)
    specs = (
        ("detached", base_model, base_pin, None, None, "bfloat16", None),
        ("merged", merged_model, merged_pin, receipt_pin, None, "bfloat16", None),
        ("awq", awq_model, awq_pin, merged_pin, calibration_sha256, "float16", "awq_marlin"),
    )
    return {name: Variant(format=name, artifact_manifest_sha256=pin, upstream_manifest_sha256=upstream,
                          model_files_sha256=_digest(doc["files"]), calibration_sha256=calibration,
                          dtype=dtype, quantization=quantization, **common)
            for name, doc, pin, upstream, calibration, dtype, quantization in specs}


def verify_worker_artifacts(spec, *, model_path, artifact_manifest, worker_source, observed_decoding_sha256,
                            adapter_path=None):
    """Check local, mounted bytes and decoding immediately before loading the engine."""
    _require(dev_worker.file_pin(worker_source) == spec.worker_source_sha256
             and observed_decoding_sha256 == spec.decoding_sha256,
             "Mounted worker source or decoding differs from the runtime binding")
    if spec.format == "detached":
        document = dev_worker.read_inventory(artifact_manifest, spec.artifact_manifest_sha256)
        dev_worker.verify_model(model_path, document)
        _require(adapter_path is not None, "The detached adapter is missing")
        dev_worker.verify_adapter(adapter_path, spec.active_adapter_sha256, spec.active_adapter_config_sha256)
    else:
        _require(adapter_path is None, "Merged and AWQ weights must start without a mounted adapter")
        document = serve_inventory.verify(model_path, artifact_manifest, spec.artifact_manifest_sha256)
        expected = ("merged-16bit", "BF16") if spec.format == "merged" else ("awq", "F16")
        _require((document["format"], document["dtype"]) == expected, "Mounted model format differs")
    files = document["files"]
    _require(_digest(files) == spec.model_files_sha256
             and _digest({name: files[name] for name in dev_worker.TOKENIZER}) == spec.tokenizer_sha256,
             "Mounted model or tokenizer differs from the runtime binding")
    return spec.runtime_sha256


def _path_equal(value, path):
    return isinstance(value, (str, Path)) and bool(value) and Path(value).resolve() == Path(path).resolve()


def _lora_signature(lora):
    if lora is None:
        return None
    return getattr(lora, "lora_int_id", None), getattr(lora, "lora_name", None), getattr(lora, "lora_path", None)


def verify_loaded_engine(spec, engine, *, model_path, adapter_path, lora):
    """Check vLLM model and tokenizer paths, dtype, quantization and active LoRA after boot."""
    config = engine.model_config
    _require(_path_equal(config.model, model_path) and _path_equal(config.tokenizer, model_path)
             and str(config.dtype) == f"torch.{spec.dtype}" and config.quantization == spec.quantization,
             "Loaded vLLM configuration differs from the runtime binding")
    if spec.active_adapter_sha256 is None:
        _require(adapter_path is None and lora is None and engine.lora_config is None,
                 "Unexpected LoRA on the merged or quantized engine")
    else:
        identity, name, path = _lora_signature(lora) if lora is not None else (None, None, None)
        _require(type(identity) is int and identity == 1 and name == "vla_" + spec.active_adapter_sha256[:16]
                 and adapter_path is not None and _path_equal(path, adapter_path)
                 and engine.lora_config is not None and engine.list_loras() == {1},
                 "Active LoRA differs from the bound adapter")
    return lora


def verify_generation_adapter(spec, result, *, loaded_lora, control="active"):
    """Check vLLM's completion metadata before admitting the response as evidence."""
    _require(control in ("active", "disabled", "restored")
             and (control == "active" or spec.format == "detached")
             and getattr(result, "finished", False) is True and hasattr(result, "lora_request")
             and (loaded_lora is not None) is (spec.active_adapter_sha256 is not None),
             "Invalid completion or LoRA control")
    claimed = result.lora_request
    expected = loaded_lora if control != "disabled" else None
    _require(_lora_signature(claimed) == _lora_signature(expected)
             and (claimed is None) is (expected is None),
             "vLLM completion LoRA differs from the request")


_SCOPE = {"app_id", "task_id", "process_id"}
_FIELDS = _SCOPE | {
    "runtime_sha256", "request_id", "prompt_sha256", "seed", "control",
    "lora_sha256", "lora_config_sha256", "output_tokens_sha256", "finish_reason", "admitted_ms", "ended_ms",
}


def _request_id(value):
    try:
        return isinstance(value, str) and str(UUID(value, version=4)) == value
    except ValueError:
        return False


def verify_ablation(spec, rows, *, expected_worker, expected_prompts, opened_ms, expires_ms):
    """Verify response receipts from the same authenticated worker with LoRA on, off and restored."""
    _require(spec.format == "detached" and isinstance(expected_worker, dict) and expected_worker.keys() == _SCOPE
             and all(isinstance(value, str) for value in expected_worker.values())
             and re.fullmatch(r"ap-[a-zA-Z0-9]{10,64}", expected_worker["app_id"])
             and dev_worker.TASK.fullmatch(expected_worker["task_id"])
             and 1 <= len(expected_worker["process_id"]) <= 100,
             "Expected a bound adapter and independent worker identity")
    _require(isinstance(expected_prompts, (set, frozenset)) and 0 < len(expected_prompts) <= 16
             and all(map(_pin, expected_prompts)) and len(rows) == 3 * len(expected_prompts)
             and type(opened_ms) is int and type(expires_ms) is int and 0 < opened_ms < expires_ms,
             "Incomplete adapter control cases or lease")
    request_ids, prompts = set(), set()
    changed = 0
    end = opened_ms
    for index in range(0, len(rows), 3):
        group = rows[index:index + 3]
        for row, control in zip(group, ("active", "disabled", "restored"), strict=True):
            _require(isinstance(row, dict) and row.keys() == _FIELDS
                     and all(row[k] == value for k, value in expected_worker.items())
                     and row["runtime_sha256"] == spec.runtime_sha256
                     and type(row["seed"]) is int and row["seed"] == spec.seed
                     and row["control"] == control and row["finish_reason"] in ("stop", "length")
                     and _pin(row["output_tokens_sha256"]) and _request_id(row["request_id"])
                     and row["request_id"] not in request_ids
                     and type(row["admitted_ms"]) is int and type(row["ended_ms"]) is int
                     and end <= row["admitted_ms"] < row["ended_ms"] <= expires_ms,
                     "Adapter control receipt differs from the expected worker, request or lease")
            expected = (None, None) if control == "disabled" else (
                spec.active_adapter_sha256, spec.active_adapter_config_sha256,
            )
            _require((row["lora_sha256"], row["lora_config_sha256"]) == expected,
                     "Adapter control used an unexpected LoRA")
            request_ids.add(row["request_id"])
            end = row["ended_ms"]
        active, disabled, restored = group
        prompt = active["prompt_sha256"]
        _require(_pin(prompt) and prompt in expected_prompts and prompt not in prompts
                 and all(row["prompt_sha256"] == prompt for row in group)
                 and all(active[key] == restored[key] for key in ("output_tokens_sha256", "finish_reason")),
                 "Adapter control did not replay the same prompt and pinned adapter")
        prompts.add(prompt)
        changed += active["output_tokens_sha256"] != disabled["output_tokens_sha256"]
    _require(prompts == expected_prompts and changed > 0, "No output changed when LoRA was disabled")
    return dict(schema="vietlaw-adapter-ablation/1", arm=spec.arm, runtime_sha256=spec.runtime_sha256,
                matched=len(prompts), changed=changed, observations_sha256=_digest(rows))
