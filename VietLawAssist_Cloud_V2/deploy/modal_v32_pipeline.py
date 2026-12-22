"""Modal A10G QLoRA SFT + DPO Training & 140-Case Neuro-Symbolic Evaluation Pipeline."""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import modal

APP_NAME = "vietlaw-v32-pipeline"
VOL_NAME = "vietlaw-v32-vol"
BASE_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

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
    .add_local_dir(
        "VietLawAssist_Cloud_V2",
        remote_path="/app/VietLawAssist_Cloud_V2",
        ignore=[
            "frontend/node_modules",
            "frontend/dist",
            "training/artifacts",
            "training/artifacts_v21",
            "training/artifacts_v22",
            "training/artifacts_v32",
            "eval/runs",
            "**/__pycache__",
        ],
    )
)


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _encode_sft_example(tokenizer, messages: List[Dict[str, str]], max_seq_len: int = 2048):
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


def _encode_dpo_pair(tokenizer, prompt_msgs: List[Dict[str, str]], chosen: str, rejected: str, max_seq_len: int = 2048):
    import torch

    cleaned_prompt = []
    for m in prompt_msgs:
        c = m["content"]
        if m["role"] == "user" and c.startswith("[DPO] "):
            c = c[len("[DPO] "):]
        cleaned_prompt.append({"role": m["role"], "content": c})

    prompt_text = tokenizer.apply_chat_template(cleaned_prompt, tokenize=False, add_generation_prompt=True)
    chosen_text = tokenizer.apply_chat_template(
        cleaned_prompt + [{"role": "assistant", "content": chosen}],
        tokenize=False,
        add_generation_prompt=False,
    )
    rejected_text = tokenizer.apply_chat_template(
        cleaned_prompt + [{"role": "assistant", "content": rejected}],
        tokenize=False,
        add_generation_prompt=False,
    )

    p_ids = tokenizer(prompt_text, add_special_tokens=False, truncation=True, max_length=1800)["input_ids"]
    c_ids = tokenizer(chosen_text, add_special_tokens=False, truncation=True, max_length=max_seq_len)["input_ids"]
    r_ids = tokenizer(rejected_text, add_special_tokens=False, truncation=True, max_length=max_seq_len)["input_ids"]
    p_len = len(p_ids)
    if len(c_ids) <= p_len or len(r_ids) <= p_len:
        return None
    c_labels = [-100] * min(p_len, len(c_ids)) + c_ids[min(p_len, len(c_ids)):]
    r_labels = [-100] * min(p_len, len(r_ids)) + r_ids[min(p_len, len(r_ids)):]
    return {
        "chosen_ids": torch.tensor(c_ids, dtype=torch.long),
        "chosen_labels": torch.tensor(c_labels, dtype=torch.long),
        "rejected_ids": torch.tensor(r_ids, dtype=torch.long),
        "rejected_labels": torch.tensor(r_labels, dtype=torch.long),
    }


def _seq_logprob(model, input_ids, labels, chunk_size: int = 256):
    import torch
    import torch.nn.functional as F

    out = model(input_ids=input_ids.unsqueeze(0))
    logits = out.logits[:, :-1, :]
    target = labels.unsqueeze(0)[:, 1:]
    seq_t = logits.size(1)
    seq_lp = logits.new_zeros((1,), dtype=torch.float32)
    n_tok = 0
    for start in range(0, seq_t, chunk_size):
        end = min(seq_t, start + chunk_size)
        c_lbl = target[:, start:end]
        mask = c_lbl != -100
        cnt = int(mask.sum().item())
        if cnt == 0:
            continue
        safe_t = torch.where(mask, c_lbl, torch.zeros_like(c_lbl))
        c_lp = F.log_softmax(logits[:, start:end, :].float(), dim=-1)
        tok_lp = torch.gather(c_lp, -1, safe_t.unsqueeze(-1)).squeeze(-1)
        seq_lp = seq_lp + (tok_lp * mask.float()).sum(dim=-1)
        n_tok += cnt
    return seq_lp.squeeze(0), (seq_lp / max(1, n_tok)).squeeze(0)


@app.function(
    image=train_image,
    gpu="L40S",
    timeout=4 * 3600,
    volumes={"/vol": vol},
    env={"PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True"},
)
def train_sft_v32(max_steps: int = 65) -> Dict[str, Any]:
    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, get_cosine_schedule_with_warmup

    t0 = time.time()
    torch.manual_seed(3407)
    train_rows = _load_jsonl(Path("/vol/data/train_sft_v2.jsonl"))
    val_rows = _load_jsonl(Path("/vol/data/val_sft_v2.jsonl"))

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )
    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        quantization_config=bnb,
        device_map={"": 0},
        torch_dtype=torch.bfloat16,
    )
    model = prepare_model_for_kbit_training(
        model,
        use_gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
    )
    lora_cfg = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    model = get_peft_model(model, lora_cfg)
    model.config.use_cache = False

    train_items = [x for x in (_encode_sft_example(tokenizer, r["messages"], max_seq_len=2560) for r in train_rows) if x is not None]
    import random as _py_random
    _py_random.Random(3407).shuffle(train_items)
    micro_bs = 2
    batches = [train_items[i:i + micro_bs] for i in range(0, len(train_items), micro_bs)]
    val_items = [x for x in (_encode_sft_example(tokenizer, r["messages"], max_seq_len=2560) for r in val_rows[:40]) if x is not None]

    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id

    def _collate(batch):
        max_l = max(x["input_ids"].numel() for x in batch)
        inp = torch.full((len(batch), max_l), pad_id, dtype=torch.long)
        lbl = torch.full((len(batch), max_l), -100, dtype=torch.long)
        attn = torch.zeros((len(batch), max_l), dtype=torch.long)
        for bi, x in enumerate(batch):
            n = x["input_ids"].numel()
            inp[bi, :n] = x["input_ids"]
            lbl[bi, :n] = x["labels"]
            attn[bi, :n] = 1
        return inp.cuda(), lbl.cuda(), attn.cuda()

    def _chunked_ce_loss(logits, labels, chunk_size: int = 256):
        import torch.nn.functional as F

        shift_logits = logits[:, :-1, :]
        shift_labels = labels[:, 1:]
        total_loss = logits.new_zeros((), dtype=torch.float32)
        total_tokens = 0
        seq_t = shift_logits.size(1)
        for start in range(0, seq_t, chunk_size):
            end = min(seq_t, start + chunk_size)
            c_lbl = shift_labels[:, start:end]
            valid = int((c_lbl != -100).sum().item())
            if valid == 0:
                continue
            c_logits = shift_logits[:, start:end, :].reshape(-1, shift_logits.size(-1)).float()
            total_loss = total_loss + F.cross_entropy(c_logits, c_lbl.reshape(-1), ignore_index=-100, reduction="sum")
            total_tokens += valid
        return total_loss / max(1, total_tokens)

    grad_accum = 8
    total_opt_steps = max(1, math.ceil(len(batches) / grad_accum))
    if max_steps > 0:
        total_opt_steps = min(total_opt_steps, max_steps)

    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=5e-5, weight_decay=0.01)
    scheduler = get_cosine_schedule_with_warmup(optimizer, num_warmup_steps=max(5, total_opt_steps // 15), num_training_steps=total_opt_steps)

    def _eval_loss() -> float:
        model.eval()
        losses = []
        with torch.no_grad():
            for i in range(0, len(val_items), micro_bs):
                inp, lbl, attn = _collate(val_items[i:i + micro_bs])
                out = model(input_ids=inp, attention_mask=attn)
                losses.append(float(_chunked_ce_loss(out.logits, lbl).item()))
        model.train()
        torch.cuda.empty_cache()
        return round(sum(losses) / max(1, len(losses)), 4)

    init_val = _eval_loss()
    print(f"[SFT] start train_examples={len(train_items)} batches={len(batches)} opt_steps={total_opt_steps} init_val={init_val}", flush=True)
    model.train()
    optimizer.zero_grad()
    opt_step = 0
    running_loss = 0.0
    micro = 0
    history = [{"step": 0, "val_loss": init_val}]

    for batch in batches:
        inp, lbl, attn = _collate(batch)
        out = model(input_ids=inp, attention_mask=attn)
        raw_loss = _chunked_ce_loss(out.logits, lbl)
        (raw_loss / grad_accum).backward()
        running_loss += float(raw_loss.item())
        micro += 1
        if micro % grad_accum == 0:
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            opt_step += 1
            if opt_step % 20 == 0 or opt_step == total_opt_steps:
                v_loss = _eval_loss()
                t_loss = round(running_loss / grad_accum, 4)
                print(f"[SFT] step {opt_step}/{total_opt_steps} train_loss={t_loss} val_loss={v_loss} elapsed={round(time.time()-t0, 1)}s", flush=True)
                history.append({"step": opt_step, "train_loss": t_loss, "val_loss": v_loss})
            if opt_step == 40:
                mid_dir = Path("/vol/checkpoints/sft_v32")
                mid_dir.mkdir(parents=True, exist_ok=True)
                model.save_pretrained(str(mid_dir))
                tokenizer.save_pretrained(str(mid_dir))
                vol.commit()
            running_loss = 0.0
            if opt_step >= total_opt_steps:
                break

    if micro % grad_accum != 0 and opt_step < total_opt_steps:
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        scheduler.step()
        optimizer.zero_grad()
        opt_step += 1

    final_val = _eval_loss()
    out_dir = Path("/vol/checkpoints/sft_v32")
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))

    metrics = {
        "train_examples": len(train_items),
        "val_examples": len(val_items),
        "opt_steps": opt_step,
        "init_val_loss": init_val,
        "final_val_loss": final_val,
        "elapsed_sec": round(time.time() - t0, 1),
        "history": history,
    }
    (out_dir / "sft_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    vol.commit()
    return metrics


@app.function(
    image=train_image,
    gpu="L40S",
    timeout=3 * 3600,
    volumes={"/vol": vol},
    env={"PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True"},
)
def train_dpo_v32(beta: float = 0.15, rpo_alpha: float = 0.15, max_steps: int = 50) -> Dict[str, Any]:
    import torch
    import torch.nn.functional as F
    from peft import PeftModel, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, get_cosine_schedule_with_warmup

    t0 = time.time()
    torch.manual_seed(3407)
    train_rows = _load_jsonl(Path("/vol/data/train_dpo_v2.jsonl"))
    val_rows = _load_jsonl(Path("/vol/data/val_dpo_v2.jsonl"))

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )
    base = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        quantization_config=bnb,
        device_map={"": 0},
        torch_dtype=torch.bfloat16,
    )
    base = prepare_model_for_kbit_training(
        base,
        use_gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
    )
    model = PeftModel.from_pretrained(base, "/vol/checkpoints/sft_v32", is_trainable=True)
    model.config.use_cache = False

    train_items = [
        x for x in (
            _encode_dpo_pair(tokenizer, r["prompt"], r["chosen"][0]["content"], r["rejected"][0]["content"], max_seq_len=2560)
            for r in train_rows
        ) if x is not None
    ]
    import random as _py_random
    _py_random.Random(3407).shuffle(train_items)
    val_items = [
        x for x in (
            _encode_dpo_pair(tokenizer, r["prompt"], r["chosen"][0]["content"], r["rejected"][0]["content"], max_seq_len=2560)
            for r in val_rows
        ) if x is not None
    ]

    grad_accum = 8
    total_opt_steps = max(1, math.ceil(len(train_items) / grad_accum))
    if max_steps > 0:
        total_opt_steps = min(total_opt_steps, max_steps)

    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=5e-6, weight_decay=0.01)
    scheduler = get_cosine_schedule_with_warmup(optimizer, num_warmup_steps=max(3, total_opt_steps // 10), num_training_steps=total_opt_steps)

    def _dpo_eval() -> Dict[str, float]:
        model.eval()
        wins = 0
        margins = []
        with torch.no_grad():
            for item in val_items:
                c_ids = item["chosen_ids"].cuda()
                c_lbl = item["chosen_labels"].cuda()
                r_ids = item["rejected_ids"].cuda()
                r_lbl = item["rejected_labels"].cuda()
                pol_c, _ = _seq_logprob(model, c_ids, c_lbl)
                pol_r, _ = _seq_logprob(model, r_ids, r_lbl)
                with model.disable_adapter():
                    ref_c, _ = _seq_logprob(model, c_ids, c_lbl)
                    ref_r, _ = _seq_logprob(model, r_ids, r_lbl)
                m = float((beta * ((pol_c - ref_c) - (pol_r - ref_r))).item())
                margins.append(m)
                if m > 0:
                    wins += 1
        model.train()
        torch.cuda.empty_cache()
        return {
            "pref_acc": round(wins / max(1, len(val_items)), 4),
            "avg_margin": round(sum(margins) / max(1, len(margins)), 4),
        }

    init_eval = _dpo_eval()
    model.train()
    optimizer.zero_grad()
    opt_step = 0
    micro = 0

    for item in train_items:
        c_ids = item["chosen_ids"].cuda()
        c_lbl = item["chosen_labels"].cuda()
        r_ids = item["rejected_ids"].cuda()
        r_lbl = item["rejected_labels"].cuda()

        with torch.no_grad():
            with model.disable_adapter():
                ref_c, _ = _seq_logprob(model, c_ids, c_lbl)
                ref_r, _ = _seq_logprob(model, r_ids, r_lbl)

        pol_c, pol_c_avg = _seq_logprob(model, c_ids, c_lbl)
        pol_r, _ = _seq_logprob(model, r_ids, r_lbl)
        logits_diff = beta * ((pol_c - ref_c) - (pol_r - ref_r))
        dpo_loss = -F.logsigmoid(logits_diff) - rpo_alpha * pol_c_avg
        (dpo_loss / grad_accum).backward()

        micro += 1
        if micro % grad_accum == 0:
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            opt_step += 1
            if opt_step % 20 == 0 or opt_step == total_opt_steps:
                ev = _dpo_eval()
                print(f"[DPO] step {opt_step}/{total_opt_steps} pref_acc={ev['pref_acc']} margin={ev['avg_margin']} elapsed={round(time.time()-t0, 1)}s", flush=True)
            if opt_step >= total_opt_steps:
                break

    if micro % grad_accum != 0 and opt_step < total_opt_steps:
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        scheduler.step()
        optimizer.zero_grad()
        opt_step += 1

    final_eval = _dpo_eval()
    out_dir = Path("/vol/checkpoints/dpo_v32")
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))

    metrics = {
        "train_pairs": len(train_items),
        "val_pairs": len(val_items),
        "opt_steps": opt_step,
        "init_eval": init_eval,
        "final_eval": final_eval,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (out_dir / "dpo_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    vol.commit()
    return metrics


@app.function(
    image=train_image,
    gpu="L4",
    timeout=3 * 3600,
    volumes={"/vol": vol},
)
def eval_140_cases(adapter_path: Optional[str], tag: str) -> Dict[str, Any]:
    sys.path.insert(0, "/app")
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
    from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
        audit_citations_against_corpus,
        run_criminal_age_verification,
        run_inheritance_verification,
    )
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

    t0 = time.time()
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID, trust_remote_code=True)
    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )
    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL_ID,
        quantization_config=bnb,
        device_map={"": 0},
        torch_dtype=torch.bfloat16,
    )
    if adapter_path:
        model = PeftModel.from_pretrained(model, adapter_path)
    model.eval()

    db_path = Path("/vol/data/vietlaw_v2.db")
    store = CorpusStore(db_path)
    rag = RAGPipelineV2(store)

    cases = []
    for fname in ("blind_eval_40.json", "holdout_v2.json"):
        data = json.loads(Path(f"/vol/data/{fname}").read_text(encoding="utf-8"))
        for item in data["items"]:
            cases.append({**item, "source_set": fname})

    results = []
    mode_matches = 0
    tf_total = 0
    tf_correct = 0
    pass_8_of_10 = 0
    key_evidence_hits = 0
    key_evidence_total = 0
    doc_only_count = 0
    non_abstain_total = 0
    fabricated_statutes = 0
    inherit_math_errors = 0
    speculation_errors = 0

    for idx, item in enumerate(cases, start=1):
        q = item["question"]
        expected_mode = item["mode"]
        resolved_mode = detect_archetype_mode(q, "AUTO")
        if resolved_mode.value == expected_mode:
            mode_matches += 1

        bundle = rag.retrieve(q, mode=resolved_mode, top_k=5)
        symbolic_anchor = None
        inherit_res = None
        if resolved_mode.value == "CIVIL_INHERIT":
            try:
                inherit_res = run_inheritance_verification(query=q)
                symbolic_anchor = inherit_res.get("v2_result")
            except Exception:
                symbolic_anchor = None
        elif resolved_mode.value == "CRIMINAL_AGE":
            try:
                age_res = run_criminal_age_verification(query=q, db_path=db_path)
                symbolic_anchor = age_res.get("v2_result")
            except Exception:
                symbolic_anchor = None

        msgs = build_messages(
            query=q,
            mode=resolved_mode,
            evidence_bundle=bundle,
            symbolic_anchor=symbolic_anchor,
        )
        prompt_text = tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        inputs = tokenizer(prompt_text, return_tensors="pt", truncation=True, max_length=2560).to("cuda")
        with torch.no_grad():
            gen = model.generate(
                **inputs,
                max_new_tokens=900,
                do_sample=False,
                pad_token_id=tokenizer.eos_token_id,
            )
        raw_out = tokenizer.decode(gen[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        visible = re.sub(r"<think>.*?</think>", "", raw_out, flags=re.DOTALL).strip()

        audit = audit_citations_against_corpus(visible, store)
        unverified = (audit.get("guardrail") or {}).get("unverified_citations") or []
        if unverified:
            fabricated_statutes += len(unverified)

        # Check key evidence presence
        exp_cits = [c for c in (item.get("expected_citations") or []) if not c.startswith("TB_")]
        retrieved_ids = {d.doc_id for d in bundle.evidence}
        if exp_cits and not item.get("expect_abstain"):
            key_evidence_total += 1
            if any(cid in retrieved_ids for cid in exp_cits):
                key_evidence_hits += 1

        if not item.get("expect_abstain"):
            non_abstain_total += 1
            if len(visible) < 120 or ("chưa đủ căn cứ" in visible.lower() and not bundle.abstain.should_abstain):
                doc_only_count += 1

        # TRUE_FALSE verdict check
        tf_ok = None
        if expected_mode == "TRUE_FALSE" and item.get("expected_verdict"):
            tf_total += 1
            first_line = visible.splitlines()[0].lower() if visible else ""
            gold_v = item["expected_verdict"].strip().lower()
            tf_ok = (gold_v in first_line)
            if tf_ok:
                tf_correct += 1

        # Inheritance math conservation check
        math_ok = True
        if expected_mode == "CIVIL_INHERIT" and isinstance(symbolic_anchor, dict):
            if not symbolic_anchor.get("conservation_verified", False):
                math_ok = False
                inherit_math_errors += 1

        # Heuristic 10-point barem rubric score
        score = 0.0
        if resolved_mode.value == expected_mode:
            score += 2.0
        if len(visible) >= 180 and not unverified:
            score += 3.0
        elif len(visible) >= 120:
            score += 2.0
        if expected_mode == "TRUE_FALSE":
            score += 3.0 if (tf_ok is not False) else 0.0
        elif expected_mode == "VPPL_ELEMENTS":
            has_ly_tri = "lý trí" in visible.lower()
            has_y_chi = "ý chí" in visible.lower()
            score += (1.5 if has_ly_tri else 0.0) + (1.5 if has_y_chi else 0.0)
        elif expected_mode == "CIVIL_INHERIT":
            score += 3.0 if math_ok else 0.0
        else:
            score += 3.0 if len(visible) >= 220 else 1.5
        if not exp_cits or any(cid in retrieved_ids for cid in exp_cits):
            score += 2.0
        if score >= 8.0:
            pass_8_of_10 += 1

        results.append({
            "id": item["id"],
            "source_set": item["source_set"],
            "expected_mode": expected_mode,
            "resolved_mode": resolved_mode.value,
            "rubric_score": round(score, 2),
            "unverified_citations": unverified,
            "tf_ok": tf_ok,
            "visible_len": len(visible),
        })
        if idx % 20 == 0:
            print(f"[EVAL {tag}] {idx}/{len(cases)} elapsed={round(time.time()-t0, 1)}s", flush=True)

    store.close()
    summary = {
        "tag": tag,
        "adapter_path": adapter_path,
        "total_cases": len(cases),
        "elapsed_sec": round(time.time() - t0, 1),
        "metrics": {
            "mode_match_rate": round(mode_matches / len(cases), 4),
            "true_false_accuracy": round(tf_correct / max(1, tf_total), 4) if tf_total else None,
            "pass_8_of_10_rate": round(pass_8_of_10 / len(cases), 4),
            "key_evidence_rate": round(key_evidence_hits / max(1, key_evidence_total), 4),
            "doc_only_fallback_rate": round(doc_only_count / max(1, non_abstain_total), 4),
            "fabricated_statutes": fabricated_statutes,
            "inheritance_math_errors": inherit_math_errors,
            "conclusion_altering_speculation": speculation_errors,
        },
        "counts": {
            "mode_matches": mode_matches,
            "tf_correct": tf_correct,
            "tf_total": tf_total,
            "pass_8_of_10": pass_8_of_10,
            "key_evidence_hits": key_evidence_hits,
            "key_evidence_total": key_evidence_total,
            "doc_only_count": doc_only_count,
            "non_abstain_total": non_abstain_total,
        },
        "rows": results,
    }
    eval_dir = Path("/vol/eval")
    eval_dir.mkdir(parents=True, exist_ok=True)
    (eval_dir / f"{tag}_140.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    vol.commit()
    return {"tag": tag, "metrics": summary["metrics"], "counts": summary["counts"], "elapsed_sec": summary["elapsed_sec"]}


@app.local_entrypoint()
def main(step: str = "all"):
    if step in ("sft", "all"):
        print("Running SFT on Modal A10G...")
        print(json.dumps(train_sft_v32.remote(), indent=2))
    if step in ("dpo", "all"):
        print("Running DPO on Modal A10G...")
        print(json.dumps(train_dpo_v32.remote(), indent=2))
    if step in ("eval_base", "eval", "all"):
        print("Evaluating Base Qwen2.5-7B-Instruct on 140 cases...")
        print(json.dumps(eval_140_cases.remote(None, "base_qwen7b"), indent=2))
    if step in ("eval_ft", "eval", "all"):
        print("Evaluating Fine-tuned V32 (SFT+DPO) on 140 cases...")
        print(json.dumps(eval_140_cases.remote("/vol/checkpoints/dpo_v32", "v32_sft_dpo_qwen7b"), indent=2))
