"""Modal M4 RLVR Pipeline: Clean SFT (from Base) -> vLLM On-Policy Rollout Harvest -> On-Policy RPO-DPO."""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import modal

APP_NAME = "vietlaw-m4-rlvr"
VOL_NAME = "vietlaw-v32-vol"
BASE_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"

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
        "bitsandbytes==0.45.5",
        "accelerate==1.5.2",
        "pydantic>=2.0",
        "pyvi",
        "rank-bm25",
        "numpy",
        "scipy",
        "httpx",
        "sentencepiece",
    )
    .env({
        "HF_HOME": "/vol/hf_cache",
        "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
    })
    .add_local_dir("VietLawAssist_Cloud_V2", remote_path="/app/VietLawAssist_Cloud_V2", ignore=_IGNORE_DIRS)
)

vllm_rollout_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install(
        "vllm==0.6.6.post1",
        "transformers==4.47.1",
        "pydantic>=2.0",
        "pyvi",
        "rank-bm25",
        "httpx",
    )
    .env({
        "HF_HOME": "/vol/hf_cache",
        "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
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
    name="train_sft_m4",
    image=train_image,
    gpu="A100-80GB",
    timeout=7200,
    volumes={"/vol": vol},
)
def train_sft_m4(epochs: int = 2, max_steps_cap: int = 120) -> Dict[str, Any]:
    import random
    import torch
    import torch.nn.functional as F
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    t0 = time.time()

    train_rows = _load_jsonl(Path("/vol/data/m4/sft_m4_train.jsonl"))
    val_rows = _load_jsonl(Path("/vol/data/m4/sft_m4_val.jsonl"))

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    train_encoded = [x for r in train_rows if (x := _encode_sft_example(tokenizer, r["messages"])) is not None]
    val_encoded = [x for r in val_rows if (x := _encode_sft_example(tokenizer, r["messages"])) is not None]

    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        device_map={"": 0},
        torch_dtype=torch.bfloat16,
    )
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

    def _chunked_ce(logits, labels, chunk_size: int = 256):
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
        return total_loss / max(1, total_tokens)

    @torch.no_grad()
    def _eval_loss():
        model.eval()
        losses = []
        for ex in val_encoded:
            out = model(input_ids=ex["input_ids"].unsqueeze(0).cuda(), use_cache=False)
            loss = _chunked_ce(out.logits, ex["labels"].unsqueeze(0).cuda())
            losses.append(float(loss.item()))
        model.train()
        return round(sum(losses) / max(1, len(losses)), 4)

    init_val_loss = _eval_loss()
    micro_bs = 2
    grad_accum = 8
    steps_per_epoch = max(1, math.ceil(len(train_encoded) / (micro_bs * grad_accum)))
    max_steps = min(max_steps_cap, epochs * steps_per_epoch)

    optimizer = torch.optim.AdamW(model.parameters(), lr=1.2e-4, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max_steps, eta_min=1e-5)

    rng = random.Random(42)
    step = 0
    optimizer.zero_grad()

    for ep in range(epochs):
        pool = list(train_encoded)
        rng.shuffle(pool)
        idx = 0
        while idx < len(pool):
            batch_loss = 0.0
            for _ in range(grad_accum):
                chunk = pool[idx : idx + micro_bs]
                if not chunk:
                    break
                idx += micro_bs
                max_len = max(len(x["input_ids"]) for x in chunk)
                b_ids = torch.full((len(chunk), max_len), tokenizer.pad_token_id, dtype=torch.long, device="cuda")
                b_lbl = torch.full((len(chunk), max_len), -100, dtype=torch.long, device="cuda")
                b_att = torch.zeros((len(chunk), max_len), dtype=torch.long, device="cuda")
                for bi, x in enumerate(chunk):
                    L = len(x["input_ids"])
                    b_ids[bi, :L] = x["input_ids"]
                    b_lbl[bi, :L] = x["labels"]
                    b_att[bi, :L] = 1
                out = model(input_ids=b_ids, attention_mask=b_att, use_cache=False)
                loss = _chunked_ce(out.logits, b_lbl) / grad_accum
                loss.backward()
                batch_loss += float(loss.item())

            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            step += 1
            if step % 15 == 0 or step == max_steps:
                print(
                    f"[SFT-M4 ep={ep+1}] step={step}/{max_steps} train_loss={batch_loss:.4f} elapsed={round(time.time()-t0, 1)}s",
                    flush=True,
                )
            if step >= max_steps:
                break
        if step >= max_steps:
            break

    final_val_loss = _eval_loss()
    save_dir = Path("/vol/checkpoints/sft_m4")
    save_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(save_dir))
    tokenizer.save_pretrained(str(save_dir))
    vol.commit()

    return {
        "stage": "SFT_M4",
        "train_examples": len(train_encoded),
        "val_examples": len(val_encoded),
        "steps": step,
        "init_val_loss": init_val_loss,
        "final_val_loss": final_val_loss,
        "elapsed_sec": round(time.time() - t0, 1),
    }


@app.function(
    name="train_sft_m4_v2",
    image=train_image,
    gpu="A100-80GB",
    timeout=3600,
    volumes={"/vol": vol},
)
def train_sft_m4_v2(epochs: int = 1, max_steps_cap: int = 66) -> Dict[str, Any]:
    import random
    import shutil
    import torch
    import torch.nn.functional as F
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    t0 = time.time()

    train_rows = _load_jsonl(Path("/vol/data/m4/sft_m4_v2_polish.jsonl"))
    val_rows = _load_jsonl(Path("/vol/data/m4/sft_m4_val.jsonl"))

    tokenizer = AutoTokenizer.from_pretrained("/vol/checkpoints/sft_m4", trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    train_encoded = [x for r in train_rows if (x := _encode_sft_example(tokenizer, r["messages"], max_seq_len=4096)) is not None]
    val_encoded = [x for r in val_rows if (x := _encode_sft_example(tokenizer, r["messages"], max_seq_len=4096)) is not None]

    base_model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        device_map={"": 0},
        torch_dtype=torch.bfloat16,
    )
    model = PeftModel.from_pretrained(base_model, "/vol/checkpoints/sft_m4", is_trainable=True)
    model.enable_input_require_grads()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})

    def _chunked_ce(logits, labels, chunk_size: int = 256):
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
        return total_loss / max(1, total_tokens)

    @torch.no_grad()
    def _eval_loss():
        model.eval()
        losses = []
        for ex in val_encoded:
            out = model(input_ids=ex["input_ids"].unsqueeze(0).cuda(), use_cache=False)
            loss = _chunked_ce(out.logits, ex["labels"].unsqueeze(0).cuda())
            losses.append(float(loss.item()))
        model.train()
        return round(sum(losses) / max(1, len(losses)), 4)

    init_val_loss = _eval_loss()
    best_val_loss = init_val_loss
    save_dir = Path("/vol/checkpoints/sft_m4_v2")
    if save_dir.exists():
        shutil.rmtree(save_dir)
    save_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(save_dir))
    tokenizer.save_pretrained(str(save_dir))

    micro_bs = 2
    grad_accum = 8
    steps_per_epoch = max(1, math.ceil(len(train_encoded) / (micro_bs * grad_accum)))
    max_steps = min(max_steps_cap, epochs * steps_per_epoch)

    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=4e-5, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max_steps, eta_min=5e-6)

    rng = random.Random(2026)
    step = 0
    val_history = [{"step": 0, "val_loss": init_val_loss}]
    optimizer.zero_grad()

    for ep in range(epochs):
        pool = list(train_encoded)
        rng.shuffle(pool)
        idx = 0
        while idx < len(pool) and step < max_steps:
            accum_chunks = []
            for _ in range(grad_accum):
                chunk = pool[idx : idx + micro_bs]
                if not chunk:
                    break
                idx += micro_bs
                accum_chunks.append(chunk)
            if not accum_chunks:
                break
            batch_loss = 0.0
            n_chunks = len(accum_chunks)
            for chunk in accum_chunks:
                max_len = max(len(x["input_ids"]) for x in chunk)
                b_ids = torch.full((len(chunk), max_len), tokenizer.pad_token_id, dtype=torch.long, device="cuda")
                b_lbl = torch.full((len(chunk), max_len), -100, dtype=torch.long, device="cuda")
                b_att = torch.zeros((len(chunk), max_len), dtype=torch.long, device="cuda")
                for bi, x in enumerate(chunk):
                    L = len(x["input_ids"])
                    b_ids[bi, :L] = x["input_ids"]
                    b_lbl[bi, :L] = x["labels"]
                    b_att[bi, :L] = 1
                out = model(input_ids=b_ids, attention_mask=b_att, use_cache=False)
                loss = _chunked_ce(out.logits, b_lbl) / n_chunks
                loss.backward()
                batch_loss += float(loss.item())

            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            step += 1
            if step in (20, 40, 60) or step == max_steps:
                cur_val = _eval_loss()
                val_history.append({"step": step, "val_loss": cur_val})
                if cur_val <= best_val_loss:
                    best_val_loss = cur_val
                    model.save_pretrained(str(save_dir))
                print(
                    f"[SFT-M4-v2 ep={ep+1}] step={step}/{max_steps} train_loss={batch_loss:.4f} "
                    f"val_loss={cur_val:.4f} best_val={best_val_loss:.4f} elapsed={round(time.time()-t0, 1)}s",
                    flush=True,
                )

    vol.commit()
    return {
        "stage": "SFT_M4_V2",
        "train_examples": len(train_encoded),
        "val_examples": len(val_encoded),
        "steps": step,
        "init_val_loss": init_val_loss,
        "best_val_loss": best_val_loss,
        "val_history": val_history,
        "elapsed_sec": round(time.time() - t0, 1),
    }


@app.function(
    name="harvest_onpolicy_dpo_m4",
    image=vllm_rollout_image,
    gpu="L40S",
    timeout=3600,
    volumes={"/vol": vol},
)
def harvest_onpolicy_dpo_m4(n_rollouts: int = 3, max_prompts: int = 151) -> Dict[str, Any]:
    sys.path.insert(0, "/app")
    from transformers import AutoTokenizer
    from vllm import LLM, SamplingParams
    from vllm.lora.request import LoRARequest

    from VietLawAssist_Cloud_V2.backend.guided_repair import (
        compute_verifiable_reward,
        inspect_answer_defects,
    )
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

    t0 = time.time()
    prompts_data = _load_jsonl(Path("/vol/data/m4/dpo_prompts_m4.jsonl"))[:max_prompts]
    store = CorpusStore(Path("/vol/data/vietlaw_v2.db"))
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)

    sft_ckpt = "/vol/checkpoints/sft_m4_v2" if Path("/vol/checkpoints/sft_m4_v2/adapter_config.json").exists() else "/vol/checkpoints/sft_m4"
    llm = LLM(
        model=BASE_MODEL_ID,
        dtype="half",
        max_model_len=4096,
        gpu_memory_utilization=0.90,
        enforce_eager=True,
        enable_lora=True,
        max_lora_rank=64,
    )
    lora_req = LoRARequest("sft_m4", 1, sft_ckpt)
    sampling = SamplingParams(temperature=0.7, top_p=0.9, max_tokens=1100, n=n_rollouts)

    prompt_texts = [
        tokenizer.apply_chat_template(r["prompt_messages"], tokenize=False, add_generation_prompt=True)
        for r in prompts_data
    ]
    outputs = llm.generate(prompt_texts, sampling, lora_request=lora_req)

    harvested_pairs: List[Dict[str, Any]] = []
    defect_counts = {"unverified_citations": 0, "barem_issues": 0, "lower_reward": 0}

    for row, out in zip(prompts_data, outputs):
        if row.get("abstained"):
            continue
        chosen_reward = compute_verifiable_reward(
            row["chosen"],
            mode=row["mode"],
            store=store,
            symbolic_anchor=row.get("symbolic_anchor"),
        )["total_reward"]

        worst_cand = None
        worst_score = 999.0
        worst_reason = None
        for cand_out in out.outputs:
            vis = re.sub(r"<think>.*?</think>", "", cand_out.text, flags=re.DOTALL).strip()
            if not vis:
                continue
            defects = inspect_answer_defects(
                vis,
                mode=row["mode"],
                store=store,
                symbolic_anchor=row.get("symbolic_anchor"),
            )
            rew = compute_verifiable_reward(
                vis,
                mode=row["mode"],
                store=store,
                symbolic_anchor=row.get("symbolic_anchor"),
            )["total_reward"]
            if defects["unverified_citations"] or defects["barem_issues"] or rew < chosen_reward - 0.12:
                if rew < worst_score:
                    worst_score = rew
                    worst_cand = vis
                    if defects["unverified_citations"]:
                        worst_reason = "unverified_citations"
                    elif defects["barem_issues"]:
                        worst_reason = "barem_issues"
                    else:
                        worst_reason = "lower_reward"

        if worst_cand is not None and worst_reason is not None:
            defect_counts[worst_reason] += 1
            harvested_pairs.append({
                "id": row["id"],
                "mode": row["mode"],
                "prompt_messages": row["prompt_messages"],
                "chosen": row["chosen"],
                "rejected": worst_cand,
                "reject_reason": worst_reason,
                "chosen_reward": chosen_reward,
                "rejected_reward": worst_score,
            })

    store.close()
    out_path = Path("/vol/data/m4/onpolicy_dpo_m4.jsonl")
    with out_path.open("w", encoding="utf-8") as f:
        for p in harvested_pairs:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    vol.commit()

    return {
        "stage": "HARVEST_ONPOLICY_DPO_M4",
        "total_prompts": len(prompts_data),
        "harvested_pairs": len(harvested_pairs),
        "defect_counts": defect_counts,
        "elapsed_sec": round(time.time() - t0, 1),
    }


@app.function(
    name="train_dpo_m4",
    image=train_image,
    gpu="A100-80GB",
    timeout=7200,
    volumes={"/vol": vol},
)
def train_dpo_m4(max_steps: int = 60, beta: float = 0.1, rpo_alpha: float = 0.5) -> Dict[str, Any]:
    import random
    import torch
    import torch.nn.functional as F
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    t0 = time.time()

    dpo_rows = _load_jsonl(Path("/vol/data/m4/onpolicy_dpo_m4.jsonl"))
    if len(dpo_rows) < 20:
        return {"stage": "DPO_M4", "skipped": True, "reason": f"Only {len(dpo_rows)} pairs"}

    sft_ckpt = "/vol/checkpoints/sft_m4_v2" if Path("/vol/checkpoints/sft_m4_v2/adapter_config.json").exists() else "/vol/checkpoints/sft_m4"
    tokenizer = AutoTokenizer.from_pretrained(sft_ckpt, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    encoded_all = [
        x for r in dpo_rows
        if (x := _encode_dpo_pair(tokenizer, r["prompt_messages"], r["chosen"], r["rejected"], max_seq_len=4096)) is not None
    ]
    rng = random.Random(42)
    rng.shuffle(encoded_all)
    split = max(10, int(len(encoded_all) * 0.85))
    train_pairs = encoded_all[:split]
    val_pairs = encoded_all[split:] or encoded_all[:10]

    policy_base = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        device_map={"": 0},
        torch_dtype=torch.bfloat16,
    )
    model = PeftModel.from_pretrained(policy_base, sft_ckpt, is_trainable=True)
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
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=1.5e-5, weight_decay=0.01)
    grad_accum = 8
    step = 0
    idx = 0
    train_indices = list(range(len(train_pairs)))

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
            c_lp, c_avg = _seq_logprob(model, ex["chosen_ids"].unsqueeze(0).cuda(), ex["chosen_labels"].unsqueeze(0).cuda())
            r_lp, _ = _seq_logprob(model, ex["rejected_ids"].unsqueeze(0).cuda(), ex["rejected_labels"].unsqueeze(0).cuda())
            logits = (c_lp - c_ref) - (r_lp - r_ref)
            dpo_loss = -F.logsigmoid(beta * logits)
            nll_loss = -c_avg
            loss = (dpo_loss + rpo_alpha * nll_loss).mean() / grad_accum
            loss.backward()
            batch_loss += float(loss.item())

        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        step += 1
        if step % 10 == 0 or step == max_steps:
            print(f"[DPO-M4] step={step}/{max_steps} loss={batch_loss:.4f} elapsed={round(time.time()-t0, 1)}s", flush=True)

    final_acc, final_margin = _eval_dpo()
    save_dir = Path("/vol/checkpoints/dpo_m4")
    save_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(save_dir))
    tokenizer.save_pretrained(str(save_dir))
    vol.commit()

    return {
        "stage": "DPO_M4",
        "train_pairs": len(train_pairs),
        "val_pairs": len(val_pairs),
        "steps": step,
        "init_pref_acc": init_acc,
        "init_margin": init_margin,
        "final_pref_acc": final_acc,
        "final_margin": final_margin,
        "elapsed_sec": round(time.time() - t0, 1),
    }


@app.local_entrypoint()
def main(step: str = "all"):
    if step == "m4_v2":
        print(json.dumps(train_sft_m4_v2.remote(), indent=2))
        print(json.dumps(harvest_onpolicy_dpo_m4.remote(), indent=2))
        print(json.dumps(train_dpo_m4.remote(), indent=2))
        return
    if step in ("sft", "all"):
        print(json.dumps(train_sft_m4.remote(), indent=2))
    if step in ("harvest", "all"):
        print(json.dumps(harvest_onpolicy_dpo_m4.remote(), indent=2))
    if step in ("dpo", "all"):
        print(json.dumps(train_dpo_m4.remote(), indent=2))
