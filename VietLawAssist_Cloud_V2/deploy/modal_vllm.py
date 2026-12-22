"""Modal Serverless vLLM deployment for VietLawAssist Cloud V2.

Usage (PowerShell):
  1. Create Modal secret (once, never hardcode VLLM_API_KEY):
     modal secret create vietlaw-vllm-secret VLLM_API_KEY=<your-token>
     # For private HF repo, also add HF_TOKEN=<hf_xxx>
  2. Deploy to Modal (L4 in region='ap', scale-to-zero, persistent cache):
     modal deploy VietLawAssist_Cloud_V2/deploy/modal_vllm.py
  3. Defense mode (zero cold-start):
     $env:MODAL_MIN_CONTAINERS = "1"; $env:VLLM_ENFORCE_EAGER = "0"
     modal deploy VietLawAssist_Cloud_V2/deploy/modal_vllm.py
  4. Offline dry-run / config check (no modal package required):
     python VietLawAssist_Cloud_V2/deploy/modal_vllm.py --dry-run
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

PINNED_VLLM_IMAGE = "vllm/vllm-openai:v0.6.6.post1"
DEFAULT_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct-AWQ"
SUPPORTED_MODAL_REGIONS = (
    "ap",
    "ap-southeast",
    "jp",
    "ap-northeast",
    "ap-south",
    "kr",
    "au",
    "in",
    "us",
    "eu",
)
FP8_CAPABLE_GPUS = frozenset({"L4", "L40S", "H100", "H200", "B200"})
MARLIN_CAPABLE_GPUS = frozenset(
    {"L4", "A10", "A100", "A100-40GB", "A100-80GB", "L40S", "H100", "H200", "B200"}
)


@dataclass(frozen=True)
class ModalVllmConfig:
    """Configuration for Modal Serverless vLLM container."""

    model_id: str = DEFAULT_MODEL_ID
    served_model_name: str = DEFAULT_MODEL_ID
    gpu: str = "L4"
    region: str = "ap"
    quantization: str = "awq_marlin"
    kv_cache_dtype: str = "auto"
    max_model_len: int = 8192
    max_num_seqs: int = 12
    gpu_memory_utilization: float = 0.90
    enforce_eager: bool = True
    min_containers: int = 0
    scaledown_window: int = 300
    secret_name: str = "vietlaw-vllm-secret"
    app_name: str = "vietlaw-cloud-v2-vllm"
    hf_cache_volume: str = "vietlaw-hf-cache"
    vllm_cache_volume: str = "vietlaw-vllm-cache"

    @classmethod
    def from_env(cls) -> "ModalVllmConfig":
        model_id = os.getenv("VLLM_MODEL", DEFAULT_MODEL_ID).strip() or DEFAULT_MODEL_ID
        served = os.getenv("VLLM_SERVED_MODEL_NAME", model_id).strip() or model_id
        return cls(
            model_id=model_id,
            served_model_name=served,
            gpu=os.getenv("MODAL_GPU", "L4").strip().upper() or "L4",
            region=os.getenv("MODAL_REGION", "ap").strip().lower() or "ap",
            quantization=os.getenv("VLLM_QUANTIZATION", "awq_marlin").strip().lower() or "awq_marlin",
            kv_cache_dtype=os.getenv("VLLM_KV_CACHE_DTYPE", "auto").strip().lower() or "auto",
            max_model_len=int(os.getenv("VLLM_MAX_MODEL_LEN", "8192")),
            max_num_seqs=int(os.getenv("VLLM_MAX_NUM_SEQS", "12")),
            gpu_memory_utilization=float(os.getenv("VLLM_GPU_MEMORY_UTIL", "0.90")),
            enforce_eager=os.getenv("VLLM_ENFORCE_EAGER", "1").strip() == "1",
            min_containers=int(os.getenv("MODAL_MIN_CONTAINERS", "0")),
            scaledown_window=int(os.getenv("MODAL_SCALEDOWN_WINDOW", "300")),
            secret_name=os.getenv("MODAL_SECRET_NAME", "vietlaw-vllm-secret").strip() or "vietlaw-vllm-secret",
        )


def validate_modal_config(cfg: ModalVllmConfig) -> None:
    """Fail-fast validation for GPU architecture, region, and numeric bounds."""
    if not cfg.model_id.strip():
        raise ValueError("model_id must not be empty")
    if cfg.region not in SUPPORTED_MODAL_REGIONS:
        raise ValueError(
            f"Unsupported MODAL_REGION '{cfg.region}'. Expected one of {SUPPORTED_MODAL_REGIONS}"
        )
    gpu_upper = cfg.gpu.upper()
    if gpu_upper == "T4" and cfg.quantization == "awq_marlin":
        raise ValueError(
            "GPU 'T4' (Turing SM 7.5) does not support '--quantization awq_marlin'. "
            "Use L4/A10/A100 on Modal or llama-server Q5_K_M on Kaggle T4."
        )
    if cfg.quantization == "awq_marlin" and gpu_upper not in MARLIN_CAPABLE_GPUS:
        raise ValueError(
            f"GPU '{cfg.gpu}' is not validated for 'awq_marlin'. Supported: {sorted(MARLIN_CAPABLE_GPUS)}"
        )
    if cfg.kv_cache_dtype == "fp8" and gpu_upper not in FP8_CAPABLE_GPUS:
        raise ValueError(
            f"KV cache 'fp8' requires Ada/Hopper+ GPU ({sorted(FP8_CAPABLE_GPUS)}), got '{cfg.gpu}'"
        )
    if cfg.kv_cache_dtype not in ("auto", "fp8"):
        raise ValueError(f"Unsupported kv_cache_dtype '{cfg.kv_cache_dtype}'. Expected 'auto' or 'fp8'.")
    if cfg.max_model_len < 1024:
        raise ValueError(f"max_model_len must be >= 1024, got {cfg.max_model_len}")
    if cfg.max_num_seqs < 1:
        raise ValueError(f"max_num_seqs must be >= 1, got {cfg.max_num_seqs}")
    if not (0.5 <= cfg.gpu_memory_utilization <= 0.98):
        raise ValueError(
            f"gpu_memory_utilization must be between 0.50 and 0.98, got {cfg.gpu_memory_utilization}"
        )
    if cfg.min_containers < 0:
        raise ValueError(f"min_containers must be >= 0, got {cfg.min_containers}")
    if cfg.scaledown_window < 30:
        raise ValueError(f"scaledown_window must be >= 30 seconds, got {cfg.scaledown_window}")


def build_vllm_serve_command(
    cfg: ModalVllmConfig,
    *,
    api_key: str,
    port: int = 8000,
) -> List[str]:
    """Build vLLM OpenAI server command with mandatory API key and prefix caching."""
    validate_modal_config(cfg)
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise ValueError(
            "VLLM_API_KEY is required for public Modal endpoints. "
            "Set it in Modal Secret 'vietlaw-vllm-secret' (never leave public vLLM unauthenticated)."
        )

    cmd = [
        "vllm",
        "serve",
        cfg.model_id,
        "--served-model-name",
        cfg.served_model_name,
        "--quantization",
        cfg.quantization,
        "--dtype",
        "half",
        "--enable-prefix-caching",
        "--max-model-len",
        str(cfg.max_model_len),
        "--max-num-seqs",
        str(cfg.max_num_seqs),
        "--gpu-memory-utilization",
        str(cfg.gpu_memory_utilization),
        "--kv-cache-dtype",
        cfg.kv_cache_dtype,
        "--api-key",
        clean_key,
        "--host",
        "0.0.0.0",
        "--port",
        str(port),
    ]
    if cfg.enforce_eager:
        cmd.append("--enforce-eager")
    return cmd


def describe_deployment(cfg: ModalVllmConfig) -> Dict[str, Any]:
    """Return safe, secret-free deployment summary for dry-run inspection."""
    validate_modal_config(cfg)
    sample_cmd = build_vllm_serve_command(cfg, api_key="***REDACTED***", port=8000)
    return {
        "pinned_image": PINNED_VLLM_IMAGE,
        "config": asdict(cfg),
        "vllm_command": sample_cmd,
        "modal_installed": _MODAL_AVAILABLE,
        "powershell_commands": {
            "create_secret": f"modal secret create {cfg.secret_name} VLLM_API_KEY=<your-strong-key>",
            "deploy": "modal deploy VietLawAssist_Cloud_V2/deploy/modal_vllm.py",
        },
    }


try:
    import modal  # type: ignore[import-not-found]

    _MODAL_AVAILABLE = True
except ImportError:
    modal = None  # type: ignore[assignment]
    _MODAL_AVAILABLE = False


if _MODAL_AVAILABLE:
    _CFG = ModalVllmConfig.from_env()
    validate_modal_config(_CFG)

    app = modal.App(_CFG.app_name)
    _image = modal.Image.from_registry(PINNED_VLLM_IMAGE, add_python="3.11").env(
        {"HF_HUB_ENABLE_HF_TRANSFER": "1"}
    )
    _hf_vol = modal.Volume.from_name(_CFG.hf_cache_volume, create_if_missing=True)
    _vllm_vol = modal.Volume.from_name(_CFG.vllm_cache_volume, create_if_missing=True)
    _secret = modal.Secret.from_name(_CFG.secret_name)

    @app.function(
        image=_image,
        gpu=_CFG.gpu,
        region=_CFG.region,
        volumes={
            "/root/.cache/huggingface": _hf_vol,
            "/root/.cache/vllm": _vllm_vol,
        },
        secrets=[_secret],
        min_containers=_CFG.min_containers,
        scaledown_window=_CFG.scaledown_window,
        timeout=600,
    )
    @modal.concurrent(max_inputs=16)
    @modal.web_server(port=8000, startup_timeout=600)
    def serve_vllm() -> None:
        api_key = os.environ.get("VLLM_API_KEY", "").strip()
        cmd = build_vllm_serve_command(_CFG, api_key=api_key, port=8000)
        subprocess.Popen(cmd)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect or validate Modal Serverless vLLM config.")
    parser.add_argument("--dry-run", "--print-config", action="store_true", dest="dry_run")
    args = parser.parse_args(argv)

    cfg = ModalVllmConfig.from_env()
    summary = describe_deployment(cfg)
    if args.dry_run or not _MODAL_AVAILABLE:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(
        "[INFO] Run 'modal deploy VietLawAssist_Cloud_V2/deploy/modal_vllm.py' to deploy.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
