"""Pinned Modal L4 research worker for the D80 ablations."""

from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import sys
import time
from uuid import UUID

REPOSITORY = "Qwen/Qwen2.5-7B-Instruct"
REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
IMAGE = "vllm/vllm-openai@sha256:8672d9356d4f4474695fd69ef56531d9e482517da3b31feb9c975689332a4fb0"
INVENTORY_CONTENT_SHA256 = "ab25f2e9a81e8ac9e7a6e99a148ad085783035fc3ab94ca6f900f0ee6973e003"
BASE = PurePosixPath("/opt/vietlaw/d80-qwen")
CONTROL = PurePosixPath("/opt/vietlaw/d80-control")
ADAPTER = PurePosixPath("/opt/vietlaw/d80-lora")
INDEX = "model.safetensors.index.json"
SHARDS = tuple(f"model-{i:05d}-of-00004.safetensors" for i in range(1, 5))
TOKENIZER = ("merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json")
BASE_FILES = ("config.json", "generation_config.json", INDEX, *SHARDS, *TOKENIZER)
ADAPTER_FILES = ("adapter_config.json", "adapter_model.safetensors")
TARGETS = {"q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"}
PIN = re.compile(r"[0-9a-f]{64}")
TASK = re.compile(r"ta-[a-zA-Z0-9]{10,64}")
SEEDS = {3407, 3408, 3409}
WORKSPACE = "vietlawassist-research"
ENVIRONMENT = "vla-v3-research"
PRECISION = "bf16"
MAX_WINDOW = 8192
MAX_OUTPUT = 2048
MAX_LEASE = 7200
CPU_CORES = 2
MEMORY_MIB = 12288
STARTUP_TIMEOUT = 360
REQUEST_TIMEOUT = 150
DECODING = {"temperature": .05, "top_p": 1.0, "frequency_penalty": .15, "n": 1}
VERSIONS = {"vllm": "0.6.6.post1", "torch": "2.5.1", "transformers": "4.47.1",
            "tokenizers": "0.21.0", "safetensors": "0.4.5"}


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf8")


def digest(blob: bytes) -> str:
    return sha256(blob).hexdigest()


def file_pin(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Missing or linked model artifact {path.name}")
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def read_inventory(path, pin):
    if not PIN.fullmatch(pin) or path.stat().st_size > 100_000:
        raise ValueError("Invalid base inventory pin")
    blob = path.read_bytes()
    if digest(blob) != pin:
        raise ValueError("Base inventory differs from the pinned bytes")
    data = json.loads(blob)
    if digest(canonical(data)) != INVENTORY_CONTENT_SHA256:
        raise ValueError("Base inventory content differs from the registered artifact list")
    if (set(data) != {"repository", "revision", "files"}
            or (data["repository"], data["revision"]) != (REPOSITORY, REVISION)
            or set(data["files"]) != set(BASE_FILES)):
        raise ValueError("Base inventory differs from the registered revision")
    for entry in data["files"].values():
        if (set(entry) != {"size", "sha256"} or type(entry["size"]) is not int or entry["size"] < 1
                or not PIN.fullmatch(entry["sha256"])):
            raise ValueError("Invalid base inventory entry")
    return data


def verify_model(root, inventory):
    if (root.is_symlink() or not root.is_dir()
            or {p.name for p in root.iterdir() if p.name != ".cache"} != set(BASE_FILES)):
        raise ValueError("Base inventory differs from the downloaded artifacts")
    for name, expected in inventory["files"].items():
        path = root / name
        if path.stat().st_size != expected["size"] or file_pin(path) != expected["sha256"]:
            raise ValueError(f"Unexpected model artifact {name}")
    index = json.loads((root / INDEX).read_bytes())
    if set(index["weight_map"].values()) != set(SHARDS):
        raise ValueError("Unexpected model shard index")
    files = inventory["files"]
    return {
        "base_weights_sha256": digest(canonical({name: files[name] for name in BASE_FILES if name not in TOKENIZER})),
        "tokenizer_sha256": digest(canonical({name: files[name] for name in TOKENIZER})),
    }


def verify_adapter(root, weights_sha256, config_sha256):
    if root.is_symlink() or any(not PIN.fullmatch(pin) for pin in (weights_sha256, config_sha256)):
        raise ValueError("Invalid adapter artifact pin or directory")
    cfg, weights = (root / name for name in ADAPTER_FILES)
    if any(not path.is_file() or path.is_symlink() for path in (cfg, weights)):
        raise ValueError("Missing or linked adapter artifact")
    if cfg.stat().st_size > 100_000 or not 0 < weights.stat().st_size < 512 * 1024**2:
        raise ValueError("Unexpected adapter artifact size")
    checked = {path.name: file_pin(path) for path in (cfg, weights)}
    if (checked[cfg.name], checked[weights.name]) != (config_sha256, weights_sha256):
        raise ValueError("Unexpected adapter bytes")
    data = json.loads(cfg.read_bytes())
    rank = data.get("r")
    if (
        (data.get("base_model_name_or_path"), data.get("revision")) != (REPOSITORY, REVISION)
        or (data.get("peft_type"), data.get("task_type"), data.get("bias")) != ("LORA", "CAUSAL_LM", "none")
        or data.get("inference_mode") is not True or type(rank) is not int or rank not in {8, 16}
        or data.get("lora_alpha") != 2 * rank or set(data.get("target_modules", ())) != TARGETS
        or any(data.get(key) for key in (
            "use_dora", "use_rslora", "lora_bias", "modules_to_save", "rank_pattern", "alpha_pattern"
        ))
    ):
        raise ValueError("Unexpected adapter recipe or base revision")
    return checked


def validate_request(request_id, attempt, messages, max_tokens, seed):
    if not isinstance(request_id, str):
        raise ValueError("Expected a canonical request UUID")
    try:
        value = UUID(request_id)
    except ValueError:
        raise ValueError("Expected a canonical request UUID") from None
    if value.version != 4 or str(value) != request_id:
        raise ValueError("Expected a canonical request UUID")
    if (type(attempt) is not int or attempt not in {1, 2}
            or type(max_tokens) is not int or not 1 <= max_tokens <= MAX_OUTPUT
            or type(seed) is not int or seed not in SEEDS):
        raise ValueError("Attempt, output budget or seed falls outside D80 policy")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 64:
        raise ValueError("Invalid chat messages")
    for entry in messages:
        if (not isinstance(entry, dict) or set(entry) != {"role", "content"}
                or entry["role"] not in ("system", "user", "assistant")
                or not isinstance(entry["content"], str) or not entry["content"].strip()):
            raise ValueError("Invalid chat message")
    if messages[-1]["role"] != "user" or sum(len(m["content"]) for m in messages) > 120_000:
        raise ValueError("Invalid chat prompt")


def lease(expires, required):
    if type(expires) is not int or not required <= expires - time.time() <= MAX_LEASE:
        raise RuntimeError("D80 research lease cannot cover the operation")


def source_pin():
    return digest(Path(__file__).read_bytes().replace(b"\r\n", b"\n"))


def download_command():
    program = (
        "from huggingface_hub import snapshot_download; "
        f"snapshot_download(repo_id={REPOSITORY!r}, revision={REVISION!r}, local_dir={str(BASE)!r}, "
        f"token=False, allow_patterns={BASE_FILES!r})"
    )
    return "HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1 python3 -c " + shlex.quote(program)


class _ResearchWorker:
    def start(self):
        self.expires = int(os.environ["VLA_D80_EXPIRES"])
        lease(self.expires, STARTUP_TIMEOUT)
        lock = read_inventory(Path(CONTROL / "inventory.json"), os.environ["VLA_D80_INVENTORY"])
        pins = verify_model(Path(BASE), lock)
        weights_sha256 = os.environ.get("VLA_D80_ADAPTER_WEIGHTS")
        config_sha256 = os.environ.get("VLA_D80_ADAPTER_CONFIG")
        if bool(weights_sha256) != bool(config_sha256):
            raise RuntimeError("Incomplete adapter identity")
        if weights_sha256:
            verify_adapter(Path(ADAPTER), weights_sha256, config_sha256)
        if not TASK.fullmatch(os.getenv("MODAL_TASK_ID", "")):
            raise RuntimeError("Missing Modal worker identity")
        if sys.version_info[:2] != (3, 12) or {k: version(k) for k in VERSIONS} != VERSIONS:
            raise RuntimeError("Unexpected research image runtime")
        if os.environ.get("VLA_D80_SOURCE") != source_pin():
            raise RuntimeError("Unexpected research worker code")

        import torch
        from vllm import LLM, SamplingParams
        from vllm.lora.request import LoRARequest

        if (torch.cuda.device_count() != 1 or torch.cuda.get_device_name(0) != "NVIDIA L4"
                or not torch.cuda.is_bf16_supported()):
            raise RuntimeError("Expected one NVIDIA L4 with BF16")
        engine_config = {
            "dtype": "bfloat16", "max_model_len": MAX_WINDOW, "max_num_seqs": 1,
            "gpu_memory_utilization": .90, "enforce_eager": True, "enable_lora": True,
            "max_loras": 1, "max_lora_rank": 16, "max_cpu_loras": 1,
            "lora_dtype": "bfloat16", "disable_log_stats": True,
            "load_format": "safetensors", "generation_config": None,
            "trust_remote_code": False, "swap_space": 0,
        }
        self.model = LLM(model=str(BASE), tokenizer=str(BASE), **engine_config)
        if self.model.llm_engine.model_config.dtype != torch.bfloat16:
            raise RuntimeError("Loaded model dtype differs from BF16")
        self.tokenizer = self.model.get_tokenizer()
        self.sampling = SamplingParams
        self.lora = LoRARequest("d80_" + weights_sha256[:16], 1, str(ADAPTER)) if weights_sha256 else None
        if self.lora is not None and not self.model.llm_engine.add_lora(self.lora):
            raise RuntimeError("Unable to load pinned adapter")
        self.verify_loaded_adapter()
        lease(self.expires, REQUEST_TIMEOUT)
        self.receipt = {
            **pins, "observed_revision": lock["revision"], "observed_adapter_sha256": weights_sha256 or None,
            "observed_adapter_config_sha256": config_sha256 or None, "precision": PRECISION,
            "worker_container_id": os.environ["MODAL_TASK_ID"],
            "software_sha256": digest(canonical({
                "image": IMAGE, "versions": VERSIONS, "python": sys.version.split()[0],
                "engine": engine_config, "source": source_pin(),
            })),
            "decoding_sha256": digest(canonical({"sampling": DECODING, "max_output": MAX_OUTPUT})),
        }

    def verify_loaded_adapter(self):
        requested = {self.lora.lora_int_id} if self.lora is not None else set()
        if self.model.llm_engine.list_loras() != requested:
            raise RuntimeError("Active adapter differs from the pinned worker identity")

    def runtime_identity(self):
        lease(self.expires, REQUEST_TIMEOUT)
        self.verify_loaded_adapter()
        return dict(self.receipt)

    def answer(self, request_id, attempt, messages, max_tokens, seed):
        validate_request(request_id, attempt, messages, max_tokens, seed)
        identity = self.runtime_identity()
        prompt = self.tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True)
        if not prompt or len(prompt) + max_tokens > MAX_WINDOW:
            raise ValueError("The chat template and reserved generation exceed the context window")
        outputs = self.model.generate(
            {"prompt_token_ids": prompt}, sampling_params=self.sampling(seed=seed, max_tokens=max_tokens, **DECODING),
            use_tqdm=False, lora_request=self.lora,
        )
        if (len(outputs) != 1 or not outputs[0].finished or len(outputs[0].outputs) != 1
                or outputs[0].outputs[0].finish_reason not in ("stop", "length", "abort")):
            raise RuntimeError("vLLM did not return exactly one completed request")
        selected = outputs[0].lora_request
        if (self.lora is None and selected is not None) or (
            self.lora is not None and (selected is None or selected.lora_int_id != self.lora.lora_int_id)
        ):
            raise RuntimeError("vLLM output adapter differs from the request")
        finish = outputs[0].outputs[0]
        self.verify_loaded_adapter()
        lease(self.expires, 0)
        return {
            **identity, "request_id": request_id, "attempt": attempt, "text": finish.text,
            "finish_reason": finish.finish_reason, "prompt_tokens": len(prompt),
            "generated_tokens": len(finish.token_ids), "seed": seed,
        }


try:
    import modal as _modal
except ImportError:
    _modal = None


if _modal is not None:
    class ResearchWorker(_ResearchWorker):
        @_modal.enter()
        def initialize(self):
            self.start()

        @_modal.method()
        def identity(self):
            return self.runtime_identity()

        @_modal.method()
        def generate(self, request_id, attempt, messages, max_tokens, seed):
            return self.answer(request_id, attempt, messages, max_tokens, seed)


def register(app, modal, *, inventory_path: Path, inventory_sha256: str, expires: int,
             adapter_dir: Path | None = None, adapter_sha256: str | None = None,
             adapter_config_sha256: str | None = None, limit_worker_resources: bool = False):
    """Register an on-demand private class. The launcher owns the workspace, budget and app scope."""
    if (modal is not _modal or version("modal") != "1.7.0"
            or (os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT")) != (WORKSPACE, ENVIRONMENT)):
        raise ValueError("Expected the isolated D80 Modal workspace and SDK")
    lease(expires, STARTUP_TIMEOUT + REQUEST_TIMEOUT)
    read_inventory(inventory_path, inventory_sha256)
    if any((adapter_dir, adapter_sha256, adapter_config_sha256)) and not all(
        (adapter_dir, adapter_sha256, adapter_config_sha256)
    ):
        raise ValueError("Adapter requires a directory and SHA-256 for both registered artifacts")
    if adapter_dir is not None:
        verify_adapter(adapter_dir, adapter_sha256, adapter_config_sha256)
    image = (
        modal.Image.from_registry(IMAGE).entrypoint([])
        .run_commands(download_command())
        .run_commands("set -e; if ! command -v python >/dev/null; then ln -s $(command -v python3) /usr/local/bin/python; fi")
        .env({"HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1",
              "PYTHONPATH": "/root", "TOKENIZERS_PARALLELISM": "false"})
        .add_local_file(Path(__file__), "/root/research/v3/unified/dev_worker.py")
        .add_local_file(inventory_path, str(CONTROL / "inventory.json"))
    )
    env = {"VLA_D80_EXPIRES": str(expires), "VLA_D80_INVENTORY": inventory_sha256,
           "VLA_D80_SOURCE": source_pin()}
    if adapter_dir is not None:
        for name in ADAPTER_FILES:
            image = image.add_local_file(adapter_dir / name, str(ADAPTER / name))
        env.update(VLA_D80_ADAPTER_WEIGHTS=adapter_sha256, VLA_D80_ADAPTER_CONFIG=adapter_config_sha256)
    cpu = (CPU_CORES, CPU_CORES) if limit_worker_resources else CPU_CORES
    memory = (MEMORY_MIB, MEMORY_MIB) if limit_worker_resources else MEMORY_MIB
    return app.cls(
        image=image, gpu="L4", cpu=cpu, memory=memory, min_containers=0, max_containers=1,
        buffer_containers=0, retries=0, scaledown_window=30, timeout=REQUEST_TIMEOUT,
        startup_timeout=STARTUP_TIMEOUT, block_network=True, include_source=False,
        serialized=False, env=env,
    )(ResearchWorker)
