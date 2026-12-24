"""Modal M5 14B Pipeline: SFT-M5 (A100-80GB) -> Merge & AWQ 4-bit (A100-80GB) -> L4 Coexistence Verify.

Usage:
  modal run --detach --profile pre-train VietLawAssist_Cloud_V2/deploy/modal_m5_14b_pipeline.py --step all
  modal run --detach --profile pre-train VietLawAssist_Cloud_V2/deploy/modal_m5_14b_pipeline.py --step sft
  modal run --detach --profile pre-train VietLawAssist_Cloud_V2/deploy/modal_m5_14b_pipeline.py --step awq
  modal run --profile pre-train VietLawAssist_Cloud_V2/deploy/modal_m5_14b_pipeline.py --step verify
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import modal

APP_NAME = "vietlaw-m5-14b"
VOL_NAME = "vietlaw-v32-vol"
BASE_MODEL_ID = "Qwen/Qwen2.5-14B-Instruct"
SFT_OUT_PATH = "/vol/checkpoints/sft_m5_14b"
AWQ_OUT_PATH = "/vol/checkpoints/m5_14b_awq"
TRAIN_DATA_PATH = "/vol/data/m5/sft_m5_train.jsonl"
VAL_DATA_PATH = "/vol/data/m5/sft_m5_val.jsonl"

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

_IGNORE_DIRS = [
    "frontend/node_modules",
    "frontend/dist",
    "training/artifacts",
    "training/artifacts_v21",
    "training/artifacts_v22",
    "training/artifacts_v32",
    "training/artifacts_m3",
    "training/artifacts_m4",
    "training/artifacts_m5",
    "eval/runs",
    "runtime_data/sessions.db*",
    "runtime_data/vietlaw_v2.db*",
    "**/__pycache__",
]

train_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install(
        "torch==2.5.1",
        "transformers==4.51.3",
        "peft==0.15.2",
        "accelerate==1.5.2",
        "pydantic>=2.0",
        "numpy",
        "sentencepiece",
        "protobuf",
    )
    .env({
        "HF_HOME": "/vol/hf_cache",
        "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
)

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

vllm_verify_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install(
        "vllm==0.6.6.post1",
        "transformers==4.47.1",
        "pydantic>=2.0",
        "pyvi",
        "rank-bm25",
        "httpx",
        "sentencepiece",
        "protobuf",
    )
    .env({
        "HF_HOME": "/vol/hf_cache",
        "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    .add_local_dir("VietLawAssist_Cloud_V2", remote_path="/app/VietLawAssist_Cloud_V2", ignore=_IGNORE_DIRS)
)


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _encode_sft_example(tokenizer, messages: List[Dict[str, str]], max_seq_len: int = 4096):
    import torch

    prompt_msgs = messages[:-1]
    full_text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False)
    prompt_text = tokenizer.apply_chat_template(prompt_msgs, tokenize=False, add_generation_prompt=True)

    full_ids = tokenizer(full_text, add_special_tokens=False, truncation=True, max_length=max_seq_len)["input_ids"]
    prompt_ids = tokenizer(prompt_text, add_special_tokens=False, truncation=True, max_length=max_seq_len)["input_ids"]
    prompt_len = min(len(prompt_ids), len(full_ids))
    labels = [-100] * prompt_len + full_ids[prompt_len:]
    if len(full_ids) <= prompt_len:
        return None
    return {
        "input_ids": torch.tensor(full_ids, dtype=torch.long),
        "labels": torch.tensor(labels, dtype=torch.long),
    }


def _pack_sft_examples(encoded: List[Dict[str, Any]], max_seq_len: int = 4096) -> List[Dict[str, Any]]:
    """Greedy sequence packing with position_ids for flash_attention_2."""
    import torch

    packed: List[Dict[str, Any]] = []
    cur_ids: List[torch.Tensor] = []
    cur_lbl: List[torch.Tensor] = []
    cur_pos: List[torch.Tensor] = []
    cur_len = 0
    for ex in sorted(encoded, key=lambda x: len(x["input_ids"]), reverse=True):
        seq_len = len(ex["input_ids"])
        if cur_ids and cur_len + seq_len > max_seq_len:
            packed.append({
                "input_ids": torch.cat(cur_ids, dim=0),
                "labels": torch.cat(cur_lbl, dim=0),
                "position_ids": torch.cat(cur_pos, dim=0),
            })
            cur_ids, cur_lbl, cur_pos, cur_len = [], [], [], 0
        cur_ids.append(ex["input_ids"])
        cur_lbl.append(ex["labels"])
        cur_pos.append(torch.arange(seq_len, dtype=torch.long))
        cur_len += seq_len
    if cur_ids:
        packed.append({
            "input_ids": torch.cat(cur_ids, dim=0),
            "labels": torch.cat(cur_lbl, dim=0),
            "position_ids": torch.cat(cur_pos, dim=0),
        })
    return packed


@app.function(
    name="train_sft_m5_14b",
    image=train_image,
    gpu="A100-80GB",
    timeout=14400,
    volumes={"/vol": vol},
)
def train_sft_m5_14b(epochs: int = 2, max_steps_cap: int = 260) -> Dict[str, Any]:
    import random
    import torch
    import torch.nn.functional as F
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    t0 = time.time()

    train_rows = _load_jsonl(Path(TRAIN_DATA_PATH))
    val_rows = _load_jsonl(Path(VAL_DATA_PATH))

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    train_encoded = [x for r in train_rows if (x := _encode_sft_example(tokenizer, r["messages"], 4096)) is not None]
    val_encoded = [x for r in val_rows if (x := _encode_sft_example(tokenizer, r["messages"], 4096)) is not None]
    print(f"[SFT-M5-14B] train_encoded={len(train_encoded)}/{len(train_rows)}, val_encoded={len(val_encoded)}/{len(val_rows)}", flush=True)

    try:
        import flash_attn  # noqa: F401
        attn_impl = "flash_attention_2"
    except ImportError:
        attn_impl = "sdpa"

    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        device_map={"": 0},
        torch_dtype=torch.bfloat16,
        attn_implementation=attn_impl,
    )
    if attn_impl == "flash_attention_2":
        train_encoded = _pack_sft_examples(train_encoded, max_seq_len=4096)
        print(f"[SFT-M5-14B] flash_attention_2 + packed train_batches={len(train_encoded)}", flush=True)
    lora_cfg = LoraConfig(
        r=32,
        lora_alpha=64,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    model = get_peft_model(model, lora_cfg)
    model.enable_input_require_grads()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.print_trainable_parameters()

    def _chunked_ce_sum(logits, labels, chunk_size: int = 256):
        shift_logits = logits[:, :-1, :].contiguous()
        shift_labels = labels[:, 1:].contiguous()
        total_loss = logits.new_zeros((), dtype=torch.float32)
        total_tokens = 0
        seq_len = shift_logits.size(1)
        for s in range(0, seq_len, chunk_size):
            e = min(seq_len, s + chunk_size)
            c_logits = shift_logits[:, s:e, :].reshape(-1, shift_logits.size(-1)).float()
            c_labels = shift_labels[:, s:e].reshape(-1)
            valid = (c_labels != -100).sum().item()
            if valid > 0:
                total_loss = total_loss + F.cross_entropy(c_logits, c_labels, ignore_index=-100, reduction="sum")
                total_tokens += valid
        return total_loss, total_tokens

    @torch.no_grad()
    def _eval_loss() -> float:
        model.eval()
        total_sum = 0.0
        total_tok = 0
        for ex in val_encoded:
            out = model(input_ids=ex["input_ids"].unsqueeze(0).cuda(), use_cache=False)
            loss_sum, n_tok = _chunked_ce_sum(out.logits, ex["labels"].unsqueeze(0).cuda())
            total_sum += float(loss_sum.item())
            total_tok += n_tok
        model.train()
        return round(total_sum / max(1, total_tok), 4)

    init_val_loss = _eval_loss()
    print(f"[SFT-M5-14B] init_val_loss={init_val_loss}", flush=True)

    micro_bs = 1
    grad_accum = 16
    steps_per_epoch = max(1, math.ceil(len(train_encoded) / (micro_bs * grad_accum)))
    max_steps = min(max_steps_cap, epochs * steps_per_epoch)
    warmup_steps = max(5, int(0.05 * max_steps))

    optimizer = torch.optim.AdamW(model.parameters(), lr=1.0e-4, weight_decay=0.01)

    def _lr_lambda(curr_step: int) -> float:
        if curr_step < warmup_steps:
            return float(curr_step + 1) / float(warmup_steps)
        progress = float(curr_step - warmup_steps) / float(max(1, max_steps - warmup_steps))
        return max(0.1, 0.5 * (1.0 + math.cos(math.pi * progress)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda=_lr_lambda)

    out_dir = Path(SFT_OUT_PATH)
    out_dir.mkdir(parents=True, exist_ok=True)

    best_val_loss = init_val_loss
    best_step = 0
    val_history: List[Dict[str, Any]] = [{"step": 0, "val_loss": init_val_loss}]

    rng = random.Random(42)
    step = 0
    optimizer.zero_grad()

    for ep in range(epochs):
        pool = list(train_encoded)
        rng.shuffle(pool)
        idx = 0
        while idx < len(pool) and step < max_steps:
            window = pool[idx : idx + grad_accum]
            idx += len(window)
            total_valid_tokens = sum(max(0, int((ex["labels"][1:] != -100).sum().item())) for ex in window)
            if total_valid_tokens == 0:
                continue
            window_loss_sum = 0.0
            for ex in window:
                b_ids = ex["input_ids"].unsqueeze(0).cuda()
                b_lbl = ex["labels"].unsqueeze(0).cuda()
                kwargs = {"use_cache": False}
                if "position_ids" in ex:
                    kwargs["position_ids"] = ex["position_ids"].unsqueeze(0).cuda()
                out = model(input_ids=b_ids, **kwargs)
                loss_sum, _ = _chunked_ce_sum(out.logits, b_lbl)
                (loss_sum / float(total_valid_tokens)).backward()
                window_loss_sum += float(loss_sum.item())
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            step += 1

            if step % 10 == 0 or step == max_steps:
                print(
                    f"[SFT-M5-14B] ep={ep+1} step={step}/{max_steps} "
                    f"train_loss={round(window_loss_sum / float(total_valid_tokens), 4)} lr={scheduler.get_last_lr()[0]:.2e}",
                    flush=True,
                )

            if step % 40 == 0 or step == max_steps:
                vl = _eval_loss()
                val_history.append({"step": step, "epoch": ep + 1, "val_loss": vl})
                print(f"[SFT-M5-14B] step={step} val_loss={vl} (best={best_val_loss})", flush=True)
                if vl <= best_val_loss:
                    best_val_loss = vl
                    best_step = step
                    model.save_pretrained(str(out_dir))
                    tokenizer.save_pretrained(str(out_dir))
                    (out_dir / "train_metrics.json").write_text(
                        json.dumps({
                            "base_model": BASE_MODEL_ID,
                            "train_count": len(train_encoded),
                            "val_count": len(val_encoded),
                            "steps": step,
                            "init_val_loss": init_val_loss,
                            "best_val_loss": best_val_loss,
                            "best_step": best_step,
                            "val_history": val_history,
                            "elapsed_sec": round(time.time() - t0, 1),
                        }, indent=2),
                        encoding="utf-8",
                    )
                    vol.commit()

    if best_step == 0:
        model.save_pretrained(str(out_dir))
        tokenizer.save_pretrained(str(out_dir))
        best_val_loss = _eval_loss()
        best_step = step

    metrics = {
        "base_model": BASE_MODEL_ID,
        "train_count": len(train_encoded),
        "val_count": len(val_encoded),
        "steps": step,
        "init_val_loss": init_val_loss,
        "best_val_loss": best_val_loss,
        "best_step": best_step,
        "val_history": val_history,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (out_dir / "train_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    vol.commit()
    print(f"[SFT-M5-14B] DONE: {json.dumps(metrics)}", flush=True)
    return metrics


@app.function(
    name="merge_and_quantize_awq_14b",
    image=quant_image,
    gpu="A100-80GB",
    timeout=3600,
    volumes={"/vol": vol},
)
def merge_and_quantize_awq_14b(force: bool = True) -> Dict[str, Any]:
    import torch
    from awq import AutoAWQForCausalLM
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    out_dir = Path(AWQ_OUT_PATH)
    if (out_dir / "config.json").exists() and not force:
        return {"status": "already_exists", "path": AWQ_OUT_PATH}

    if not Path(SFT_OUT_PATH, "adapter_config.json").exists():
        raise FileNotFoundError(f"Missing SFT-M5 14B LoRA adapter at {SFT_OUT_PATH}")

    t0 = time.time()
    tmp_merged = Path("/tmp/m5_14b_merged_fp16")
    if tmp_merged.exists():
        shutil.rmtree(tmp_merged)
    tmp_merged.mkdir(parents=True, exist_ok=True)

    print("[AWQ-14B 1/3] Loading Qwen2.5-14B-Instruct FP16 & merging sft_m5_14b LoRA...", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    base_model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        torch_dtype=torch.float16,
        device_map="auto",
        trust_remote_code=True,
    )
    merged = PeftModel.from_pretrained(base_model, SFT_OUT_PATH)
    merged = merged.merge_and_unload()
    merged.save_pretrained(str(tmp_merged), safe_serialization=True)
    tokenizer.save_pretrained(str(tmp_merged))
    del merged, base_model
    torch.cuda.empty_cache()

    calib_texts: List[str] = []
    p = Path(TRAIN_DATA_PATH)
    if p.exists():
        with p.open("r", encoding="utf-8") as f:
            for line in f:
                if len(calib_texts) >= 64:
                    break
                if not line.strip():
                    continue
                row = json.loads(line)
                msgs = row.get("messages") or []
                joined = "\n".join(
                    f"{m.get('role', 'user')}: {str(m.get('content', ''))[:600]}"
                    for m in msgs if isinstance(m, dict) and m.get("content")
                )
                if joined.strip():
                    calib_texts.append(joined[:1400])

    print(f"[AWQ-14B 2/3] Quantizing AutoAWQ 4-bit (calib={len(calib_texts)})...", flush=True)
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
    print(f"[AWQ-14B 3/3] Saved to {AWQ_OUT_PATH} ({total_mb} MB) in {round(time.time()-t0, 1)}s", flush=True)
    return {"status": "quantized", "path": AWQ_OUT_PATH, "total_mb": total_mb, "files": files, "elapsed_sec": round(time.time() - t0, 1)}


@app.function(
    name="verify_awq_l4_coexistence",
    image=vllm_verify_image,
    gpu=["L4", "A10G"],
    timeout=600,
    volumes={"/vol": vol},
)
def verify_awq_l4_coexistence() -> Dict[str, Any]:
    sys.path.insert(0, "/app")
    import httpx
    from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder
    from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3

    cmd = [
        "python3", "-m", "vllm.entrypoints.openai.api_server",
        "--model", AWQ_OUT_PATH,
        "--served-model-name", "vietlaw-m5-14b",
        "--host", "127.0.0.1",
        "--port", "8044",
        "--quantization", "awq_marlin",
        "--dtype", "half",
        "--max-model-len", "8192",
        "--max-num-seqs", "6",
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
                raise RuntimeError(f"vLLM exited early with code {proc.returncode}")
            try:
                if httpx.get("http://127.0.0.1:8044/health", timeout=2.0).status_code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(1.5)
        if not ready:
            raise RuntimeError("vLLM startup timeout")

        encoder = BgeM3Encoder("BAAI/bge-m3", device="cuda")
        reranker = BgeRerankerV2M3("BAAI/bge-reranker-v2-m3", device="cuda")
        vec = encoder.encode_query("Người chưa đủ 6 tuổi có năng lực hành vi dân sự không?")
        scores = reranker.score_pairs("tuổi chịu trách nhiệm hình sự", ["Điều 12 BLHS 2015 quy định về tuổi chịu TNHS."])

        t0 = time.time()
        r = httpx.post(
            "http://127.0.0.1:8044/v1/chat/completions",
            json={
                "model": "vietlaw-m5-14b",
                "messages": [
                    {"role": "system", "content": "Bạn là trợ lý Pháp luật Đại cương."},
                    {"role": "user", "content": "Đúng hay sai? Mọi cá nhân từ khi sinh ra đều có năng lực pháp luật dân sự."},
                ],
                "temperature": 0.05,
                "max_tokens": 256,
            },
            timeout=60.0,
        )
        r.raise_for_status()
        lat = round(time.time() - t0, 2)
        ans = r.json()["choices"][0]["message"]["content"]

        smi = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            text=True,
        ).strip()
        return {
            "ok": True,
            "vram_used_total_mib": smi,
            "encode_shape": list(vec.shape),
            "rerank_score": float(scores[0]),
            "gen_latency_sec": lat,
            "sample_answer": ans[:250],
        }
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


@app.local_entrypoint()
def main(step: str = "all"):
    if step in ("sft", "all"):
        print("=== [1/3] Running train_sft_m5_14b on A100-80GB ===", flush=True)
        print(json.dumps(train_sft_m5_14b.remote(), indent=2, ensure_ascii=False), flush=True)
    if step in ("awq", "all"):
        print("=== [2/3] Running merge_and_quantize_awq_14b on A100-80GB ===", flush=True)
        print(json.dumps(merge_and_quantize_awq_14b.remote(True), indent=2, ensure_ascii=False), flush=True)
    if step in ("verify", "all"):
        print("=== [3/3] Running verify_awq_l4_coexistence on L4 ===", flush=True)
        print(json.dumps(verify_awq_l4_coexistence.remote(), indent=2, ensure_ascii=False), flush=True)
