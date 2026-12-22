"""Offline LoRA merge + AWQ 4-bit quantization & vLLM verification for dpo_m3.

Runs on `vietlawassist-research` (A10G for merge+quantize, L4 for vLLM verify):
  modal --profile vietlawassist-research run VietLawAssist_Cloud_V2/deploy/modal_merge_awq_m3.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List

import modal

APP_NAME = "vietlaw-m3-awq"
VOL_NAME = "vietlaw-v32-vol"
BASE_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"
LORA_PATH = "/vol/checkpoints/dpo_m3"
AWQ_OUT_PATH = "/vol/checkpoints/dpo_m3_awq"
CALIB_DATA_PATH = "/vol/data/sft_m3_train.jsonl"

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
    tmp_merged = Path("/tmp/dpo_m3_merged_fp16")
    if tmp_merged.exists():
        shutil.rmtree(tmp_merged)
    tmp_merged.mkdir(parents=True, exist_ok=True)

    print(f"[1/4] Loading base model {BASE_MODEL_ID} in fp16...")
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    base_model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        torch_dtype=torch.float16,
        device_map="auto",
        trust_remote_code=True,
    )
    print(f"[2/4] Merging LoRA adapter {LORA_PATH}...")
    peft_model = PeftModel.from_pretrained(base_model, LORA_PATH)
    merged_model = peft_model.merge_and_unload()
    merged_model.save_pretrained(str(tmp_merged), safe_serialization=True)
    tokenizer.save_pretrained(str(tmp_merged))
    del peft_model, merged_model, base_model
    torch.cuda.empty_cache()

    print("[3/4] Quantizing merged model to AWQ 4-bit (GEMM, w_bit=4, q_group_size=128)...")
    calib_texts = _load_calib_texts(limit=64)
    awq_model = AutoAWQForCausalLM.from_pretrained(
        str(tmp_merged),
        safetensors=True,
        device_map="auto",
    )
    quant_config = {
        "zero_point": True,
        "q_group_size": 128,
        "w_bit": 4,
        "version": "GEMM",
    }
    awq_model.quantize(
        tokenizer,
        quant_config=quant_config,
        calib_data=calib_texts,
        n_parallel_calib_samples=8,
        max_calib_seq_len=1024,
    )

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    awq_model.save_quantized(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))

    print("[4/4] Cleaning temporary FP16 weights & committing Volume...")
    shutil.rmtree(tmp_merged, ignore_errors=True)
    vol.commit()

    total_bytes = sum(f.stat().st_size for f in out_dir.rglob("*") if f.is_file())
    return {
        "status": "quantized",
        "path": AWQ_OUT_PATH,
        "elapsed_s": round(time.time() - t0, 2),
        "size_gb": round(total_bytes / (1024 ** 3), 3),
        "calib_samples": len(calib_texts),
    }


@app.function(
    image=vllm_image,
    gpu="L4",
    timeout=600,
    volumes={"/vol": vol},
)
def verify_awq_vllm() -> Dict[str, Any]:
    import httpx

    if not Path(AWQ_OUT_PATH, "config.json").exists():
        raise FileNotFoundError(f"Missing AWQ model at {AWQ_OUT_PATH}")

    t_start = time.time()
    cmd = [
        "python3", "-m", "vllm.entrypoints.openai.api_server",
        "--model", AWQ_OUT_PATH,
        "--served-model-name", "vietlaw-dpo-m3",
        "--host", "127.0.0.1",
        "--port", "8041",
        "--quantization", "awq_marlin",
        "--dtype", "half",
        "--max-model-len", "8192",
        "--max-num-seqs", "12",
        "--gpu-memory-utilization", "0.90",
        "--enable-prefix-caching",
        "--enforce-eager",
        "--disable-log-requests",
        "--disable-log-stats",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.time() + 240
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                raise RuntimeError(f"vLLM exited early ({proc.returncode}): {out[-1500:]}")
            try:
                r = httpx.get("http://127.0.0.1:8041/health", timeout=2.0)
                if r.status_code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(1.0)
        if not ready:
            raise RuntimeError("vLLM AWQ server timed out")

        startup_s = round(time.time() - t_start, 2)
        prompts = [
            ("TRUE_FALSE", "Nhận định sau đúng hay sai: Pháp luật chỉ bảo vệ lợi ích của giai cấp thống trị. Giải thích ngắn gọn."),
            ("VPPL_ELEMENTS", "Phân tích ngắn gọn 4 yếu tố cấu thành vi phạm pháp luật khi A cố ý vượt đèn đỏ gây tai nạn."),
            ("CIVIL_INHERIT", "Ông A mất không di chúc, để lại 600 triệu đồng cho vợ B và 2 con C, D. Mỗi người hưởng bao nhiêu?"),
        ]
        results = []
        for tag, q in prompts:
            t_q = time.time()
            resp = httpx.post(
                "http://127.0.0.1:8041/v1/chat/completions",
                json={
                    "model": "vietlaw-dpo-m3",
                    "messages": [
                        {"role": "system", "content": "Bạn là trợ lý pháp luật Việt Nam chính xác, chuẩn mực."},
                        {"role": "user", "content": q},
                    ],
                    "temperature": 0.05,
                    "max_tokens": 400,
                },
                timeout=60.0,
            )
            resp.raise_for_status()
            txt = resp.json()["choices"][0]["message"]["content"].strip()
            results.append({
                "tag": tag,
                "latency_s": round(time.time() - t_q, 2),
                "chars": len(txt),
                "preview": txt[:260],
            })
        return {"startup_s": startup_s, "samples": results}
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()


@app.local_entrypoint()
def main(force: bool = False) -> None:
    q_res = merge_and_quantize_awq.remote(force=force)
    print("QUANTIZE_RESULT:", json.dumps(q_res, ensure_ascii=False, indent=2))
    v_res = verify_awq_vllm.remote()
    print("VERIFY_RESULT:", json.dumps(v_res, ensure_ascii=False, indent=2))
