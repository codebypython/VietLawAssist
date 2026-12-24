"""Offline LoRA merge + AWQ 4-bit quantization & vLLM verification for dpo_m4.

Runs on `vietlawassist-research` (A10G for merge+quantize, L4 for vLLM verify):
  modal --profile vietlawassist-research run VietLawAssist_Cloud_V2/deploy/modal_merge_awq_m4.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List

import modal

APP_NAME = "vietlaw-m4-awq"
VOL_NAME = "vietlaw-v32-vol"
BASE_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"
LORA_PATH = "/vol/checkpoints/sft_m4_v2"
AWQ_OUT_PATH = "/vol/checkpoints/dpo_m4_awq"
CALIB_DATA_PATH = "/vol/data/m4/sft_m4_v2_polish.jsonl"

FALLBACK_CALIB_TEXTS = [
    "Câu hỏi: Nhận định sau đúng hay sai? Pháp luật chỉ bảo vệ lợi ích của giai cấp thống trị. Trả lời: Sai. Pháp luật vừa mang tính giai cấp, vừa mang tính xã hội.",
    "Câu hỏi: Phân tích cấu thành vi phạm pháp luật khi A cố ý điều khiển xe mô tô vượt đèn đỏ gây tai nạn giao thông. Trả lời: Phần 1: Xác định VPPL. Phần 2: Cấu thành gồm mặt khách quan, chủ quan (lý trí và ý chí), chủ thể, khách thể.",
    "Câu hỏi: Ông A chết để lại di sản 900 triệu đồng, có vợ B, con thành niên C và con chưa thành niên D. Di chúc cho E toàn bộ tài sản. Chia thừa kế theo Điều 644 BLDS 2015.",
    "Câu hỏi: Người đủ 14 tuổi đến dưới 16 tuổi phải chịu trách nhiệm hình sự về những tội phạm nào theo Điều 12 Bộ luật Hình sự 2015?",
    "Câu hỏi: Xác định ba bộ phận của quy phạm pháp luật (giả định, quy định, chế tài) trong Khoản 1 Điều 123 Bộ luật Hình sự 2015.",
    "Câu hỏi: Quan hệ pháp luật dân sự là gì? Phân tích chủ thể, khách thể và nội dung của quan hệ pháp luật thừa kế.",
]

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

quant_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install(
        "torch==2.5.1",
        "transformers==4.47.1",
        "peft==0.14.0",
        "accelerate==1.2.1",
        "autoawq==0.2.7.post3",
        "safetensors",
        "sentencepiece",
    )
    .env({
        "HF_HOME": "/vol/hf_cache",
        "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
)

vllm_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install(
        "vllm==0.6.6.post1",
        "transformers==4.47.1",
        "httpx",
    )
    .env({
        "HF_HOME": "/vol/hf_cache",
        "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
)


def _load_calib_texts(limit: int = 64) -> List[str]:
    texts: List[str] = []
    p = Path(CALIB_DATA_PATH)
    if p.exists():
        with p.open("r", encoding="utf-8") as f:
            for line in f:
                if len(texts) >= limit:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                msgs = row.get("messages") or []
                joined = "\n".join(
                    f"{m.get('role', 'user')}: {str(m.get('content', ''))[:600]}"
                    for m in msgs
                    if isinstance(m, dict) and m.get("content")
                )
                if joined.strip():
                    texts.append(joined[:1400])
    while len(texts) < min(limit, 32):
        texts.extend(FALLBACK_CALIB_TEXTS)
    return texts[:limit]


@app.function(
    image=quant_image,
    gpu="A10G",
    timeout=3600,
    volumes={"/vol": vol},
)
def merge_and_quantize_awq(force: bool = False) -> Dict[str, Any]:
    import torch
    from awq import AutoAWQForCausalLM
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    out_dir = Path(AWQ_OUT_PATH)
    if (out_dir / "config.json").exists() and not force:
        files = [f.name for f in out_dir.iterdir()]
        return {"status": "already_exists", "path": AWQ_OUT_PATH, "files": files}

    if not Path(LORA_PATH, "adapter_config.json").exists():
        raise FileNotFoundError(f"Missing LoRA adapter at {LORA_PATH}")

    t0 = time.time()
    tmp_merged = Path("/tmp/dpo_m4_merged_fp16")
    if tmp_merged.exists():
        shutil.rmtree(tmp_merged)
    tmp_merged.mkdir(parents=True, exist_ok=True)

    print("[1/3] Loading base Qwen2.5-7B-Instruct & merging dpo_m4 LoRA...", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    base_model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        torch_dtype=torch.float16,
        device_map="auto",
        trust_remote_code=True,
    )
    merged = PeftModel.from_pretrained(base_model, LORA_PATH)
    merged = merged.merge_and_unload()
    merged.save_pretrained(str(tmp_merged), safe_serialization=True)
    tokenizer.save_pretrained(str(tmp_merged))
    del merged, base_model
    torch.cuda.empty_cache()

    print("[2/3] Running AutoAWQ 4-bit quantization (w_bit=4, q_group_size=128, GEMM)...", flush=True)
    calib_texts = _load_calib_texts(limit=64)
    awq_model = AutoAWQForCausalLM.from_pretrained(str(tmp_merged), safetensors=True, device_map="auto")
    quant_config = {"zero_point": True, "q_group_size": 128, "w_bit": 4, "version": "GEMM"}
    awq_model.quantize(tokenizer, quant_config=quant_config, calib_data=calib_texts)

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    awq_model.save_quantized(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))
    shutil.rmtree(tmp_merged, ignore_errors=True)
    vol.commit()

    files = sorted(f.name for f in out_dir.iterdir())
    total_mb = round(sum(f.stat().st_size for f in out_dir.iterdir() if f.is_file()) / (1024 * 1024), 1)
    print(f"[3/3] AWQ M4 saved to {AWQ_OUT_PATH} ({total_mb} MB) in {round(time.time()-t0, 1)}s", flush=True)
    return {"status": "quantized", "path": AWQ_OUT_PATH, "total_mb": total_mb, "files": files, "elapsed_sec": round(time.time() - t0, 1)}


@app.function(
    image=vllm_image,
    gpu="L4",
    timeout=600,
    volumes={"/vol": vol},
)
def verify_awq_vllm() -> Dict[str, Any]:
    import httpx

    cmd = [
        "python3", "-m", "vllm.entrypoints.openai.api_server",
        "--model", AWQ_OUT_PATH,
        "--served-model-name", "vietlaw-dpo-m4",
        "--host", "127.0.0.1",
        "--port", "8042",
        "--quantization", "awq_marlin",
        "--dtype", "half",
        "--max-model-len", "8192",
        "--max-num-seqs", "8",
        "--gpu-memory-utilization", "0.72",
        "--enable-prefix-caching",
        "--enforce-eager",
        "--disable-log-requests",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        deadline = time.time() + 180
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"vLLM AWQ exited with code {proc.returncode}")
            try:
                if httpx.get("http://127.0.0.1:8042/health", timeout=2.0).status_code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(1.5)
        if not ready:
            raise RuntimeError("vLLM AWQ health check timed out")

        t0 = time.time()
        resp = httpx.post(
            "http://127.0.0.1:8042/v1/chat/completions",
            json={
                "model": "vietlaw-dpo-m4",
                "messages": [
                    {"role": "system", "content": "Bạn là trợ lý pháp luật đại cương Việt Nam. Trả lời ngắn gọn, chính xác."},
                    {"role": "user", "content": "Đúng hay sai? Mọi giao dịch dân sự bằng lời nói đều vô hiệu."},
                ],
                "temperature": 0.05,
                "max_tokens": 300,
            },
            timeout=60.0,
        )
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        return {"ok": True, "latency_sec": round(time.time() - t0, 2), "sample_output": text[:300]}
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


@app.local_entrypoint()
def main(force: bool = False):
    print(json.dumps(merge_and_quantize_awq.remote(force=force), indent=2, ensure_ascii=False))
    print(json.dumps(verify_awq_vllm.remote(), indent=2, ensure_ascii=False))
