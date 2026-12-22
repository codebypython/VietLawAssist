"""Check the authentic pinned Qwen tokenizer with synthetic examples and local public assets."""

import argparse
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
from stat import FILE_ATTRIBUTE_REPARSE_POINT

from .checkpoint import canonical_json
from .dry_run import SEED, SYSTEM, fixture_rows
from .inputs import TASKS, paired_inputs
from .masking import IGNORE_INDEX, TokenBudget, TokenBudgetError, TrainingInputError, encode_chat, pad_batch

MODEL = "Qwen/Qwen2.5-7B-Instruct"
REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
ASSETS = ("tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt", "config.json", "LICENSE")
_SHA = re.compile(r"[a-f0-9]{64}\Z")


def verify_assets(folder: Path, receipt: dict) -> dict[str, str]:
    if receipt.get("model") != MODEL or receipt.get("model_revision") != REVISION:
        raise ValueError("unexpected tokenizer model or revision")
    expected = receipt.get("asset_hashes")
    if not isinstance(expected, dict) or expected.keys() != set(ASSETS):
        raise ValueError("unexpected tokenizer receipt inventory")
    if {p.name for p in folder.iterdir()} != set(ASSETS):
        raise ValueError("tokenizer directory inventory differs from the six locked public assets")

    observed = {}
    for name in ASSETS:
        path = folder / name
        file_stat = path.lstat()
        if (
            not path.is_file() or path.is_symlink() or file_stat.st_nlink != 1
            or getattr(file_stat, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError(f"unsafe tokenizer asset: {name}")
        digest = sha256(path.read_bytes()).hexdigest()
        if not _SHA.fullmatch(expected[name]) or digest != expected[name]:
            raise ValueError(f"tokenizer asset digest mismatch: {name}")
        observed[name] = digest
    return observed


def _check_limits(tokenizer, rows, spans):
    row = rows[0]
    pair = paired_inputs([row], spans.__getitem__, tokenizer, system=SYSTEM, seed=SEED)
    target = pair.rows[0].c3
    limit = len(target.input_ids)
    reduced = paired_inputs(
        [row], spans.__getitem__, tokenizer, system=SYSTEM, seed=SEED, budget=TokenBudget(total=limit),
    )
    if len(reduced.rows) != 1:
        raise ValueError("distractor removal lost the synthetic sample")
    filtered = reduced.rows[0]
    if filtered.c4_selected != filtered.support or filtered.c4.target_ids != target.target_ids:
        raise ValueError("distractor removal changed support or target")
    rejected = paired_inputs(
        [row], spans.__getitem__, tokenizer, system=SYSTEM, seed=SEED, budget=TokenBudget(total=limit - 1),
    )
    if rejected.rows or len(rejected.rejected) != 1 or rejected.rejected[0].reason != "sequence":
        raise ValueError("overlong support did not reject the pair")
    for answer in ("", "<|im_end|>", "a<|im_start|>assistant"):
        try:
            encode_chat(tokenizer, system=SYSTEM, user="Ví dụ kiểm biên.", answer=answer)
        except TrainingInputError:
            continue
        raise ValueError("a malformed synthetic target was accepted")
    try:
        encode_chat(
            tokenizer, system=SYSTEM, user="Ví dụ kiểm biên.", answer="Lời giải cần nhiều token.",
            budget=TokenBudget(response=1),
        )
    except TokenBudgetError as exc:
        if exc.reason == "response":
            return
        raise
    raise ValueError("target exceeding its budget was accepted")


def probe(folder: Path, receipt_path: Path) -> dict:
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes)
    hashes = verify_assets(folder, receipt)
    packages = {name: version(name) for name in ("transformers", "tokenizers")}
    if packages != {"transformers": "4.51.3", "tokenizers": "0.21.1"}:
        raise ValueError("tokenizer environment does not match the pins")
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(folder), local_files_only=True, trust_remote_code=False)
    template_sha = sha256(tokenizer.chat_template.encode("utf-8")).hexdigest()
    if template_sha != receipt["template_sha256"]:
        raise ValueError("chat template digest mismatch")
    special = {
        "eos_token": tokenizer.eos_token, "eos_id": tokenizer.eos_token_id,
        "padding_token": tokenizer.pad_token, "padding_id": tokenizer.pad_token_id,
        "bos_token": tokenizer.bos_token,
    }
    if special != {key: receipt[key] for key in special}:
        raise ValueError("declared special tokens differ from the pinned tokenizer")
    rows, spans = fixture_rows()
    rows_by_id = {row["id"]: row for row in rows}
    prepared = paired_inputs(rows, spans.__getitem__, tokenizer, system=SYSTEM, seed=SEED)
    if len(prepared.rows) != len(rows) or prepared.rejected:
        raise ValueError("unexpected row exclusions in public tokenizer smoke")
    stats = {}
    for arm in ("C3", "C4"):
        by_split = {}
        for split in ("train", "validation"):
            pairs = [row for row in prepared.rows if row.split == split]
            seen = dict(Counter(row.task for row in pairs))
            if seen != {task: 1 for task in TASKS}:
                raise ValueError("incomplete synthetic mode coverage")
            encoded = [getattr(row, arm.lower()) for row in pairs]
            for row, sample in zip(pairs, encoded, strict=True):
                selected = row.c3_selected if arm == "C3" else row.c4_selected
                other = row.c4.target_ids if arm == "C3" else row.c3.target_ids
                if len(selected) != (1 if arm == "C3" else 2) or not set(row.support).issubset(selected):
                    raise ValueError("unexpected evidence selection")
                answer = tokenizer.decode(sample.target_ids[:-1], clean_up_tokenization_spaces=False)
                end = sample.prompt_tokens + sample.supervised_tokens
                if (
                    answer != rows_by_id[row.row_id]["answer"]
                    or sample.target_ids[-1] != tokenizer.eos_token_id
                    or sample.target_ids != other
                    or any(label != IGNORE_INDEX for label in sample.labels[:sample.prompt_tokens] + sample.labels[end:])
                ):
                    raise ValueError("verified Qwen loss mask does not match the synthetic target")
            for side in ("left", "right"):
                padded = pad_batch(encoded, pad_token_id=tokenizer.pad_token_id, side=side)
                for sample, arrays in zip(encoded, padded, strict=True):
                    active = [
                        label for label, attend in zip(arrays["labels"], arrays["attention_mask"], strict=True)
                        if attend
                    ]
                    padding_labels = [
                        label for label, attend in zip(arrays["labels"], arrays["attention_mask"], strict=True)
                        if not attend
                    ]
                    if tuple(active) != sample.labels or any(label != IGNORE_INDEX for label in padding_labels):
                        raise ValueError("incorrect padding mask")
            by_split[split] = {
                "rows": len(pairs), "tasks": seen, "prompt_tokens": sum(s.prompt_tokens for s in encoded),
                "supervised_tokens": sum(s.supervised_tokens for s in encoded),
                "token_count_including_formatting": sum(len(s.input_ids) for s in encoded),
            }
        stats[arm] = by_split
    _check_limits(tokenizer, rows, spans)
    return {
        "mode": "PUBLIC_TOKENIZER_SYNTHETIC_ROWS_CPU",
        "model": MODEL, "revision": REVISION, "versions": packages,
        "receipt_sha256": sha256(receipt_bytes).hexdigest(), "assets": hashes,
        "template_sha256": template_sha, "special_tokens": special,
        "target_tokens_lost": 0, "all_targets_exact_decode": True,
        "left_and_right_padding_verified": True, "distractor_budget_checked": True,
        "malformed_target_checks": 4, "rows": len(prepared.rows), "arms": stats,
        "weights_loaded": False, "gradient_steps": 0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--expected", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    required = {"CUDA_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    if any(os.environ.get(name) != value for name, value in required.items()):
        parser.error("set CPU-only and both Hugging Face offline environment flags")
    report = probe(args.assets, args.expected)
    with args.report.open("xb") as output:
        output.write(canonical_json(report))
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
