"""Build response-only labels from the pinned Qwen-style chat template."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

IGNORE_INDEX = -100


class TrainingInputError(ValueError):
    """Input cannot contribute a verified training sequence."""


class TokenBudgetError(TrainingInputError):
    def __init__(self, reason: str, observed: int, limit: int):
        self.reason = reason
        super().__init__(f"{reason} budget exceeded: {observed} tokens, limit {limit}")


class ChatTokenizer(Protocol):
    eos_token: str
    eos_token_id: int
    all_special_tokens: Sequence[str]
    all_special_ids: Sequence[int]

    def apply_chat_template(
        self, messages: list[dict[str, str]], *, tokenize: bool, add_generation_prompt: bool,
    ) -> str | list[int]: ...

    def encode(self, text: str, *, add_special_tokens: bool) -> list[int]: ...


@dataclass(frozen=True)
class TokenBudget:
    total: int = 2048
    prompt: int = 1536
    response: int = 512

    def __post_init__(self):
        for value, maximum in ((self.total, 2048), (self.prompt, 1536), (self.response, 512)):
            if type(value) is not int or not 1 <= value <= maximum:
                raise TrainingInputError("invalid token budget")


@dataclass(frozen=True)
class EncodedChat:
    input_ids: tuple[int, ...]
    labels: tuple[int, ...]
    prompt_tokens: int
    supervised_tokens: int

    @property
    def target_ids(self) -> tuple[int, ...]:
        return self.labels[self.prompt_tokens:self.prompt_tokens + self.supervised_tokens]


def _prompt_text(text: str, reserved: Sequence[str]) -> str:
    # Preserve role-like quotations, while keeping literal template control markers out of data.
    for token in sorted(reserved, key=len, reverse=True):
        if token and token in text:
            display = token.replace("<", "＜").replace(">", "＞")
            if display == token:
                raise TrainingInputError("prompt contains a reserved token that cannot be quoted")
            text = text.replace(token, display)
    return text


def _ids(value: object) -> tuple[int, ...]:
    if not isinstance(value, (tuple, list)) or any(type(token) is not int or token < 0 for token in value):
        raise TrainingInputError("tokenizer did not return a flat sequence of token IDs")
    return tuple(value)


def _history_messages(history: object, reserved: Sequence[str]) -> list[dict[str, str]]:
    if not isinstance(history, (list, tuple)) or len(history) % 2:
        raise TrainingInputError("history must contain complete user and assistant pairs")
    messages = []
    for index, message in enumerate(history):
        role = "user" if index % 2 == 0 else "assistant"
        if not isinstance(message, Mapping) or set(message) != {"role", "content"} or message["role"] != role:
            raise TrainingInputError("history messages must alternate between user and assistant")
        content = message["content"]
        if not isinstance(content, str) or not content.strip() or "\0" in content:
            raise TrainingInputError("history message content must be nonempty text")
        messages.append({"role": role, "content": _prompt_text(content, reserved)})
    return messages


def encode_chat(
    tokenizer: ChatTokenizer, *, system: str, user: str, answer: str,
    budget: TokenBudget = TokenBudget(), history: Sequence[Mapping[str, str]] = (),
) -> EncodedChat:
    """Encode one assistant target with optional preceding user and assistant pairs."""
    if any(not isinstance(text, str) or not text.strip() or "\0" in text for text in (system, user, answer)):
        raise TrainingInputError("system, user and target must be nonempty text")
    eos = tokenizer.eos_token
    eos_id = tokenizer.eos_token_id
    if not eos or type(eos_id) is not int or eos_id < 0:
        raise TrainingInputError("tokenizer has no usable EOS")
    reserved = tuple(set(tokenizer.all_special_tokens) | {eos})
    if any(token and token in answer for token in reserved):
        raise TrainingInputError("target contains a reserved token")
    prompt = [
        {"role": "system", "content": _prompt_text(system, reserved)},
        *_history_messages(history, reserved),
        {"role": "user", "content": _prompt_text(user, reserved)},
    ]
    full = [*prompt, {"role": "assistant", "content": answer}]
    prefix_text = tokenizer.apply_chat_template(prompt, tokenize=False, add_generation_prompt=True)
    full_text = tokenizer.apply_chat_template(full, tokenize=False, add_generation_prompt=False)
    if not isinstance(prefix_text, str) or full_text != prefix_text + answer + eos + "\n":
        raise TrainingInputError("unexpected Qwen chat template response boundary")

    prompt_ids = _ids(tokenizer.apply_chat_template(prompt, tokenize=True, add_generation_prompt=True))
    full_ids = _ids(tokenizer.apply_chat_template(full, tokenize=True, add_generation_prompt=False))
    boundary = len(prompt_ids)
    if not prompt_ids or full_ids[:boundary] != prompt_ids:
        raise TrainingInputError("tokenizer changed token IDs across the assistant boundary")

    suffix_ids = full_ids[boundary:]
    stop_count = suffix_ids.count(eos_id)
    if stop_count != 1:
        raise TrainingInputError("expected one response EOS")
    stop = suffix_ids.index(eos_id) + 1
    formatting = _ids(tokenizer.encode("\n", add_special_tokens=False))
    other_special_ids = set(tokenizer.all_special_ids) | {eos_id}
    if stop < 2 or other_special_ids.intersection(suffix_ids[:stop - 1]):
        raise TrainingInputError("target has no trainable text or contains special token IDs")
    if not formatting or suffix_ids[stop:] != formatting or other_special_ids.intersection(formatting):
        raise TrainingInputError("unexpected formatting after response EOS")

    for reason, observed, limit in (
        ("prompt", boundary, budget.prompt),
        ("response", stop, budget.response),
        ("sequence", len(full_ids), budget.total),
    ):
        if observed > limit:
            raise TokenBudgetError(reason, observed, limit)
    return EncodedChat(
        full_ids,
        (IGNORE_INDEX,) * boundary + suffix_ids[:stop] + (IGNORE_INDEX,) * len(formatting),
        boundary,
        stop,
    )


def pad_batch(
    rows: Sequence[EncodedChat], *, pad_token_id: int, side: str = "right",
) -> list[dict[str, list[int]]]:
    if not rows or type(pad_token_id) is not int or pad_token_id < 0 or side not in {"left", "right"}:
        raise TrainingInputError("invalid padding parameters")
    width = max(len(row.input_ids) for row in rows)
    padded = []
    for row in rows:
        length = len(row.input_ids)
        end = row.prompt_tokens + row.supervised_tokens
        if (
            not (0 < row.prompt_tokens < end <= length)
            or row.supervised_tokens < 2
            or len(row.labels) != length
            or row.target_ids != row.input_ids[row.prompt_tokens:end]
            or any(label != IGNORE_INDEX for label in row.labels[:row.prompt_tokens] + row.labels[end:])
        ):
            raise TrainingInputError("inconsistent encoded mask")
        left = width - length if side == "left" else 0
        right = width - length - left
        padded.append({
            "input_ids": [pad_token_id] * left + list(row.input_ids) + [pad_token_id] * right,
            "labels": [IGNORE_INDEX] * left + list(row.labels) + [IGNORE_INDEX] * right,
            "attention_mask": [0] * left + [1] * length + [0] * right,
        })
    return padded
