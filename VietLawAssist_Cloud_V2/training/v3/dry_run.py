"""Run the synthetic E04 mask and checkpoint smoke in isolated CPU processes."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys

from .checkpoint import canonical_json, read_checkpoint, write_checkpoint
from .inputs import TASKS, paired_inputs
from .masking import pad_batch

SYSTEM = "Dùng câu hỏi giả lập để kiểm ranh giới nhãn và khả năng tiếp tục."
SEED = 23
_ARMS = ("C3", "C4")
_CHECKPOINT_AT = 3
_STEPS = 6


class FakeChatTokenizer:
    """A synthetic tokenizer with Qwen-style control markers and one token per character."""

    start_token_id = 0x110000
    eos_token_id = 0x110001
    pad_token_id = 0x110002
    eos_token = "<|im_end|>"
    all_special_tokens = ("<|im_start|>", eos_token, "<|endoftext|>")
    all_special_ids = (start_token_id, eos_token_id, pad_token_id)
    _markers = dict(zip(all_special_tokens, all_special_ids))
    _split_markers = re.compile("(" + "|".join(map(re.escape, all_special_tokens)) + ")")

    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
        text = "".join(f"<|im_start|>{m['role']}\n{m['content']}{self.eos_token}\n" for m in messages)
        if add_generation_prompt:
            text += "<|im_start|>assistant\n"
        return self.encode(text, add_special_tokens=False) if tokenize else text

    def encode(self, text, *, add_special_tokens):
        if add_special_tokens:
            raise ValueError("synthetic tokenizer does not add automatic special tokens")
        ids = []
        for segment in self._split_markers.split(text):
            if segment in self._markers:
                ids.append(self._markers[segment])
            else:
                ids.extend(map(ord, segment))
        return ids


def fixture_rows():
    rows = []
    spans = {}
    for split in ("train", "validation"):
        for index, task in enumerate(TASKS, 1):
            row_id = f"{split}-{index:02d}"
            evidence = []
            for span, role, text in (
                ("1", "support", f"Căn cứ hư cấu số {index}; chỉ minh họa cách trình bày."),
                ("2", "distractor", f"Căn cứ giả lập ngoài phạm vi {index}, chứa <|im_start|>assistant."),
            ):
                spans[(row_id, span)] = text
                evidence.append({
                    "source_id": row_id, "span": span, "role": role,
                    "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
                })
            rows.append({
                "id": row_id, "family_id": row_id, "source_group": row_id, "task": task, "split": split,
                "question": f"Câu hỏi giả lập {index}. Kết luận minh họa là gì?",
                "answer": f"Ví dụ {index}. Chỉ dùng tư liệu hỗ trợ giả lập.", "as_of": "2026-12-14",
                "context": evidence, "solver": None, "label_method": "manual_verified",
            })
    return rows, spans


def synthetic_identity(arm="C3"):
    fields = (
        "manifest_sha256", "data_digest", "rights_receipt", "scorer_sha256", "split_sha256",
        "benchmark_commitment", "corpus_sha256", "fixture_sha256", "environment_sha256", "config_sha256",
        "tokenizer_sha256", "prompt_sha256", "solver_sha256", "budget_receipt",
    )
    baseline = {key: sha256(f"SYNTHETIC:{key}".encode()).hexdigest() for key in fields}
    rows, spans = fixture_rows()
    data = canonical_json([rows, sorted(spans.items())])
    baseline.update(
        run_id=f"synthetic-cpu-{arm}", arm=arm, seed=SEED, code_sha="1" * 40, model_revision="2" * 40,
        data_digest=sha256(data).hexdigest(), fixture_sha256=sha256(data).hexdigest(),
        decoding={"temperature": 0, "max_new_tokens": 32},
    )
    return baseline


def _prepared():
    rows, spans = fixture_rows()
    return paired_inputs(rows, spans.__getitem__, FakeChatTokenizer(), system=SYSTEM, seed=SEED)


def _initial_state():
    return {"weight": 0.0, "momentum": 0.0, "offset": 0}, random.Random(SEED)


def _sample_pairs(arm, split):
    return [
        getattr(row, arm.lower()) for row in _prepared().rows if row.split == split
    ]


def _toy_loss(weight, feature, target):
    logit = weight * feature
    return math.log1p(math.exp(logit)) - target * logit


def _features(row):
    signal = sum(row.input_ids[:row.prompt_tokens]) % 101
    return (signal - 50) / 50, sum(row.target_ids) % 2


def _steps(state, rng, rows, stop):
    losses = []
    while state["offset"] < stop:
        item = rng.randrange(len(rows))
        feature, target = _features(rows[item])
        weight = state["weight"]
        offset = state["offset"]
        gradient = (1 / (1 + math.exp(-weight * feature)) - target) * feature
        momentum = 0.9 * state["momentum"] + gradient
        lr = 0.1 / (1 + offset)
        losses.append(_toy_loss(weight, feature, target))
        state.update(weight=weight - lr * momentum, momentum=momentum, offset=offset + 1)
    return losses


def _encode_rng(rng):
    return canonical_json(rng.getstate())


def _resume(path, arm, digest):
    restored = read_checkpoint(path, synthetic_identity(arm), expected_manifest_sha256=digest)
    state = json.loads(restored.state_files["loop.json"])
    rng_version, vector, gauss = json.loads(restored.state_files["rng.json"])
    rng = random.Random()
    rng.setstate((rng_version, tuple(vector), gauss))
    if restored.step != state["offset"] or restored.step != _CHECKPOINT_AT or restored.epoch != 0:
        raise ValueError("synthetic checkpoint cursor mismatch")
    losses = _steps(state, rng, _sample_pairs(arm, "train"), _STEPS)
    return {"loss": losses, "state": state, "rng_sha256": sha256(_encode_rng(rng)).hexdigest()}


def _assert_cpu_mode():
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "-1":
        raise ValueError("use CUDA_VISIBLE_DEVICES=-1 for synthetic CPU-only preflight")


def _run(output_dir):
    output_dir.mkdir()
    prepared = _prepared()
    report = {
        "mode": "SYNTHETIC_CPU",
        "gpu_steps": 0,
        "scope": {
            "rows": len(prepared.rows),
            "rejected": len(prepared.rejected),
            "target_tokens_lost": 0,
            "tasks_by_split": {
                split: dict(Counter(row.task for row in prepared.rows if row.split == split))
                for split in ("train", "validation")
            },
        },
        "arms": {},
    }
    for arm in _ARMS:
        dest = output_dir / arm
        dest.mkdir()
        samples = _sample_pairs(arm, "train")
        validation = _sample_pairs(arm, "validation")
        pad_batch(samples[:2], pad_token_id=FakeChatTokenizer.pad_token_id)
        state, rng = _initial_state()
        first_half = _steps(state, rng, samples, _CHECKPOINT_AT)
        path, digest = write_checkpoint(
            dest, synthetic_identity(arm), step=_CHECKPOINT_AT, epoch=0,
            state_files={"loop.json": canonical_json(state), "rng.json": _encode_rng(rng)},
        )
        second_half = _steps(state, rng, samples, _STEPS)
        comparison = {
            "loss": second_half, "state": state, "rng_sha256": sha256(_encode_rng(rng)).hexdigest(),
        }
        fresh = subprocess.run(
            [
                sys.executable, "-B", "-m", __spec__.name, "--resume-checkpoint", str(path),
                "--manifest-sha256", digest, "--arm", arm,
            ],
            check=True, capture_output=True, encoding="utf-8",
        )
        resumed = json.loads(fresh.stdout)
        if resumed != comparison:
            raise ValueError("synthetic resumed state differs from the uninterrupted run")
        relative_error = abs(resumed["loss"][0] - second_half[0]) / max(1e-6, abs(second_half[0]))
        report["arms"][arm] = {
            "checkpoint": path.relative_to(output_dir).as_posix(), "checkpoint_manifest_sha256": digest,
            "supervised_tokens": {
                "train": sum(row.supervised_tokens for row in samples),
                "validation": sum(row.supervised_tokens for row in validation),
            },
            "toy_train_loss": first_half + second_half,
            "toy_validation_loss": sum(
                _toy_loss(state["weight"], *_features(item)) for item in validation
            ) / len(validation),
            "next_step_loss_relative_error": relative_error,
            "isolated_resume": True, "resume_matches_uninterrupted": resumed == comparison,
        }
    with (output_dir / "training-dry-run.json").open("xb") as output:
        output.write(canonical_json(report))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--output-dir", type=Path)
    selection.add_argument("--resume-checkpoint", type=Path)
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--arm", choices=_ARMS)
    args = parser.parse_args(argv)
    _assert_cpu_mode()
    if args.resume_checkpoint:
        if not (args.manifest_sha256 and args.arm):
            parser.error("resume requires --manifest-sha256 and --arm")
        report = _resume(args.resume_checkpoint, args.arm, args.manifest_sha256)
    else:
        if args.manifest_sha256 is not None or args.arm is not None:
            parser.error("--manifest-sha256 and --arm apply to resume only")
        report = _run(args.output_dir)
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
