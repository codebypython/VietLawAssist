"""Transform validated, in-memory release rows into paired C3/C4 training inputs."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
import re

from .masking import ChatTokenizer, EncodedChat, TokenBudget, TokenBudgetError, TrainingInputError, encode_chat

TASKS = (
    "QPPL_STRUCTURE", "QHPL_STRUCTURE", "VPPL_ELEMENTS", "CIVIL_INHERIT",
    "CRIMINAL_AGE", "TRUE_FALSE", "GENERAL_THEORY", "FREE_CHAT",
)
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
SpanId = tuple[str, str]
SpanResolver = Callable[[SpanId], str]


@dataclass(frozen=True)
class Evidence:
    key: SpanId
    text: str
    role: str


@dataclass(frozen=True)
class PairedRow:
    row_id: str
    family: str
    task: str
    split: str
    c3: EncodedChat
    c4: EncodedChat
    support: tuple[SpanId, ...]
    c3_selected: tuple[SpanId, ...]
    c4_selected: tuple[SpanId, ...]


@dataclass(frozen=True)
class RejectedRow:
    row_id: str
    task: str
    split: str
    reason: str


@dataclass(frozen=True)
class InputPairs:
    rows: tuple[PairedRow, ...]
    rejected: tuple[RejectedRow, ...]


def _ordering(seed: int, row_id: str, *key: str) -> bytes:
    value = json.dumps([seed, row_id, *key], ensure_ascii=False, separators=(",", ":"))
    return sha256(value.encode("utf-8")).digest()


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and ID.fullmatch(value) is not None


def _get_evidence(context: object, resolve_span: SpanResolver) -> list[Evidence]:
    if not isinstance(context, list):
        raise TrainingInputError("context must be an array of evidence spans")
    result = []
    seen = set()
    for entry in context:
        if not isinstance(entry, Mapping):
            raise TrainingInputError("evidence entry must be an object")
        source = entry.get("source_id")
        span = entry.get("span")
        role = entry.get("role")
        digest = entry.get("text_sha256")
        if (
            not _valid_id(source) or not isinstance(span, str) or not span.strip()
            or role not in ("support", "distractor")
            or not isinstance(digest, str) or not SHA256.fullmatch(digest)
        ):
            raise TrainingInputError("incomplete evidence locator or digest")
        key = (source, span)
        if key in seen:
            raise TrainingInputError("duplicate evidence span")
        seen.add(key)
        try:
            text = resolve_span(key)
        except LookupError as exc:
            raise TrainingInputError("evidence span is absent from the pinned snapshot") from exc
        if not isinstance(text, str) or not text.strip() or sha256(text.encode("utf-8")).hexdigest() != digest:
            raise TrainingInputError("evidence digest does not match the pinned span")
        result.append(Evidence(key, text, role))
    return result


def _prompt(row: Mapping[str, object], evidence: list[Evidence]) -> str:
    question = row.get("question")
    if not isinstance(question, str) or not question.strip():
        raise TrainingInputError("question must be nonempty")
    as_of = row.get("as_of")
    try:
        parsed = date.fromisoformat(as_of)
    except (TypeError, ValueError) as exc:
        raise TrainingInputError("as_of must be a calendar date") from exc
    if as_of != parsed.isoformat():
        raise TrainingInputError("as_of must use YYYY-MM-DD")
    # Cite stable identities while withholding support/distractor tags and gold task annotations.
    blocks = [f"Câu hỏi: {question}\nNgày áp dụng: {as_of}"]
    if evidence:
        blocks.append("Tư liệu:\n" + "\n\n".join(
            f"[{source} / {span}]\n{item.text}" for item in evidence for source, span in (item.key,)
        ))
    method = row.get("label_method")
    if method not in ("manual_verified", "solver_verified", "auto_verified", "spot_checked"):
        raise TrainingInputError("training row has no verified label method")
    solver = row.get("solver")
    if solver is None and method == "solver_verified":
        raise TrainingInputError("solver-verified label is missing its solver result")
    if solver is not None:
        if not isinstance(solver, Mapping) or not isinstance(solver.get("result"), dict) or not solver["result"]:
            raise TrainingInputError("solver context is missing its locked result")
        version = solver.get("version")
        if not isinstance(version, str) or not version.strip():
            raise TrainingInputError("solver context is missing its version")
        receipt = solver.get("verification_receipt")
        if not isinstance(receipt, str) or not SHA256.fullmatch(receipt):
            raise TrainingInputError("solver context is missing the verification receipt")
        try:
            rendered = json.dumps(solver["result"], ensure_ascii=False, sort_keys=True, allow_nan=False)
        except (ValueError, TypeError) as exc:
            raise TrainingInputError("solver result is not valid JSON") from exc
        blocks.append("Kết quả phép tính đã kiểm:\n" + rendered)
    return "\n\n".join(blocks)


def _history(row: Mapping[str, object]) -> tuple:
    """Use the previous turns of a transcript whose final pair matches the row."""
    if "messages" not in row:
        return ()
    messages = row["messages"]
    if not isinstance(messages, list) or len(messages) < 2 or len(messages) % 2:
        raise TrainingInputError("messages must contain complete user and assistant pairs")
    if messages[-2:] != [
        {"role": "user", "content": row.get("question")},
        {"role": "assistant", "content": row.get("answer")},
    ]:
        raise TrainingInputError("messages must end with the row question and answer")
    return tuple(messages[:-2])


def paired_inputs(
    rows: Iterable[Mapping[str, object]], resolve_span: SpanResolver, tokenizer: ChatTokenizer,
    *, system: str, seed: int, budget: TokenBudget = TokenBudget(),
) -> InputPairs:
    if type(seed) is not int or seed < 0:
        raise TrainingInputError("seed must be a nonnegative integer")
    prepared = []
    rejected = []
    ids = set()
    families = {}
    groups = {}
    for row in rows:
        row_id, family, source_group, task, split = (
            row.get(name) for name in ("id", "family_id", "source_group", "task", "split")
        )
        if split not in ("train", "validation"):
            raise TrainingInputError("only train and validation splits can reach the training transform")
        if not all(_valid_id(v) for v in (row_id, family, source_group)) or task not in TASKS:
            raise TrainingInputError("invalid row ID, family, source group or task")
        if row_id in ids:
            raise TrainingInputError("duplicate training row ID")
        ids.add(row_id)
        if families.setdefault(family, split) != split or groups.setdefault(source_group, split) != split:
            raise TrainingInputError("family or source group crosses the train and validation split")

        history = _history(row)
        evidence = _get_evidence(row.get("context"), resolve_span)
        support = [item for item in evidence if item.role == "support"]
        distractors = sorted(
            (item for item in evidence if item.role == "distractor"),
            key=lambda item: _ordering(seed, row_id, *item.key),
        )
        if distractors and not support:
            raise TrainingInputError("distractor-only context provides no supporting evidence")
        # The first candidate has up to two approved distractors. A budget failure
        # may remove whole distractors. Supporting spans and the target stay intact.
        distractors = distractors[:2]
        try:
            c3 = encode_chat(
                tokenizer, system=system, user=_prompt(row, support), answer=row.get("answer"),
                budget=budget, history=history,
            )
            for count in range(len(distractors), -1, -1):
                selected = (
                    sorted([*support, *distractors[:count]], key=lambda item: _ordering(seed, row_id, *item.key))
                    if count else support
                )
                try:
                    c4 = encode_chat(
                        tokenizer, system=system, user=_prompt(row, selected), answer=row.get("answer"),
                        budget=budget, history=history,
                    )
                    break
                except TokenBudgetError:
                    if count == 0:
                        raise
        except TokenBudgetError as exc:
            rejected.append(RejectedRow(row_id, task, split, exc.reason))
            continue
        if c3.target_ids != c4.target_ids:
            raise TrainingInputError("paired arms produced different target token IDs")
        support_keys = tuple(item.key for item in support)
        prepared.append(PairedRow(
            row_id, family, task, split, c3, c4, support_keys, support_keys, tuple(item.key for item in selected),
        ))
    return InputPairs(tuple(prepared), tuple(rejected))
