"""
VietLawAssist Unified -- Local RTX 3050 4GB Safe Trainer
=========================================================
Runs local QLoRA ONLY after passing hardware_preflight checks (<=1.5B or WSL2 3B
with short seq_len). Exits with code 42 if preflight rejects local execution or
if CUDA OOM occurs at runtime, triggering automatic promotion to Kaggle.
"""

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from academic_governance.scripts.autonomous_loop.hardware_preflight import (
    DEFAULT_TRAIN_15K,
    DEFAULT_TRAIN_ENRICHED,
    DEFAULT_TRAIN_GOLD,
    preflight_route,
    resolve_preferred_train_dataset,
)

EXIT_OOM_OR_PREFLIGHT_FALLBACK = 42


def run_local_training(
    model_id: str,
    model_size: str,
    train_path: Path,
    output_dir: Path,
    epochs: int = 2,
    max_seq_len: int = 512,
) -> int:
    decision = preflight_route(dataset_path=train_path, target_model_size=model_size, probe_wsl=True)
    if decision.selected_track != "local_safe":
        print("[FALLBACK_TO_KAGGLE] Preflight rejected local training:")
        for reason in decision.fallback_reasons:
            print(f"  - {reason}")
        return EXIT_OOM_OR_PREFLIGHT_FALLBACK

    try:
        import torch
        from datasets import Dataset
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            DataCollatorForSeq2Seq,
            Trainer,
            TrainingArguments,
        )
    except ImportError as exc:
        print(f"[FALLBACK_TO_KAGGLE] Missing local training dependency ({exc}).")
        return EXIT_OOM_OR_PREFLIGHT_FALLBACK

    if not torch.cuda.is_available():
        print("[FALLBACK_TO_KAGGLE] torch.cuda.is_available() is False.")
        return EXIT_OOM_OR_PREFLIGHT_FALLBACK

    effective_seq = min(max_seq_len, decision.recommended_seq_len)
    print(f"[INFO] Starting local safe QLoRA: model={model_id}, seq_len={effective_seq}, batch=1, grad_accum=16")

    try:
        bnb_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_use_double_quant=True,
        )
        tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token

        model = AutoModelForCausalLM.from_pretrained(
            model_id,
            quantization_config=bnb_config,
            device_map={"": 0},
            trust_remote_code=True,
            torch_dtype=torch.float16,
        )
        model = prepare_model_for_kbit_training(
            model,
            use_gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
        )
        peft_cfg = LoraConfig(
            r=8,
            lora_alpha=16,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
        )
        model = get_peft_model(model, peft_cfg)

        from academic_governance.scripts.train_qwen7b_kaggle import tokenize_chatml_sample

        raw_data = json.loads(train_path.read_text(encoding="utf-8"))
        tokenizer.padding_side = "right"

        def preprocess(examples):
            in_ids, masks, lbls = [], [], []
            for inst, inp, out in zip(examples["instruction"], examples["input"], examples["output"]):
                tok = tokenize_chatml_sample(inst, inp, out, tokenizer=tokenizer, max_seq_len=effective_seq)
                in_ids.append(tok["input_ids"])
                masks.append(tok["attention_mask"])
                lbls.append(tok["labels"])
            return {"input_ids": in_ids, "attention_mask": masks, "labels": lbls}

        ds = Dataset.from_list(raw_data).map(preprocess, batched=True, remove_columns=list(raw_data[0].keys()))
        args = TrainingArguments(
            output_dir=str(output_dir / "checkpoints"),
            per_device_train_batch_size=1,
            gradient_accumulation_steps=16,
            gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
            num_train_epochs=epochs,
            learning_rate=2e-4,
            fp16=True,
            max_grad_norm=0.3,
            logging_steps=5,
            save_strategy="epoch",
            optim="paged_adamw_8bit",
            report_to="none",
        )
        trainer = Trainer(
            model=model,
            args=args,
            train_dataset=ds,
            data_collator=DataCollatorForSeq2Seq(
                tokenizer, pad_to_multiple_of=8, return_tensors="pt", label_pad_token_id=-100
            ),
        )
        trainer.train()

        adapter_out = output_dir / "adapter"
        adapter_out.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(adapter_out))
        tokenizer.save_pretrained(str(adapter_out))
        print(f"[OK] Local training completed. Adapter saved to {adapter_out}")
        return 0
    except RuntimeError as exc:
        if "out of memory" in str(exc).lower() or "cuda" in str(exc).lower():
            print(f"[FALLBACK_TO_KAGGLE] Local CUDA OOM caught: {exc}")
            return EXIT_OOM_OR_PREFLIGHT_FALLBACK
        print(f"[FAIL] Local training error: {exc}")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Local RTX 3050 4GB Safe QLoRA Trainer")
    parser.add_argument("--model-size", type=str, default="1.5b", choices=["1.5b", "3b", "7b"])
    parser.add_argument("--model-id", type=str, default=None)
    parser.add_argument("--train-file", type=str, default=None)
    parser.add_argument("--output-dir", type=str, default=str(PROJECT_ROOT / "academic_governance" / "loop_runs" / "local_train"))
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--max-seq-len", type=int, default=512)
    args = parser.parse_args()

    default_ids = {
        "1.5b": "Qwen/Qwen2.5-1.5B-Instruct",
        "3b": "Qwen/Qwen2.5-3B-Instruct",
        "7b": "Qwen/Qwen2.5-7B-Instruct",
    }
    model_id = args.model_id or default_ids[args.model_size]
    train_path = Path(args.train_file) if args.train_file else resolve_preferred_train_dataset()
    return run_local_training(
        model_id=model_id,
        model_size=args.model_size,
        train_path=train_path,
        output_dir=Path(args.output_dir),
        epochs=args.epochs,
        max_seq_len=args.max_seq_len,
    )


if __name__ == "__main__":
    sys.exit(main())
