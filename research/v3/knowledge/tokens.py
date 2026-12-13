"""CPU preflight for paired C3/C4 examples with pinned Qwen tokenization."""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .cpu_lock import file_sha256

MODEL = "Qwen/Qwen2.5-7B-Instruct"
REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
TEMPLATE_SHA256 = "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
ASSET_HASHES = {
    "tokenizer.json": "c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
    "tokenizer_config.json": "5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583",
    "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    "merges.txt": "599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3",
    "config.json": "7463bb0ea78315365e6c6b74de4e73bbcc8359dfb0c5a737584e077d42c0b03c",
    "LICENSE": "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e",
}
IGNORE = -100


class TokenError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Evidence:
    id: str
    text: str
    required: bool = False


@dataclass(frozen=True, slots=True)
class Limits:
    total: int = 2048
    prompt: int = 1536
    response: int = 512


@dataclass(frozen=True, slots=True)
class MaskedExample:
    input_ids: tuple[int, ...]
    labels: tuple[int, ...]
    attention_mask: tuple[int, ...]
    prefix_tokens: int
    eos_index: int
    loss_tokens: int
    kept_evidence: tuple[str, ...]
    dropped_evidence: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Pair:
    c3: MaskedExample
    c4: MaskedExample


def load_tokenizer(directory: Path):
    """Load only byte-verified public tokenizer data, using no model runtime."""
    from transformers import Qwen2TokenizerFast

    directory = Path(directory)
    if {path.name for path in directory.iterdir()} != set(ASSET_HASHES):
        raise TokenError("TOKENIZER_ASSET_INVENTORY")
    for name, expected in ASSET_HASHES.items():
        path = directory / name
        if (
            path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x0400
            or not path.is_file() or file_sha256(path) != expected
        ):
            raise TokenError("TOKENIZER_ASSET_DIGEST")
    tokenizer = Qwen2TokenizerFast.from_pretrained(
        str(directory), local_files_only=True, model_max_length=32768,
    )
    serialized = tokenizer.chat_template.encode("utf-8")
    if hashlib.sha256(serialized).hexdigest() != TEMPLATE_SHA256:
        raise TokenError("TEMPLATE_DIGEST")
    if tokenizer.eos_token != "<|im_end|>" or tokenizer.pad_token != "<|endoftext|>":
        raise TokenError("SPECIAL_TOKEN_CONFIGURATION")
    return tokenizer


def _validate_texts(tokenizer, texts: list[str]) -> None:
    controls = set(tokenizer.all_special_tokens)
    added = tokenizer.backend_tokenizer.get_added_tokens_decoder()
    controls.update(value.content for value in added.values() if value.special)
    for text in texts:
        if not isinstance(text, str) or not text.strip() or not unicodedata.is_normalized("NFC", text):
            raise TokenError("NFC_NONEMPTY_TEXT_REQUIRED")
        if any(control in text for control in controls):
            raise TokenError("SPECIAL_TOKEN_IN_TEXT")


def _encoding(tokenizer, messages: list[dict], generation: bool) -> tuple[int, ...]:
    return tuple(tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=generation))


def _mask(tokenizer, prefix_messages, target, evidence, limits) -> MaskedExample:
    prompt_ids = _encoding(tokenizer, prefix_messages, generation=True)
    all_ids = _encoding(tokenizer, prefix_messages + [{"role": "assistant", "content": target}], generation=False)
    prefix_count = len(prompt_ids)
    if all_ids[:prefix_count] != prompt_ids:
        raise TokenError("TOKEN_PREFIX_MISMATCH")
    remainder = all_ids[prefix_count:]
    if remainder.count(tokenizer.eos_token_id) != 1:
        raise TokenError("RESPONSE_EOS_MISMATCH")
    eos_index = prefix_count + remainder.index(tokenizer.eos_token_id)
    response_ids = all_ids[prefix_count:eos_index]
    if not response_ids or tokenizer.decode(response_ids, clean_up_tokenization_spaces=False) != target:
        raise TokenError("RESPONSE_TEXT_MISMATCH")
    if set(response_ids) & set(tokenizer.all_special_ids):
        raise TokenError("SPECIAL_TOKEN_IN_TARGET")
    after_eos = all_ids[eos_index + 1:]
    if after_eos and tokenizer.decode(after_eos, clean_up_tokenization_spaces=False) != "\n":
        raise TokenError("RESPONSE_SUFFIX_MISMATCH")
    if len(response_ids) + 1 > limits.response:
        raise TokenError("TARGET_BUDGET")
    if prefix_count + len(after_eos) > limits.prompt:
        raise TokenError("PROMPT_BUDGET")
    if len(all_ids) > limits.total:
        raise TokenError("SEQUENCE_BUDGET")
    labels = (IGNORE,) * prefix_count + response_ids + (tokenizer.eos_token_id,) + (IGNORE,) * len(after_eos)
    return MaskedExample(
        all_ids, labels, (1,) * len(all_ids), prefix_count, eos_index, len(response_ids) + 1,
        tuple(block.id for block in evidence),
    )


def preflight_pair(
    tokenizer, *, system: str, question: str, target: str, c4_evidence: list[Evidence],
    history: tuple[tuple[str, str], ...] = (), limits: Limits = Limits(),
) -> Pair:
    """Render one approved target against the same question and history for both arms.

    The caller supplies the frozen C4 evidence order. In that order, optional
    blocks appearing later are removed first when budgets overflow. Required
    blocks and public facts are indivisible. Any failure rejects the pair.
    """
    if (
        not 0 < limits.total <= 2048 or not 0 < limits.prompt <= 1536
        or not 0 < limits.response <= 512
    ):
        raise TokenError("INVALID_BUDGET")
    if not all(role == ("user" if i % 2 == 0 else "assistant") for i, (role, _) in enumerate(history)) or len(history) % 2:
        raise TokenError("INVALID_CHAT_HISTORY")
    ids = [block.id for block in c4_evidence]
    if len(set(ids)) != len(ids):
        raise TokenError("DUPLICATE_EVIDENCE_ID")
    if any(not re.fullmatch(r"[A-Za-z0-9_:@./-]+", key) for key in ids):
        raise TokenError("INVALID_EVIDENCE_ID")
    if sum(not block.required for block in c4_evidence) > 2:
        raise TokenError("TOO_MANY_DISTRACTORS")
    _validate_texts(tokenizer, [system, question, target] + [value for _, value in history] + [
        block.text for block in c4_evidence
    ])

    def encode(blocks):
        content = question if not blocks else (
            question + "\n\nCăn cứ\n" + "\n\n".join(f"[{block.id}]\n{block.text}" for block in blocks)
        )
        messages = [{"role": "system", "content": system}]
        messages.extend({"role": role, "content": value} for role, value in history)
        messages.append({"role": "user", "content": content})
        return _mask(tokenizer, messages, target, blocks, limits)

    c3 = encode([block for block in c4_evidence if block.required])
    remaining = list(c4_evidence)
    dropped: list[str] = []
    while True:
        try:
            c4 = encode(remaining)
            break
        except TokenError as error:
            if error.code not in {"PROMPT_BUDGET", "SEQUENCE_BUDGET"}:
                raise
            for index in range(len(remaining) - 1, -1, -1):
                if not remaining[index].required:
                    dropped.append(remaining.pop(index).id)
                    break
            else:
                raise
    if c3.input_ids[c3.prefix_tokens:c3.eos_index + 1] != c4.input_ids[c4.prefix_tokens:c4.eos_index + 1]:
        raise TokenError("ARM_TARGET_MISMATCH")
    return Pair(c3, replace(c4, dropped_evidence=tuple(dropped)))


def pad_example(example: MaskedExample, *, pad_token: int, size: int, side: str) -> MaskedExample:
    count = size - len(example.input_ids)
    if count < 0 or size > 2048 or side not in {"left", "right"}:
        raise TokenError("INVALID_PADDING")
    ids, labels, attention = (pad_token,) * count, (IGNORE,) * count, (0,) * count
    if side == "left":
        return replace(
            example, input_ids=ids + example.input_ids, labels=labels + example.labels,
            attention_mask=attention + example.attention_mask, eos_index=count + example.eos_index,
            prefix_tokens=count + example.prefix_tokens,
        )
    return replace(
        example, input_ids=example.input_ids + ids, labels=example.labels + labels,
        attention_mask=example.attention_mask + attention,
    )


def probe_tokenizer(assets: Path) -> dict:
    tokenizer = load_tokenizer(assets)
    pair = preflight_pair(
        tokenizer, system="Đây là ví dụ tổng hợp.", question="Cần hỏi dữ kiện gì?",
        target="Cần hỏi ngày xảy ra sự kiện.",
        c4_evidence=[
            Evidence("fixture.1", "Áp dụng theo ngày xảy ra sự kiện.", required=True),
            Evidence("fixture.2", "Thông tin thêm về hồ sơ."),
        ],
    )
    arms = {}
    for name, row in (("C3", pair.c3), ("C4", pair.c4)):
        padded = pad_example(row, pad_token=tokenizer.pad_token_id, size=160, side="right")
        arms[name] = {
            "prompt_tokens": row.prefix_tokens, "loss_tokens": row.loss_tokens,
            "response_tokens_including_eos": row.loss_tokens,
            "format_tokens_after_eos": len(row.input_ids) - row.eos_index - 1,
            "padding_tokens": padded.attention_mask.count(0),
            "total_unpadded_tokens": len(row.input_ids), "target_cut": False,
            "required_spans_retained": "fixture.1" in row.kept_evidence,
        }
    return {
        "model": MODEL, "model_revision": REVISION, "asset_hashes": dict(ASSET_HASHES),
        "template_sha256": TEMPLATE_SHA256, "eos_token": tokenizer.eos_token,
        "eos_id": tokenizer.eos_token_id, "padding_token": tokenizer.pad_token,
        "padding_id": tokenizer.pad_token_id, "bos_token": tokenizer.bos_token,
        "arms": arms, "fixture": "synthetic-public-k05.1", "target_verification": "exact_decode",
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(probe_tokenizer(args.assets), indent=2, ensure_ascii=False))
