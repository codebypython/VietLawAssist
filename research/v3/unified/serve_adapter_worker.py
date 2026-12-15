"""Private serving validation for a D80-selected adapter and its exported weights."""
from __future__ import annotations

from dataclasses import asdict
from importlib.metadata import version
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import time
from uuid import uuid4

from . import dev_worker as base
from . import serve_adapter_runtime as runtime


MOUNT = "/mnt/vla-adapter-serving"
SOURCE = Path(__file__)
APP_ID = re.compile(r"ap-[a-zA-Z0-9]{10,64}")
PROCESS_ID = re.compile(r"[a-f0-9]{32}")
SCALEDOWN_WINDOWS = {10, 30, 60, 120}
DECODING = {
    "implementation": "vllm-llm-chatml/1",
    "max_tokens": base.MAX_OUTPUT,
    "max_model_len": base.MAX_WINDOW,
    "exam_temperature": 0.05,
    "free_chat_temperature": 0.4,
    "frequency_penalty": 0.15,
    "top_p": 1.0,
    "n": 1,
    "seed": 3407,
    "include_finish_reason": True,
}


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _hash(value):
    return base.digest(base.canonical(value))


def decoding_sha256():
    """The hash supplied to bind_variants for this exact worker decoding."""
    return _hash(DECODING)


def now_ms():
    return time.time_ns() // 1_000_000


def _valid_variant(spec, runtime_sha256):
    _require(isinstance(spec, runtime.Variant) and spec.arm in ("C3", "C4")
             and type(spec.seed) is int and spec.seed == DECODING["seed"]
             and spec.base_revision == base.REVISION and spec.image == base.IMAGE
             and runtime._pin(runtime_sha256) and spec.runtime_sha256 == runtime_sha256
             and spec.decoding_sha256 == decoding_sha256()
             and spec.worker_source_sha256 == base.file_pin(SOURCE)
             and all(runtime._pin(item) for item in (
                 spec.manifest_sha256, spec.artifact_manifest_sha256, spec.model_files_sha256,
                 spec.tokenizer_sha256, spec.adapter_receipt_sha256, spec.adapter_weights_sha256,
                 spec.adapter_config_sha256,
             )), "Runtime identity differs from the pinned adapter worker")
    if spec.format == "detached":
        _require(spec.upstream_manifest_sha256 is None and spec.calibration_sha256 is None
                 and spec.dtype == "bfloat16" and spec.quantization is None, "Invalid detached format")
    elif spec.format == "merged":
        _require(spec.upstream_manifest_sha256 == spec.adapter_receipt_sha256 and spec.calibration_sha256 is None
                 and spec.dtype == "bfloat16" and spec.quantization is None, "Invalid merged BF16 format")
    else:
        _require(spec.format == "awq" and runtime._pin(spec.upstream_manifest_sha256)
                 and runtime._pin(spec.calibration_sha256) and spec.dtype == "float16"
                 and spec.quantization == "awq_marlin", "Invalid AWQ format")


def _engine_types():
    if sys.version_info[:2] != (3, 12) or {k: version(k) for k in base.VERSIONS} != base.VERSIONS:
        raise RuntimeError("Unexpected serving image runtime")
    import torch
    from vllm import LLM, SamplingParams
    from vllm.lora.request import LoRARequest

    if (torch.cuda.device_count() != 1 or torch.cuda.get_device_name(0) != "NVIDIA L4"
            or not torch.cuda.is_bf16_supported()):
        raise RuntimeError("Expected one NVIDIA L4 with BF16")
    return LLM, SamplingParams, LoRARequest


def _check_payload(payload, request_id):
    _require(isinstance(payload, dict) and payload.keys() == {
        "messages", "temperature", "max_tokens", "frequency_penalty", "include_finish_reason",
    } and type(payload["temperature"]) is float and payload["temperature"] in (
        DECODING["exam_temperature"], DECODING["free_chat_temperature"],
    ) and type(payload["max_tokens"]) is int and payload["max_tokens"] == DECODING["max_tokens"]
             and type(payload["frequency_penalty"]) is float
             and payload["frequency_penalty"] == DECODING["frequency_penalty"]
             and payload["include_finish_reason"] is DECODING["include_finish_reason"],
             "Observed Portal decoding differs from the pinned adapter serving settings")
    base.validate_request(request_id, 1, payload["messages"], payload["max_tokens"], DECODING["seed"])


class AdapterInference:
    """Run verified vLLM completions within one private Modal worker process."""

    def __init__(self, spec, *, runtime_sha256, model_path, artifact_manifest, expires, adapter_path=None):
        base.lease(expires, base.STARTUP_TIMEOUT)
        _valid_variant(spec, runtime_sha256)
        self.task_id = os.environ.get("MODAL_TASK_ID", "")
        self.process_id = uuid4().hex
        _require(base.TASK.fullmatch(self.task_id), "Missing authenticated Modal task identity")
        self.spec = spec
        self.model_path = model_path
        self.adapter_path = adapter_path
        self.expires = expires
        self.app_id = os.environ.get("MODAL_APP_ID")
        runtime.verify_worker_artifacts(
            spec, model_path=model_path, artifact_manifest=artifact_manifest, worker_source=SOURCE,
            observed_decoding_sha256=decoding_sha256(), adapter_path=adapter_path,
        )
        llm, self.sampling, lora_request = _engine_types()
        self.lora = None
        engine_config = dict(
            dtype=spec.dtype, quantization=spec.quantization, max_model_len=DECODING["max_model_len"],
            max_num_seqs=1, gpu_memory_utilization=0.88, enable_prefix_caching=False, enforce_eager=True,
            enable_lora=spec.format == "detached", disable_log_stats=True, load_format="safetensors",
            generation_config=None, trust_remote_code=False, swap_space=0,
        )
        if spec.format == "detached":
            engine_config.update(max_loras=1, max_lora_rank=16, max_cpu_loras=1, lora_dtype="bfloat16")
            self.lora = lora_request("vla_" + spec.active_adapter_sha256[:16], 1, str(adapter_path))
        self.engine = llm(model=str(model_path), tokenizer=str(model_path), **engine_config)
        if self.lora is not None and not self.engine.llm_engine.add_lora(self.lora):
            raise RuntimeError("Unable to load the pinned serving adapter")
        self.tokenizer = self.engine.get_tokenizer()
        self._check_loaded()

    def _check_loaded(self):
        runtime.verify_loaded_engine(
            self.spec, self.engine.llm_engine, model_path=self.model_path,
            adapter_path=self.adapter_path, lora=self.lora,
        )

    def identity(self, app_id):
        """The caller gets app_id separately from Modal's authenticated control plane."""
        base.lease(self.expires, base.REQUEST_TIMEOUT)
        _require(isinstance(app_id, str) and APP_ID.fullmatch(app_id)
                 and (self.app_id is None or self.app_id == app_id), "Unexpected Modal app identity")
        self._check_loaded()
        return _identity(self.spec, app_id, self.task_id, self.process_id)

    def _generate(self, app_id, request_id, payload, control):
        _check_payload(payload, request_id)
        _require(control in ("active", "disabled", "restored")
                 and (control == "active" or self.spec.format == "detached"), "Expected a valid LoRA control")
        identity = self.identity(app_id)
        admitted_ms = now_ms()
        prompt = self.tokenizer.apply_chat_template(
            payload["messages"], tokenize=True, add_generation_prompt=True,
        )
        _require(isinstance(prompt, list) and bool(prompt)
                 and all(type(token) is int and token >= 0 for token in prompt)
                 and len(prompt) + payload["max_tokens"] <= DECODING["max_model_len"],
                 "The serving prompt and generation reserve exceed the context window")
        lora = self.lora if control != "disabled" else None
        result = self.engine.generate(
            {"prompt_token_ids": prompt}, lora_request=lora, use_tqdm=False,
            sampling_params=self.sampling(
                seed=DECODING["seed"], max_tokens=payload["max_tokens"], temperature=payload["temperature"],
                frequency_penalty=DECODING["frequency_penalty"], top_p=DECODING["top_p"], n=DECODING["n"],
            ),
        )
        _require(len(result) == 1 and len(result[0].outputs) == 1, "Expected exactly one vLLM completion")
        runtime.verify_generation_adapter(self.spec, result[0], loaded_lora=self.lora, control=control)
        output = result[0].outputs[0]
        tokens = list(output.token_ids)
        _require(isinstance(output.text, str) and output.finish_reason in {"stop", "length"}
                 and 0 < len(tokens) <= DECODING["max_tokens"]
                 and all(type(token) is int and token >= 0 for token in tokens)
                 and (output.text.strip() or output.finish_reason == "length"), "Invalid vLLM completion")
        self._check_loaded()
        base.lease(self.expires, 0)
        ended_ms = now_ms()
        _require(admitted_ms < ended_ms <= self.expires * 1000, "The completion exceeds the serving lease")
        receipt = {
            "app_id": app_id, "task_id": self.task_id, "process_id": identity["process_id"],
            "runtime_sha256": self.spec.runtime_sha256, "request_id": request_id, "prompt_sha256": _hash(prompt),
            "seed": DECODING["seed"], "control": control,
            "lora_sha256": self.spec.active_adapter_sha256 if lora is not None else None,
            "lora_config_sha256": self.spec.active_adapter_config_sha256 if lora is not None else None,
            "output_tokens_sha256": _hash(tokens), "finish_reason": output.finish_reason,
            "admitted_ms": admitted_ms, "ended_ms": ended_ms,
        }
        return dict(text=output.text, prompt_tokens=len(prompt), generated_tokens=len(tokens),
                    request_sha256=_hash(payload), receipt=receipt)

    def answer(self, app_id, request_id, payload):
        return self._generate(app_id, request_id, payload, "active")

    def ablation(self, app_id, payloads):
        _require(self.spec.format == "detached" and isinstance(payloads, list) and 1 <= len(payloads) <= 16,
                 "Adapter ablation requires one to sixteen detached serving prompts")
        requests = [(str(uuid4()), payload, control)
                    for payload in payloads for control in ("active", "disabled", "restored")]
        for request_id, payload, _ in requests:
            _check_payload(payload, request_id)
        return [self._generate(app_id, request_id, payload, control)["receipt"]
                for request_id, payload, control in requests]


def _identity(spec, app_id, task_id, process_id):
    return dict(app_id=app_id, task_id=task_id, process_id=process_id,
                runtime_sha256=spec.runtime_sha256, arm=spec.arm, format=spec.format,
                model_revision=spec.base_revision, artifact_manifest_sha256=spec.artifact_manifest_sha256,
                model_files_sha256=spec.model_files_sha256, tokenizer_sha256=spec.tokenizer_sha256,
                decoding_sha256=spec.decoding_sha256, adapter_id=spec.adapter_weights_sha256,
                active_adapter_sha256=spec.active_adapter_sha256,
                active_adapter_config_sha256=spec.active_adapter_config_sha256)


def verify_identity(spec, observed, *, expected_app_id, expected_task_id=None):
    """Check the live worker receipt against the planned variant and provider scope."""
    _require(isinstance(expected_app_id, str) and APP_ID.fullmatch(expected_app_id)
             and isinstance(observed, dict), "Invalid serving worker identity")
    task_id = observed.get("task_id")
    process_id = observed.get("process_id")
    _require(isinstance(task_id, str) and base.TASK.fullmatch(task_id)
             and (expected_task_id is None or task_id == expected_task_id)
             and isinstance(process_id, str) and PROCESS_ID.fullmatch(process_id)
             and observed == _identity(spec, expected_app_id, task_id, process_id),
             "Invalid serving worker identity")
    return dict(observed)


def verify_reply(reply, *, expected, request_id, payload):
    """Admit one active completion against an independently expected worker identity."""
    _check_payload(payload, request_id)
    _require(isinstance(reply, dict) and reply.keys() == {
        "text", "prompt_tokens", "generated_tokens", "request_sha256", "receipt",
    } and isinstance(reply["text"], str) and reply["request_sha256"] == _hash(payload)
             and type(reply["prompt_tokens"]) is int and 0 < reply["prompt_tokens"] <= (
                 DECODING["max_model_len"] - DECODING["max_tokens"]
             ) and type(reply["generated_tokens"]) is int
             and 0 < reply["generated_tokens"] <= DECODING["max_tokens"], "Invalid serving response")
    row = reply["receipt"]
    _require(isinstance(row, dict) and row.keys() == runtime._FIELDS and row["request_id"] == request_id
             and all(row[name] == expected[name] for name in (*runtime._SCOPE, "runtime_sha256"))
             and row["control"] == "active" and type(row["seed"]) is int and row["seed"] == DECODING["seed"]
             and row["lora_sha256"] == expected["active_adapter_sha256"]
             and row["lora_config_sha256"] == expected["active_adapter_config_sha256"]
             and runtime._pin(row["prompt_sha256"]) and runtime._pin(row["output_tokens_sha256"])
             and type(row["admitted_ms"]) is int and type(row["ended_ms"]) is int
             and 0 < row["admitted_ms"] < row["ended_ms"] and row["finish_reason"] in ("stop", "length")
             and (reply["text"].strip() or row["finish_reason"] == "length"), "Unexpected serving worker receipt")
    return reply["text"], row["finish_reason"]


def _relative_mount(value):
    _require(isinstance(value, str) and len(value) <= 240, "Expected a bounded artifact path")
    path = PurePosixPath(value)
    _require(bool(path.parts) and str(path) == value and not path.is_absolute()
             and all(part not in {".", ".."} and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", part)
                     for part in path.parts), "Expected an artifact path inside the read-only mount")
    return path


def _mounted(value):
    relative = _relative_mount(value)
    path = Path(MOUNT)
    for part in relative.parts:
        path /= part
        _require(not path.is_symlink(), "The serving artifact path contains a symbolic link")
    return path


class _AdapterWorker:
    def start(self):
        spec = runtime.Variant(**json.loads(os.environ["VLA_SERVING_ADAPTER_SPEC"]))
        adapter = os.environ.get("VLA_SERVING_ADAPTER_DIR")
        self.inference = AdapterInference(
            spec, runtime_sha256=os.environ["VLA_SERVING_ADAPTER_RUNTIME"],
            model_path=_mounted(os.environ["VLA_SERVING_ADAPTER_MODEL"]),
            artifact_manifest=_mounted(os.environ["VLA_SERVING_ADAPTER_INVENTORY"]),
            expires=int(os.environ["VLA_SERVING_ADAPTER_EXPIRES"]),
            adapter_path=_mounted(adapter) if adapter else None,
        )

    def identity(self, app_id):
        return self.inference.identity(app_id)

    def generate(self, app_id, rpc_id, payload):
        return self.inference.answer(app_id, rpc_id, payload)

    def ablate_prompt(self, app_id, payload):
        # Use one prompt per RPC to leave sufficient room for the three completions.
        return self.inference.ablation(app_id, [payload])


def _modal_worker(modal):
    methods = _AdapterWorker
    return type("ServingAdapterWorker", (methods,), {
        "__module__": __name__,
        "start": modal.enter()(methods.start),
        "identity": modal.method()(methods.identity),
        "generate": modal.method()(methods.generate),
        "ablate_prompt": modal.method()(methods.ablate_prompt),
    })


try:
    import modal as _sdk
except ImportError:
    _sdk = None

ServingAdapterWorker = _modal_worker(_sdk) if _sdk is not None else None


def register(app, modal, *, spec, runtime_sha256, volume, volume_id,
             model_dir, artifact_manifest, expires, adapter_dir=None, scaledown_seconds=30):
    """Register an on-demand L4 worker. The caller authenticates the app, lease and budget."""
    from . import modal_stage as stage

    _require(modal is _sdk and version("modal") == "1.7.0"
             and (os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT")) == (stage.WORKSPACE, stage.ENVIRONMENT),
             "Expected the isolated serving-validation workspace and Modal SDK")
    _valid_variant(spec, runtime_sha256)
    _require(type(scaledown_seconds) is int and scaledown_seconds in SCALEDOWN_WINDOWS
             and isinstance(volume_id, str) and re.fullmatch(r"vo-[a-zA-Z0-9]{10,64}", volume_id)
             and isinstance(volume.name, str) and bool(volume.name)
             and volume.object_id == volume_id, "Unexpected private model volume or retention window")
    model, inventory = _relative_mount(model_dir), _relative_mount(artifact_manifest)
    _require(not inventory.is_relative_to(model)
             and (adapter_dir is not None) is (spec.format == "detached"), "Invalid model inventory or adapter mount")
    if adapter_dir is not None:
        adapter = _relative_mount(adapter_dir)
        _require(not adapter.is_relative_to(model) and not model.is_relative_to(adapter)
                 and not inventory.is_relative_to(adapter), "Overlapping serving artifact folders")
    _require(type(expires) is int and 0 < expires - time.time() <= stage.MAX_LEASE_SECONDS,
             "Expected a bounded staging lease")
    base.lease(expires, base.STARTUP_TIMEOUT + 3 * base.REQUEST_TIMEOUT)
    research = SOURCE.parent
    root = research.parents[2]
    training = root / "VietLawAssist_Cloud_V2/training/v3"
    image = (
        modal.Image.from_registry(spec.image).entrypoint([])
        .run_commands("set -e; if ! command -v python >/dev/null; then ln -s $(command -v python3) /usr/local/bin/python; fi")
        .env({"HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1",
              "PYTHONPATH": "/root", "TOKENIZERS_PARALLELISM": "false", "PYTHONDONTWRITEBYTECODE": "1"})
        .add_local_dir(training, "/root/VietLawAssist_Cloud_V2/training/v3", ignore=["__pycache__"])
    )
    for name in (SOURCE.name, "serve_adapter_runtime.py", "serve_inventory.py", "dev_adapter.py", "dev_worker.py",
                 "judge_schema.py"):
        image = image.add_local_file(research / name, "/root/research/v3/unified/" + name)
    env = dict(VLA_SERVING_ADAPTER_SPEC=base.canonical(asdict(spec)).decode(),
               VLA_SERVING_ADAPTER_RUNTIME=runtime_sha256, VLA_SERVING_ADAPTER_EXPIRES=str(expires),
               VLA_SERVING_ADAPTER_MODEL=model_dir, VLA_SERVING_ADAPTER_INVENTORY=artifact_manifest)
    if adapter_dir is not None:
        env["VLA_SERVING_ADAPTER_DIR"] = adapter_dir
    return app.cls(image=image, gpu="L4", cpu=2.0, memory=12288, serialized=False, include_source=False,
                   min_containers=0, max_containers=1, buffer_containers=0,
                   scaledown_window=scaledown_seconds, retries=0, timeout=3 * base.REQUEST_TIMEOUT,
                   startup_timeout=base.STARTUP_TIMEOUT, block_network=True,
                   volumes={MOUNT: volume.with_mount_options(read_only=True)}, env=env)(ServingAdapterWorker)


class PortalRelay:
    """Adapt verified RPC replies to the Portal stream and emit usage on request."""

    def __init__(self, worker, expected, *, on_verified=None):
        self.worker = worker
        self.expected = dict(expected)
        self.on_verified = on_verified
        self.generate = self.remote_gen = self

    async def aio(self, payload):
        _require(isinstance(payload, dict), "Expected a Portal payload")
        include_usage = payload.get("include_usage", False)
        _require(type(include_usage) is bool, "Expected a Boolean include_usage flag")
        request = {
            name: value for name, value in payload.items()
            if name not in {"stage_load_request_id", "include_usage"}
        }
        request_id = payload["stage_load_request_id"] if "stage_load_request_id" in payload else str(uuid4())
        _check_payload(request, request_id)
        reply = await self.worker.generate.remote.aio(self.expected["app_id"], request_id, request)
        text, finish = verify_reply(reply, expected=self.expected, request_id=request_id, payload=request)
        terminal = {"finish_reason": finish}
        if include_usage:
            terminal["usage"] = {
                "prompt_tokens": reply["prompt_tokens"],
                "completion_tokens": reply["generated_tokens"],
            }
        if self.on_verified is not None:
            self.on_verified(reply)
        if text:
            yield text
        yield terminal
