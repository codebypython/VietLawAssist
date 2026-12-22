"""Windows-native RunPod On-Demand vLLM Pod controller for VietLawAssist Cloud V2.

Usage (PowerShell):
  $env:RUNPOD_API_KEY = "<your-runpod-key>"
  python VietLawAssist_Cloud_V2/deploy/runpod_ctl.py create --gpu-preset 4090
  python VietLawAssist_Cloud_V2/deploy/runpod_ctl.py status
  python VietLawAssist_Cloud_V2/deploy/runpod_ctl.py terminate --pod-id <pod_id>
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from typing import Any, Dict, List, Optional

import httpx

RUNPOD_GRAPHQL_URL = "https://api.runpod.io/graphql"
PINNED_VLLM_IMAGE = "vllm/vllm-openai:v0.6.6.post1"
DEFAULT_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct-AWQ"

GPU_PRESETS: Dict[str, Dict[str, Any]] = {
    "4090": {
        "gpu_type_id": "NVIDIA GeForce RTX 4090",
        "fp8_capable": True,
        "marlin_capable": True,
    },
    "l4": {
        "gpu_type_id": "NVIDIA L4",
        "fp8_capable": True,
        "marlin_capable": True,
    },
    "3090": {
        "gpu_type_id": "NVIDIA GeForce RTX 3090",
        "fp8_capable": False,
        "marlin_capable": True,
    },
}

CREATE_POD_MUTATION = """
mutation CreateVllmPod($input: PodFindAndDeployOnDemandInput!) {
  podFindAndDeployOnDemand(input: $input) {
    id
    name
    desiredStatus
    imageName
    costPerHr
    machine {
      podHostId
    }
  }
}
""".strip()

STATUS_PODS_QUERY = """
query ListPods {
  myself {
    pods {
      id
      name
      desiredStatus
      imageName
      costPerHr
      runtime {
        uptimeInSeconds
        gpus {
          id
          gpuUtilPercent
          memoryUtilPercent
        }
      }
    }
  }
}
""".strip()

TERMINATE_POD_MUTATION = """
mutation TerminatePod($input: PodTerminateInput!) {
  podTerminate(input: $input)
}
""".strip()


def validate_create_options(
    *,
    gpu_preset: str,
    kv_cache_dtype: str,
    max_model_len: int,
    max_num_seqs: int,
    volume_gb: int,
    container_disk_gb: int,
) -> Dict[str, Any]:
    """Validate RunPod GPU preset and vLLM flags before sending API request."""
    key = gpu_preset.strip().lower()
    if key not in GPU_PRESETS:
        raise ValueError(f"Unsupported --gpu-preset '{gpu_preset}'. Choose from {sorted(GPU_PRESETS)}")
    preset = GPU_PRESETS[key]

    kv_mode = kv_cache_dtype.strip().lower()
    if kv_mode not in ("auto", "fp8"):
        raise ValueError(f"Unsupported --kv-cache-dtype '{kv_cache_dtype}'. Expected 'auto' or 'fp8'.")
    if kv_mode == "fp8" and not preset["fp8_capable"]:
        raise ValueError(
            f"--kv-cache-dtype fp8 is not supported on GPU preset '{key}' ({preset['gpu_type_id']}). "
            "Use '--kv-cache-dtype auto' on RTX 3090 or switch to '4090'/'l4'."
        )
    if max_model_len < 1024:
        raise ValueError(f"--max-model-len must be >= 1024, got {max_model_len}")
    if max_num_seqs < 1:
        raise ValueError(f"--max-num-seqs must be >= 1, got {max_num_seqs}")
    if volume_gb < 10 or container_disk_gb < 10:
        raise ValueError("volume_gb and container_disk_gb must be >= 10 GB")
    return preset


def build_vllm_docker_args(
    *,
    model: str,
    kv_cache_dtype: str,
    max_model_len: int,
    max_num_seqs: int,
    gpu_memory_utilization: float = 0.88,
) -> str:
    """Build vLLM command string for RunPod container dockerArgs."""
    args = [
        "--model",
        model,
        "--quantization",
        "awq_marlin",
        "--dtype",
        "half",
        "--enable-prefix-caching",
        "--max-model-len",
        str(max_model_len),
        "--max-num-seqs",
        str(max_num_seqs),
        "--gpu-memory-utilization",
        str(gpu_memory_utilization),
        "--kv-cache-dtype",
        kv_cache_dtype,
        "--host",
        "0.0.0.0",
        "--port",
        "8000",
    ]
    return " ".join(args)


def build_create_pod_payload(
    *,
    name: str,
    gpu_preset: str,
    cloud_type: str,
    model: str,
    kv_cache_dtype: str,
    max_model_len: int,
    max_num_seqs: int,
    volume_gb: int,
    container_disk_gb: int,
    vllm_api_key: str,
    hf_token: str = "",
    datacenter_id: str = "",
) -> Dict[str, Any]:
    """Construct GraphQL payload for RunPod podFindAndDeployOnDemand."""
    preset = validate_create_options(
        gpu_preset=gpu_preset,
        kv_cache_dtype=kv_cache_dtype,
        max_model_len=max_model_len,
        max_num_seqs=max_num_seqs,
        volume_gb=volume_gb,
        container_disk_gb=container_disk_gb,
    )
    docker_args = build_vllm_docker_args(
        model=model,
        kv_cache_dtype=kv_cache_dtype,
        max_model_len=max_model_len,
        max_num_seqs=max_num_seqs,
    )
    env_list = [{"key": "VLLM_API_KEY", "value": vllm_api_key}]
    if hf_token.strip():
        env_list.append({"key": "HUGGING_FACE_HUB_TOKEN", "value": hf_token.strip()})

    pod_input: Dict[str, Any] = {
        "name": name,
        "imageName": PINNED_VLLM_IMAGE,
        "gpuTypeId": preset["gpu_type_id"],
        "gpuCount": 1,
        "cloudType": cloud_type.upper(),
        "volumeInGb": volume_gb,
        "containerDiskInGb": container_disk_gb,
        "ports": "8000/http,22/tcp",
        "volumeMountPath": "/root/.cache/huggingface",
        "dockerArgs": docker_args,
        "env": env_list,
    }
    if datacenter_id.strip():
        pod_input["dataCenterId"] = datacenter_id.strip()

    return {
        "query": CREATE_POD_MUTATION,
        "variables": {"input": pod_input},
    }


def redact_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Return a deep-copied payload with secret env vars masked."""
    cloned = json.loads(json.dumps(payload))
    pod_input = cloned.get("variables", {}).get("input", {})
    for item in pod_input.get("env", []):
        if item.get("key") in ("VLLM_API_KEY", "HUGGING_FACE_HUB_TOKEN"):
            item["value"] = "***REDACTED***"
    return cloned


def execute_graphql(
    payload: Dict[str, Any],
    *,
    api_key: str,
    endpoint: str = RUNPOD_GRAPHQL_URL,
    transport: Optional[httpx.BaseTransport] = None,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Execute a RunPod GraphQL request with Bearer auth and fail-fast error checks."""
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise RuntimeError("RUNPOD_API_KEY environment variable is required.")

    kwargs: Dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        kwargs["transport"] = transport

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {clean_key}",
    }
    with httpx.Client(**kwargs) as client:
        resp = client.post(endpoint, headers=headers, json=payload)

    if resp.status_code >= 400:
        raise RuntimeError(f"RunPod HTTP {resp.status_code}: {resp.text[:400]}")

    body = resp.json()
    if body.get("errors"):
        raise RuntimeError(f"RunPod GraphQL error: {json.dumps(body['errors'], ensure_ascii=False)}")
    return body.get("data", {})


def format_proxy_base_url(pod_id: str, port: int = 8000) -> str:
    return f"https://{pod_id}-{port}.proxy.runpod.net/v1"


def main(
    argv: Optional[List[str]] = None,
    *,
    transport: Optional[httpx.BaseTransport] = None,
) -> int:
    parser = argparse.ArgumentParser(description="Manage RunPod vLLM Pods for VietLawAssist Cloud V2.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="Create an on-demand vLLM GPU Pod")
    p_create.add_argument("--name", default="vietlaw-cloud-v2-vllm")
    p_create.add_argument("--gpu-preset", default="4090", choices=sorted(GPU_PRESETS))
    p_create.add_argument("--cloud-type", default="ALL", choices=["ALL", "COMMUNITY", "SECURE"])
    p_create.add_argument("--datacenter-id", default="")
    p_create.add_argument("--model", default=os.getenv("VLLM_MODEL", DEFAULT_MODEL_ID))
    p_create.add_argument("--kv-cache-dtype", default="auto", choices=["auto", "fp8"])
    p_create.add_argument("--max-model-len", type=int, default=8192)
    p_create.add_argument("--max-num-seqs", type=int, default=12)
    p_create.add_argument("--volume-gb", type=int, default=30)
    p_create.add_argument("--container-disk-gb", type=int, default=25)
    p_create.add_argument("--dry-run", action="store_true")

    p_status = sub.add_parser("status", help="List RunPod Pods and runtime status")
    p_status.add_argument("--pod-id", default="")

    p_term = sub.add_parser("terminate", help="Terminate a RunPod Pod ($0.00/hr)")
    p_term.add_argument("--pod-id", required=True)
    p_term.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    runpod_key = os.getenv("RUNPOD_API_KEY", "").strip()

    if args.command == "create":
        vllm_key = os.getenv("VLLM_API_KEY", "").strip() or secrets.token_urlsafe(32)
        hf_token = os.getenv("HF_TOKEN", "").strip()
        payload = build_create_pod_payload(
            name=args.name,
            gpu_preset=args.gpu_preset,
            cloud_type=args.cloud_type,
            model=args.model,
            kv_cache_dtype=args.kv_cache_dtype,
            max_model_len=args.max_model_len,
            max_num_seqs=args.max_num_seqs,
            volume_gb=args.volume_gb,
            container_disk_gb=args.container_disk_gb,
            vllm_api_key=vllm_key,
            hf_token=hf_token,
            datacenter_id=args.datacenter_id,
        )
        if args.dry_run:
            print(json.dumps({"dry_run": True, "payload": redact_payload(payload)}, ensure_ascii=False, indent=2))
            return 0

        data = execute_graphql(payload, api_key=runpod_key, transport=transport)
        pod = data.get("podFindAndDeployOnDemand") or {}
        pod_id = pod.get("id", "")
        base_url = format_proxy_base_url(pod_id) if pod_id else ""
        result = {
            "pod": pod,
            "vllm_base_url": base_url,
            "powershell_env": {
                "VLLM_BASE_URL": f'$env:VLLM_BASE_URL = "{base_url}"',
                "VLLM_MODEL": f'$env:VLLM_MODEL = "{args.model}"',
                "VLLM_API_KEY": f'$env:VLLM_API_KEY = "{vllm_key}"',
                "terminate": f"python VietLawAssist_Cloud_V2/deploy/runpod_ctl.py terminate --pod-id {pod_id}",
            },
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.command == "status":
        data = execute_graphql({"query": STATUS_PODS_QUERY}, api_key=runpod_key, transport=transport)
        pods = (data.get("myself") or {}).get("pods") or []
        if args.pod_id:
            pods = [p for p in pods if p.get("id") == args.pod_id]
        print(json.dumps({"pods": pods}, ensure_ascii=False, indent=2))
        return 0

    if args.command == "terminate":
        payload = {"query": TERMINATE_POD_MUTATION, "variables": {"input": {"podId": args.pod_id}}}
        if args.dry_run:
            print(json.dumps({"dry_run": True, "payload": payload}, ensure_ascii=False, indent=2))
            return 0
        data = execute_graphql(payload, api_key=runpod_key, transport=transport)
        print(json.dumps({"terminated": True, "pod_id": args.pod_id, "data": data}, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        raise SystemExit(1)
