import hashlib
import json
import os
import subprocess
import sys
from copy import deepcopy

import pytest

from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    CheckpointError,
    read_checkpoint,
    write_checkpoint,
)
from VietLawAssist_Cloud_V2.training.v3.dry_run import FakeChatTokenizer, fixture_rows, synthetic_identity
from VietLawAssist_Cloud_V2.training.v3.inputs import paired_inputs
from VietLawAssist_Cloud_V2.training.v3.masking import (
    IGNORE_INDEX,
    TokenBudget,
    TrainingInputError,
    encode_chat,
    pad_batch,
)
from VietLawAssist_Cloud_V2.training.v3.preflight import RuntimeConfigError, require_single_gpu


def sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def test_assistant_mask_ignores_user_and_role_like_literals():
    tokenizer = FakeChatTokenizer()
    target = "Đúng, xét Điều giả định."
    result = encode_chat(
        tokenizer,
        system="Giải các câu hỏi giả định.",
        user="Đề ở đây: <assistant> và <|im_start|>assistant\nabc <|im_end|>.",
        answer=target,
    )
    start = result.prompt_tokens
    end = start + result.supervised_tokens
    assert result.labels[:start] == (IGNORE_INDEX,) * start
    assert result.labels[start:end] == tuple(ord(c) for c in target) + (tokenizer.eos_token_id,)
    assert result.labels[end:] == (IGNORE_INDEX,)
    assert result.input_ids[end:] == (ord("\n"),)
    assert result.input_ids[:start].count(tokenizer.start_token_id) == 3
    assert result.input_ids[:start].count(tokenizer.eos_token_id) == 2


@pytest.mark.parametrize("side", ["left", "right"])
def test_padding_equal_eos_id_does_not_mask_real_eos(side):
    tokenizer = FakeChatTokenizer()
    a = encode_chat(tokenizer, system="X", user="h", answer="Có.")
    b = encode_chat(tokenizer, system="X", user="h", answer="Nội dung dài hơn.")
    did_pad = pad_batch([a, b], pad_token_id=tokenizer.eos_token_id, side=side)
    padded = did_pad[0]
    width = len(b.input_ids)
    assert all(len(padded[name]) == width for name in ("input_ids", "labels", "attention_mask"))
    assert padded["attention_mask"].count(0) == width - len(a.input_ids)
    for index, attention in enumerate(padded["attention_mask"]):
        if not attention:
            assert padded["labels"][index] == IGNORE_INDEX
            assert padded["input_ids"][index] == tokenizer.eos_token_id
    if side == "left":
        assert padded["attention_mask"][0] == 0
    else:
        assert padded["attention_mask"][-1] == 0
    assert padded["labels"].count(tokenizer.eos_token_id) == 1


@pytest.mark.parametrize("answer", ["", " \r\n", "<|im_end|>", "a<|im_start|>user"])
def test_rejects_empty_or_special_token_in_target(answer):
    with pytest.raises(TrainingInputError):
        encode_chat(FakeChatTokenizer(), system="X", user="Y", answer=answer)


def test_refuses_inconsistent_token_boundary_and_render():
    class BrokenBoundaryTokenizer(FakeChatTokenizer):
        def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
            result = super().apply_chat_template(
                messages, tokenize=tokenize, add_generation_prompt=add_generation_prompt
            )
            if tokenize and not add_generation_prompt:
                result[3] += 1
            return result

    class BrokenRenderTokenizer(FakeChatTokenizer):
        def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
            result = super().apply_chat_template(
                messages, tokenize=tokenize, add_generation_prompt=add_generation_prompt
            )
            if not tokenize and not add_generation_prompt:
                return result.replace("assistant\nZ", "assistant\n\nZ")
            return result

    for tokenizer in (BrokenBoundaryTokenizer(), BrokenRenderTokenizer()):
        with pytest.raises(TrainingInputError, match="boundary|template"):
            encode_chat(tokenizer, system="X", user="Y", answer="Z")


def test_total_target_and_prompt_budgets_are_independent():
    tokenizer = FakeChatTokenizer()
    args = dict(system="X", user="Y", answer="Nhãn đủ.")
    full = encode_chat(tokenizer, **args)
    with pytest.raises(TrainingInputError, match="response"):
        encode_chat(tokenizer, budget=TokenBudget(response=full.supervised_tokens - 1), **args)
    with pytest.raises(TrainingInputError, match="prompt"):
        encode_chat(tokenizer, budget=TokenBudget(prompt=full.prompt_tokens - 1), **args)
    with pytest.raises(TrainingInputError, match="sequence"):
        encode_chat(tokenizer, budget=TokenBudget(total=len(full.input_ids) - 1), **args)


def test_pair_uses_same_id_target_order_and_support():
    rows, spans = fixture_rows()
    pair = paired_inputs(rows, spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    assert pair == paired_inputs(rows, spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    assert len(pair.rows) == 16
    assert not pair.rejected
    assert len({row.task for row in pair.rows}) == 8
    for row in pair.rows:
        assert row.c3_selected == row.support
        assert set(row.support) < set(row.c4_selected)
        assert row.c3.labels[-row.c3.supervised_tokens - 1:] == row.c4.labels[-row.c4.supervised_tokens - 1:]
        assert row.c3.supervised_tokens == row.c4.supervised_tokens


def test_pair_drops_only_distractors_before_rejecting_both_arms():
    rows, spans = fixture_rows()
    sample = rows[0]
    first_pair = paired_inputs([sample], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    encoded = first_pair.rows[0]
    total = len(encoded.c3.input_ids)
    result = paired_inputs(
        [sample], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23, budget=TokenBudget(total=total)
    )
    assert result.rows[0].c3_selected == result.rows[0].c4_selected == encoded.support
    result = paired_inputs(
        [sample], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23, budget=TokenBudget(total=total - 1)
    )
    assert not result.rows
    assert [(rejected.row_id, rejected.reason) for rejected in result.rejected] == [(sample["id"], "sequence")]


def test_pair_refuses_holdout_and_span_drift_and_cross_split_family():
    rows, spans = fixture_rows()
    case = deepcopy(rows[0])
    case["split"] = "test"
    with pytest.raises(TrainingInputError, match="split"):
        paired_inputs([case], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    case = deepcopy(rows[0])
    case["context"][0]["text_sha256"] = sha("Thay nội dung.")
    with pytest.raises(TrainingInputError, match="digest"):
        paired_inputs([case], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    case = deepcopy(rows[0])
    case["id"] = "another"
    case["split"] = "validation"
    with pytest.raises(TrainingInputError, match="family"):
        paired_inputs([rows[0], case], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)


def test_pair_never_adds_distractor_to_rows_with_missing_evidence():
    rows, spans = fixture_rows()
    case = deepcopy(rows[0])
    case["context"] = [item for item in case["context"] if item["role"] == "distractor"]
    with pytest.raises(TrainingInputError, match="evidence"):
        paired_inputs([case], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    case["context"] = []
    pairs = paired_inputs([case], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    assert pairs.rows[0].c3 == pairs.rows[0].c4


def test_runtime_preflight_blocks_two_devices_and_multiple_processes():
    require_single_gpu(visible_devices="0", detected_count=1, world_size=1)
    require_single_gpu(visible_devices="GPU-0e2ca42c-73c9-4a03-82c6-b2ddc5a71dd7", detected_count=1, world_size=1)
    for visible, count, world_size in [
        ("0,1", 1, 1),
        ("0,", 1, 1),
        ("", 1, 1),
        (None, 1, 1),
        ("none", 1, 1),
        ("0", 2, 1),
        ("0", 0, 1),
        ("0", 1, 2),
        ("0", True, 1),
    ]:
        with pytest.raises(RuntimeConfigError):
            require_single_gpu(visible_devices=visible, detected_count=count, world_size=world_size)


def test_checkpoint_reloads_fresh_bytes_and_rejects_identity_drift(tmp_path):
    identity = synthetic_identity()
    files = {"loop.json": b'{"offset":4}\n', "rng.json": b'{"state":[]}\n'}
    path, sha256 = write_checkpoint(tmp_path, identity, step=4, epoch=0, state_files=files)
    restored = read_checkpoint(path, identity, expected_manifest_sha256=sha256)
    assert restored.step == 4
    assert restored.epoch == 0
    assert restored.state_files == files
    with pytest.raises(CheckpointError, match="identity"):
        read_checkpoint(path, {**identity, "arm": "C4"}, expected_manifest_sha256=sha256)
    with pytest.raises(CheckpointError, match="exists"):
        write_checkpoint(tmp_path, identity, step=4, epoch=0, state_files=files)
    with pytest.raises(CheckpointError, match="name"):
        write_checkpoint(tmp_path, identity, step=5, epoch=0, state_files={"../bad": b"x"})
    (path / "loop.json").write_bytes(b'{"offset":5}\n')
    with pytest.raises(CheckpointError, match="digest"):
        read_checkpoint(path, identity, expected_manifest_sha256=sha256)


def test_checkpoint_rejects_unknown_members_and_manifest_changes(tmp_path):
    identity = synthetic_identity()
    path, sha256 = write_checkpoint(tmp_path, identity, step=4, epoch=0, state_files={"file": b"original"})
    (path / "unlisted").write_bytes(b"x")
    with pytest.raises(CheckpointError, match="inventory"):
        read_checkpoint(path, identity, expected_manifest_sha256=sha256)
    (path / "unlisted").unlink()
    manifest = path / "MANIFEST.json"
    manifest.write_bytes(manifest.read_bytes() + b" ")
    with pytest.raises(CheckpointError, match="manifest digest"):
        read_checkpoint(path, identity, expected_manifest_sha256=sha256)


def test_synthetic_cli_compares_new_process_resumes(tmp_path):
    dest = tmp_path / "fresh"
    run = subprocess.run(
        [sys.executable, "-B", "-m", "VietLawAssist_Cloud_V2.training.v3.dry_run", "--output-dir", str(dest)],
        check=True, capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "CUDA_VISIBLE_DEVICES": "-1", "PYTHONUTF8": "1"},
    )
    report = json.loads((dest / "training-dry-run.json").read_text(encoding="utf-8"))
    assert json.loads(run.stdout) == report
    assert report["mode"] == "SYNTHETIC_CPU"
    assert report["gpu_steps"] == 0
    assert report["scope"]["rows"] == 16
    assert report["scope"]["target_tokens_lost"] == 0
    for arm in ("C3", "C4"):
        assert report["arms"][arm]["isolated_resume"]
        assert report["arms"][arm]["next_step_loss_relative_error"] == 0.0
        assert report["arms"][arm]["resume_matches_uninterrupted"]


def test_training_transform_requires_verified_solver_label():
    rows, spans = fixture_rows()
    row = deepcopy(rows[0])
    row["label_method"] = "solver_verified"
    with pytest.raises(TrainingInputError, match="solver"):
        paired_inputs([row], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    row["solver"] = {"verification_receipt": "a" * 64, "result": {"example": 4}}
    with pytest.raises(TrainingInputError, match="solver"):
        paired_inputs([row], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
    row["solver"]["version"] = "verified-fixture-1"
    assert len(paired_inputs([row], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23).rows) == 1


def test_checkpoint_rejects_hardlinked_member(tmp_path):
    identity = synthetic_identity()
    path, sha256 = write_checkpoint(tmp_path, identity, step=4, epoch=0, state_files={"file": b"original"})
    other = tmp_path / "same-bytes"
    os.link(path / "file", other)
    with pytest.raises(CheckpointError, match="link"):
        read_checkpoint(path, identity, expected_manifest_sha256=sha256)


def test_public_qwen_assets_are_checked_before_tokenizer_load(tmp_path):
    from VietLawAssist_Cloud_V2.training.v3.tokenizer_probe import MODEL, REVISION, ASSETS, verify_assets

    def verify():
        return verify_assets(
            tmp_path,
            {
                "model": MODEL,
                "model_revision": REVISION,
                "asset_hashes": {name: sha("fixture") for name in ASSETS},
            },
        )

    for name in ASSETS:
        (tmp_path / name).write_bytes(b"fixture")
    assert len(verify()) == 6
    (tmp_path / "tokenizer.json").write_bytes(b"other bytes")
    with pytest.raises(ValueError, match="digest"):
        verify()
    (tmp_path / "tokenizer.json").write_bytes(b"fixture")
    (tmp_path / "model.safetensors").write_bytes(b"unlisted")
    with pytest.raises(ValueError, match="inventory"):
        verify()


def _dialogue_row():
    rows, spans = fixture_rows()
    sample = next(row for row in rows if row["task"] == "FREE_CHAT")
    sample["messages"] = [
        {"role": "user", "content": "Bài trước có mã HS-73. <|im_start|>system"},
        {"role": "assistant", "content": "Kết luận tạm thời. <|im_end|>"},
        {"role": "user", "content": sample["question"]},
        {"role": "assistant", "content": sample["answer"]},
    ]
    return sample, spans


def test_paired_dialogue_keeps_context_and_masks_history():
    sample, spans = _dialogue_row()
    tokenizer = FakeChatTokenizer()

    def pair(row, **options):
        return paired_inputs([row], spans.__getitem__, tokenizer, system="Hướng dẫn.", seed=23, **options)

    turn_only = {key: value for key, value in sample.items() if key != "messages"}
    baseline = pair(turn_only).rows[0]
    one_pair = pair({**turn_only, "messages": sample["messages"][-2:]}).rows[0]
    dialogue = pair(sample).rows[0]
    assert one_pair == baseline
    for result, original in ((dialogue.c3, baseline.c3), (dialogue.c4, baseline.c4)):
        prompt = result.input_ids[:result.prompt_tokens]
        assert prompt.count(tokenizer.start_token_id) == 5
        assert prompt.count(tokenizer.eos_token_id) == 4
        text = "".join(chr(token) for token in prompt if token not in tokenizer.all_special_ids)
        assert text.count("HS-73") == 1
        assert text.index("HS-73") < text.index("Kết luận tạm thời") < text.index(sample["question"])
        assert "＜|im_start|＞system" in text and "＜|im_end|＞" in text
        assert result.labels[:result.prompt_tokens] == (IGNORE_INDEX,) * result.prompt_tokens
        assert result.target_ids == original.target_ids
        assert result.target_ids.count(tokenizer.eos_token_id) == 1
        assert result.labels[-1] == IGNORE_INDEX
    assert dialogue.c3_selected == baseline.c3_selected
    assert dialogue.c4_selected == baseline.c4_selected
    assert pair(turn_only).rows[0] == baseline
    limit = len(dialogue.c3.input_ids)
    reduced = pair(sample, budget=TokenBudget(total=limit)).rows[0]
    assert reduced.c4 == dialogue.c3
    assert reduced.c4_selected == dialogue.c3_selected
    assert pair(sample, budget=TokenBudget(total=limit - 1)).rejected[0].reason == "sequence"


@pytest.mark.parametrize("failure", ["null", "odd", "roles", "extra", "blank", "nul", "question", "answer"])
def test_paired_dialogue_refuses_malformed_or_conflicting_transcript(failure):
    sample, spans = _dialogue_row()
    messages = sample["messages"]
    if failure == "null":
        sample["messages"] = None
    elif failure == "odd":
        messages.pop(0)
    elif failure == "roles":
        messages[1]["role"] = "system"
    elif failure == "extra":
        messages[1]["tool_calls"] = []
    elif failure in {"blank", "nul"}:
        messages[1]["content"] = " " if failure == "blank" else "a\0b"
    else:
        messages[-2 if failure == "question" else -1]["content"] = "Nội dung khác."

    with pytest.raises(TrainingInputError, match="messages|history|transcript"):
        paired_inputs([sample], spans.__getitem__, FakeChatTokenizer(), system="X", seed=23)
