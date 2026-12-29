"""Modal M5.1 14B On-Policy RPO-DPO Pipeline (profile: pre-train).

Stages:
  1. harvest_m51_rollouts: K=4 rollouts from /vol/checkpoints/m5_14b_awq + RLVR scoring -> /vol/data/m51/dpo_m51_pairs.jsonl
  2. train_dpo_m51_14b (A100-80GB): RPO-DPO (beta=0.1, rpo_alpha=0.15, lr=8e-6 cosine) -> /vol/checkpoints/dpo_m5_14b
  3. merge_and_quantize_m51_awq (A100-80GB): Merge + AutoAWQ 4-bit -> /vol/checkpoints/m5_14b_dpo_awq
  4. verify_m51_l4 (L4): vLLM awq_marlin + BGE-M3 + BGE-Reranker-v2-M3 coexistence check

Usage:
  .\\.venv\\Scripts\\modal.exe --profile pre-train run VietLawAssist_Cloud_V2/deploy/modal_m51_dpo_pipeline.py --step all
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import modal

APP_NAME = "vietlaw-m51-dpo-pipeline"
VOL_NAME = "vietlaw-v32-vol"
BASE_MODEL_ID = "Qwen/Qwen2.5-14B-Instruct"
SFT_ADAPTER_PATH = "/vol/checkpoints/sft_m5_14b"
SOURCE_AWQ_PATH = "/vol/checkpoints/m5_14b_awq"
DPO_ADAPTER_OUT = "/vol/checkpoints/dpo_m5_14b"
DPO_AWQ_OUT = "/vol/checkpoints/m5_14b_dpo_awq"
PROMPTS_PATH = "/vol/data/m51/dpo_m51_prompts.jsonl"
PAIRS_PATH = "/vol/data/m51/dpo_m51_pairs.jsonl"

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
    "eval/overnight_20261211",
    "runtime_data/sessions.db*",
    "runtime_data/p605-law-20261211",
    "**/__pycache__",
]

rollout_image = (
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


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _encode_dpo_pair(tokenizer, prompt_msgs: List[Dict[str, str]], chosen: str, rejected: str, max_seq_len: int = 4096):
    import torch

    prompt_text = tokenizer.apply_chat_template(prompt_msgs, tokenize=False, add_generation_prompt=True)
    chosen_text = tokenizer.apply_chat_template(
        prompt_msgs + [{"role": "assistant", "content": chosen}],
        tokenize=False,
        add_generation_prompt=False,
    )
    rejected_text = tokenizer.apply_chat_template(
        prompt_msgs + [{"role": "assistant", "content": rejected}],
        tokenize=False,
        add_generation_prompt=False,
    )

    p_ids = tokenizer(prompt_text, add_special_tokens=False, truncation=True, max_length=2800)["input_ids"]
    c_ids = tokenizer(chosen_text, add_special_tokens=False, truncation=True, max_length=max_seq_len)["input_ids"]
    r_ids = tokenizer(rejected_text, add_special_tokens=False, truncation=True, max_length=max_seq_len)["input_ids"]
    p_len = len(p_ids)
    if len(c_ids) <= p_len or len(r_ids) <= p_len:
        return None
    c_labels = [-100] * min(p_len, len(c_ids)) + c_ids[min(p_len, len(c_ids)) :]
    r_labels = [-100] * min(p_len, len(r_ids)) + r_ids[min(p_len, len(r_ids)) :]
    return {
        "chosen_ids": torch.tensor(c_ids, dtype=torch.long),
        "chosen_labels": torch.tensor(c_labels, dtype=torch.long),
        "rejected_ids": torch.tensor(r_ids, dtype=torch.long),
        "rejected_labels": torch.tensor(r_labels, dtype=torch.long),
    }


def _seq_logprob(model, input_ids, labels, chunk_size: int = 256):
    import torch
    import torch.nn.functional as F

    out = model(input_ids=input_ids, use_cache=False)
    logits = out.logits[:, :-1, :]
    target = labels[:, 1:]
    mask = target != -100
    safe_target = torch.where(mask, target, torch.zeros_like(target))
    seq_len = logits.size(1)
    total_lp = torch.zeros(logits.size(0), device=logits.device, dtype=torch.float32)
    for start in range(0, seq_len, chunk_size):
        end = min(seq_len, start + chunk_size)
        chunk_logits = logits[:, start:end, :].float()
        chunk_tgt = safe_target[:, start:end]
        chunk_mask = mask[:, start:end]
        log_probs = F.log_softmax(chunk_logits, dim=-1)
        tok_lp = torch.gather(log_probs, -1, chunk_tgt.unsqueeze(-1)).squeeze(-1)
        total_lp = total_lp + (tok_lp * chunk_mask).sum(dim=-1)
    valid_tokens = mask.sum(dim=-1).clamp(min=1)
    return total_lp, total_lp / valid_tokens


@app.function(
    name="harvest_m51_rollouts",
    image=rollout_image,
    gpu="A100-80GB",
    timeout=7200,
    volumes={"/vol": vol},
)
def harvest_m51_rollouts(n_rollouts: int = 4, max_prompts: int = 350) -> Dict[str, Any]:
    sys.path.insert(0, "/app")
    from transformers import AutoTokenizer
    from vllm import LLM, SamplingParams

    from VietLawAssist_Cloud_V2.backend.guided_repair import (
        compute_verifiable_reward,
        inspect_answer_defects,
    )
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

    t0 = time.time()
    prompts_data = _load_jsonl(Path(PROMPTS_PATH))[:max_prompts]
    store = CorpusStore(Path("/app/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db"))
    rag = RAGPipelineV2(store)
    tokenizer = AutoTokenizer.from_pretrained(SOURCE_AWQ_PATH, trust_remote_code=True)

    llm = LLM(
        model=SOURCE_AWQ_PATH,
        quantization="awq_marlin",
        dtype="half",
        max_model_len=8192,
        gpu_memory_utilization=0.88,
        enforce_eager=False,
    )
    sampling = SamplingParams(temperature=0.65, top_p=0.9, max_tokens=1100, n=n_rollouts)

    prompt_texts = [
        tokenizer.apply_chat_template(r["prompt_messages"], tokenize=False, add_generation_prompt=True)
        for r in prompts_data
    ]
    outputs = llm.generate(prompt_texts, sampling)

    pairs: List[Dict[str, Any]] = []
    reason_counts = {"unverified_citations": 0, "barem_issues": 0, "lower_reward": 0}

    for row, out in zip(prompts_data, outputs):
        mode_str = str(row.get("mode") or "AUTO")
        try:
            mode_enum = ArchetypeMode(mode_str)
        except Exception:
            mode_enum = ArchetypeMode.AUTO
        bundle = rag.retrieve(row["query"], mode=mode_enum, top_k=5)
        allowed_ids = [d.doc_id for d in bundle.evidence]
        allowed_set = set(allowed_ids)

        gold_chosen = row["chosen"]
        gold_rew = compute_verifiable_reward(
            gold_chosen,
            mode=mode_str,
            store=store,
            retrieved_doc_ids=allowed_set,
        )["total_reward"]

        best_clean_cand = None
        best_clean_rew = -999.0
        worst_cand = None
        worst_rew = 999.0
        worst_reason = None

        for cand_out in out.outputs:
            vis = re.sub(r"<think>.*?</think>", "", cand_out.text, flags=re.DOTALL).strip()
            if not vis or len(vis) < 60:
                continue
            defects = inspect_answer_defects(
                vis,
                mode=mode_str,
                store=store,
                allowed_doc_ids=allowed_ids,
            )
            rew = compute_verifiable_reward(
                vis,
                mode=mode_str,
                store=store,
                retrieved_doc_ids=allowed_set,
            )["total_reward"]
            is_clean = not defects["unverified_citations"] and not defects["barem_issues"]
            if is_clean and rew > best_clean_rew:
                best_clean_rew = rew
                best_clean_cand = vis

            if not is_clean or rew < gold_rew - 0.12:
                if rew < worst_rew:
                    worst_rew = rew
                    worst_cand = vis
                    if defects["unverified_citations"]:
                        worst_reason = "unverified_citations"
                    elif defects["barem_issues"]:
                        worst_reason = "barem_issues"
                    else:
                        worst_reason = "lower_reward"

        chosen_text = best_clean_cand if (best_clean_cand and best_clean_rew >= gold_rew) else gold_chosen
        chosen_rew = max(gold_rew, best_clean_rew) if best_clean_cand else gold_rew

        if worst_cand is not None and worst_reason is not None and worst_cand != chosen_text:
            reason_counts[worst_reason] += 1
            pairs.append({
                "id": row["id"],
                "mode": mode_str,
                "prompt_messages": row["prompt_messages"],
                "chosen": chosen_text,
                "rejected": worst_cand,
                "reject_reason": worst_reason,
                "chosen_reward": chosen_rew,
                "rejected_reward": worst_rew,
            })

    store.close()
    out_path = Path(PAIRS_PATH)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for p in pairs:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    vol.commit()

    stats = {
        "stage": "HARVEST_M51_ROLLOUTS",
        "total_prompts": len(prompts_data),
        "harvested_pairs": len(pairs),
        "reason_counts": reason_counts,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    print(json.dumps(stats, ensure_ascii=False), flush=True)
    return stats


@app.function(
    name="train_dpo_m51_14b",
    image=train_image,
    gpu="A100-80GB",
    timeout=14400,
    volumes={"/vol": vol},
)
def train_dpo_m51_14b(max_steps: int = 80, beta: float = 0.1, rpo_alpha: float = 0.15, lr: float = 8e-6) -> Dict[str, Any]:
    import random
    import torch
    import torch.nn.functional as F
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    t0 = time.time()

    dpo_rows = _load_jsonl(Path(PAIRS_PATH))
    if len(dpo_rows) < 20:
        raise RuntimeError(f"Too few DPO pairs harvested: {len(dpo_rows)}")

    tokenizer = AutoTokenizer.from_pretrained(SFT_ADAPTER_PATH, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    encoded_all = [
        x for r in dpo_rows
        if (x := _encode_dpo_pair(tokenizer, r["prompt_messages"], r["chosen"], r["rejected"], max_seq_len=4096)) is not None
    ]
    rng = random.Random(20261229)
    rng.shuffle(encoded_all)
    split = max(10, int(len(encoded_all) * 0.88))
    train_pairs = encoded_all[:split]
    val_pairs = encoded_all[split:] or encoded_all[:10]

    policy_base = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        device_map={"": 0},
        torch_dtype=torch.bfloat16,
    )
    model = PeftModel.from_pretrained(policy_base, SFT_ADAPTER_PATH, is_trainable=True)
    model.enable_input_require_grads()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})

    ref_cache = []
    model.eval()
    with torch.no_grad():
        for ex in train_pairs + val_pairs:
            c_ref, _ = _seq_logprob(model, ex["chosen_ids"].unsqueeze(0).cuda(), ex["chosen_labels"].unsqueeze(0).cuda())
            r_ref, _ = _seq_logprob(model, ex["rejected_ids"].unsqueeze(0).cuda(), ex["rejected_labels"].unsqueeze(0).cuda())
            ref_cache.append((float(c_ref.item()), float(r_ref.item())))

    train_ref = ref_cache[: len(train_pairs)]
    val_ref = ref_cache[len(train_pairs) :]

    @torch.no_grad()
    def _eval_dpo():
        model.eval()
        wins = 0
        margins = []
        for ex, (c_ref, r_ref) in zip(val_pairs, val_ref):
            c_lp, _ = _seq_logprob(model, ex["chosen_ids"].unsqueeze(0).cuda(), ex["chosen_labels"].unsqueeze(0).cuda())
            r_lp, _ = _seq_logprob(model, ex["rejected_ids"].unsqueeze(0).cuda(), ex["rejected_labels"].unsqueeze(0).cuda())
            margin = float((c_lp.item() - c_ref) - (r_lp.item() - r_ref))
            margins.append(margin)
            if margin > 0:
                wins += 1
        model.train()
        return round(wins / max(1, len(val_pairs)), 4), round(sum(margins) / max(1, len(margins)), 4)

    init_acc, init_margin = _eval_dpo()
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=lr, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max_steps, eta_min=lr * 0.1)

    out_dir = Path(DPO_ADAPTER_OUT)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))

    best_margin = init_margin
    grad_accum = 8
    step = 0
    idx = 0
    train_indices = list(range(len(train_pairs)))
    model.train()

    while step < max_steps:
        if idx >= len(train_indices):
            rng.shuffle(train_indices)
            idx = 0
        optimizer.zero_grad()
        batch_loss = 0.0
        for _ in range(grad_accum):
            if idx >= len(train_indices):
                rng.shuffle(train_indices)
                idx = 0
            pi = train_indices[idx]
            idx += 1
            ex = train_pairs[pi]
            c_ref, r_ref = train_ref[pi]
            c_lp, c_mean_lp = _seq_logprob(model, ex["chosen_ids"].unsqueeze(0).cuda(), ex["chosen_labels"].unsqueeze(0).cuda())
            r_lp, _ = _seq_logprob(model, ex["rejected_ids"].unsqueeze(0).cuda(), ex["rejected_labels"].unsqueeze(0).cuda())
            logits_diff = (c_lp - c_ref) - (r_lp - r_ref)
            dpo_loss = -F.logsigmoid(beta * logits_diff).mean()
            sft_nll = -c_mean_lp.mean()
            loss = (dpo_loss + rpo_alpha * sft_nll) / grad_accum
            loss.backward()
            batch_loss += float(loss.item())

        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        scheduler.step()
        step += 1

        if step % 10 == 0 or step == max_steps:
            val_acc, val_margin = _eval_dpo()
            print(
                f"[DPO-M51-14B] step={step}/{max_steps} loss={batch_loss:.4f} "
                f"val_acc={val_acc} val_margin={val_margin} lr={scheduler.get_last_lr()[0]:.2e}",
                flush=True,
            )
            if val_margin >= best_margin:
                best_margin = val_margin
                model.save_pretrained(str(out_dir))
                vol.commit()

    final_acc, final_margin = _eval_dpo()
    metrics = {
        "stage": "TRAIN_DPO_M51_14B",
        "train_pairs": len(train_pairs),
        "val_pairs": len(val_pairs),
        "steps": step,
        "init_acc": init_acc,
        "init_margin": init_margin,
        "final_acc": final_acc,
        "final_margin": final_margin,
        "best_margin": best_margin,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (out_dir / "dpo_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    vol.commit()
    print(json.dumps(metrics), flush=True)
    return metrics


@app.function(
    name="merge_and_quantize_m51_awq",
    image=quant_image,
    gpu="A100-80GB",
    timeout=3600,
    volumes={"/vol": vol},
)
def merge_and_quantize_m51_awq() -> Dict[str, Any]:
    import torch
    from awq import AutoAWQForCausalLM
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    t0 = time.time()
    tmp_merged = Path("/tmp/m51_14b_merged_fp16")
    if tmp_merged.exists():
        shutil.rmtree(tmp_merged)
    tmp_merged.mkdir(parents=True, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    base_model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        torch_dtype=torch.float16,
        device_map="auto",
        trust_remote_code=True,
    )
    merged = PeftModel.from_pretrained(base_model, DPO_ADAPTER_OUT)
    merged = merged.merge_and_unload()
    merged.save_pretrained(str(tmp_merged), safe_serialization=True)
    tokenizer.save_pretrained(str(tmp_merged))
    del merged, base_model
    torch.cuda.empty_cache()

    calib_texts: List[str] = []
    for row in _load_jsonl(Path(PROMPTS_PATH))[:64]:
        msgs = row.get("prompt_messages") or []
        joined = "\n".join(
            f"{m.get('role', 'user')}: {str(m.get('content', ''))[:600]}"
            for m in msgs if isinstance(m, dict) and m.get("content")
        )
        if joined.strip():
            calib_texts.append(joined[:1400])

    awq_model = AutoAWQForCausalLM.from_pretrained(str(tmp_merged), safetensors=True, device_map="auto")
    quant_config = {"zero_point": True, "q_group_size": 128, "w_bit": 4, "version": "GEMM"}
    awq_model.quantize(tokenizer, quant_config=quant_config, calib_data=calib_texts)

    out_dir = Path(DPO_AWQ_OUT)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    awq_model.save_quantized(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))
    shutil.rmtree(tmp_merged, ignore_errors=True)
    vol.commit()

    total_mb = round(sum(f.stat().st_size for f in out_dir.iterdir() if f.is_file()) / (1024 * 1024), 1)
    res = {"stage": "MERGE_AWQ_M51", "path": DPO_AWQ_OUT, "total_mb": total_mb, "elapsed_sec": round(time.time() - t0, 1)}
    print(json.dumps(res), flush=True)
    return res


@app.function(
    name="verify_m51_l4",
    image=rollout_image,
    gpu=["L4", "A10G"],
    timeout=600,
    volumes={"/vol": vol},
)
def verify_m51_l4() -> Dict[str, Any]:
    sys.path.insert(0, "/app")
    import httpx
    from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder
    from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3

    cmd = [
        "python3", "-m", "vllm.entrypoints.openai.api_server",
        "--model", DPO_AWQ_OUT,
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
            raise RuntimeError("vLLM startup timed out")

        enc = BgeM3Encoder()
        rer = BgeRerankerV2M3()
        vec = enc.encode_query("Điều 12 Bộ luật Hình sự 2015")
        scores = rer.score_pairs("Tuổi chịu trách nhiệm hình sự", ["Điều 12 BLHS 2015 quy định tuổi chịu TNHS."])
        r = httpx.post(
            "http://127.0.0.1:8044/v1/chat/completions",
            json={
                "model": "vietlaw-m5-14b",
                "messages": [{"role": "user", "content": "Trả lời ngắn gọn: Người đủ 14 tuổi đến dưới 16 tuổi chịu TNHS theo Điều mấy BLHS 2015?"}],
                "temperature": 0.0,
                "max_tokens": 120,
            },
            timeout=60.0,
        )
        r.raise_for_status()
        reply = r.json()["choices"][0]["message"]["content"]
        return {
            "stage": "VERIFY_M51_L4",
            "vllm_ready": True,
            "bge_dim": len(vec),
            "rerank_score": round(float(scores[0]), 4),
            "sample_reply": reply[:200],
        }
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()


@app.local_entrypoint()
def main(step: str = "all") -> None:
    if step in ("harvest", "all"):
        print(json.dumps(harvest_m51_rollouts.remote(), indent=2, ensure_ascii=False))
    if step in ("dpo", "all"):
        print(json.dumps(train_dpo_m51_14b.remote(), indent=2, ensure_ascii=False))
    if step in ("awq", "all"):
        print(json.dumps(merge_and_quantize_m51_awq.remote(), indent=2, ensure_ascii=False))
    if step in ("verify", "all"):
        print(json.dumps(verify_m51_l4.remote(), indent=2, ensure_ascii=False))
