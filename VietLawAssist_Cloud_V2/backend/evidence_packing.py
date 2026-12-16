"""Pack complete evidence blocks against the pinned Qwen chat token budget."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Protocol

from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle
from VietLawAssist_Cloud_V2.rag.unified import format_unified_context


QWEN_TOKENIZER_REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
QWEN_TEMPLATE_SHA256 = "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
QWEN_ASSET_SHA256 = {
    "tokenizer.json": "c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
    "tokenizer_config.json": "5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583",
}
MAX_WINDOW_TOKENS = 8192
MAX_EVIDENCE_TOKENS = 3072
MAX_SOURCES = 5
DEFAULT_RESERVE_TOKENS = 2048
_SCORING_FIELDS = {"exact_match", "fts_score", "dense_score", "rrf_score", "rerank_score"}


class PackingError(ValueError):
    """A request cannot be sent to the model under the configured evidence policy."""

    def __init__(self, code: str, *, missing_ids: Iterable[str] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.missing_ids = tuple(sorted(set(missing_ids)))


class ChatTokenizer(Protocol):
    @property
    def all_special_tokens(self) -> Sequence[str]: ...

    def encode(self, text: str, *, add_special_tokens: bool) -> Sequence[int]: ...

    def apply_chat_template(
        self, messages: list[dict[str, str]], *, tokenize: bool, add_generation_prompt: bool,
    ) -> Sequence[int]: ...


class QwenChatTokenizer:
    """The exact pinned template and tokenizer for text-only chat, without model weights."""

    def __init__(self, backend: Any, template: Any) -> None:
        self._backend = backend
        self._template = template
        self.all_special_tokens = tuple(
            token.content for token in backend.get_added_tokens_decoder().values() if token.special
        )

    def encode(self, text: str, *, add_special_tokens: bool = False) -> list[int]:
        return self._backend.encode(text, add_special_tokens=add_special_tokens).ids

    def apply_chat_template(
        self, messages: list[dict[str, str]], *, tokenize: bool, add_generation_prompt: bool,
    ) -> list[int] | str:
        rendered = self._template.render(messages=messages, tools=None,
                                         add_generation_prompt=add_generation_prompt)
        return self.encode(rendered, add_special_tokens=False) if tokenize else rendered


def _verified_asset(path: Path) -> bytes:
    try:
        with path.open("rb") as source:
            data = source.read(16 * 1024 * 1024)
    except OSError as error:
        raise PackingError("tokenizer_asset_unavailable") from error
    if hashlib.sha256(data).hexdigest() != QWEN_ASSET_SHA256[path.name]:
        raise PackingError("tokenizer_asset_digest")
    return data


def load_qwen_tokenizer(directory: Path) -> QwenChatTokenizer:
    """Load byte-verified local tokenizer files. The backend makes no network calls."""
    tokenizer_bytes = _verified_asset(Path(directory) / "tokenizer.json")
    config_bytes = _verified_asset(Path(directory) / "tokenizer_config.json")
    template = json.loads(config_bytes)["chat_template"]
    if hashlib.sha256(template.encode("utf-8")).hexdigest() != QWEN_TEMPLATE_SHA256:
        raise PackingError("tokenizer_template_digest")

    try:
        from jinja2.sandbox import ImmutableSandboxedEnvironment
        from tokenizers import Tokenizer
    except ImportError as error:
        raise PackingError("tokenizer_dependencies") from error

    # These whitespace flags match the official Transformers ChatTemplate renderer.
    env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)
    backend = Tokenizer.from_str(tokenizer_bytes.decode("utf-8"))
    return QwenChatTokenizer(backend, env.from_string(template))


def count_prompt_tokens(tokenizer: ChatTokenizer, messages: Sequence[Mapping[str, str]]) -> int:
    """Count the rendered Qwen input, including its generation prompt."""
    if not messages or messages[-1].get("role") != "user":
        raise PackingError("invalid_chat_messages")
    for index, message in enumerate(messages):
        if set(message) != {"role", "content"} or not isinstance(message["content"], str):
            raise PackingError("invalid_chat_messages")
        role = message["role"]
        if role not in ("system", "user", "assistant") or (role == "system" and index):
            raise PackingError("invalid_chat_messages")
        if any(control in message["content"] for control in tokenizer.all_special_tokens):
            raise PackingError("chat_control_in_prompt")
    return len(tokenizer.apply_chat_template(
        [dict(message) for message in messages], tokenize=True, add_generation_prompt=True,
    ))


@dataclass(frozen=True, slots=True)
class PackedEvidence:
    bundle: EvidenceBundle
    messages: list[dict[str, str]]
    kept_ids: tuple[str, ...]
    required_ids: tuple[str, ...]
    dropped_ids: tuple[str, ...]
    evidence_tokens: int
    prompt_tokens: int
    reserve_tokens: int
    window_tokens: int
    solver_law_ids: tuple[str, ...] = ()

    def coverage(self) -> dict[str, object]:
        """Serialization for audit metadata, without private text."""
        return {
            "solver_law_ids": list(self.solver_law_ids),
            "required_total": len(self.required_ids),
            "required_retained": len(self.required_ids),
            "required_ids": list(self.required_ids),
            "kept_ids": list(self.kept_ids),
            "dropped_ids": list(self.dropped_ids),
            "evidence_tokens": self.evidence_tokens,
            "prompt_tokens": self.prompt_tokens,
            "reserve_tokens": self.reserve_tokens,
            "window_tokens": self.window_tokens,
            "tokenizer_revision": QWEN_TOKENIZER_REVISION,
        }


def _unique_docs(docs: Sequence[RetrievedDoc]) -> dict[str, RetrievedDoc]:
    unique: dict[str, RetrievedDoc] = {}
    for doc in docs:
        if not doc.doc_id.strip() or any(char in doc.doc_id for char in "\r\n[]"):
            raise PackingError("invalid_evidence_id")
        known = unique.get(doc.doc_id)
        if known is None:
            unique[doc.doc_id] = doc
            continue
        if doc.model_dump(exclude=_SCORING_FIELDS) != known.model_dump(exclude=_SCORING_FIELDS):
            raise PackingError("conflicting_evidence")
        if doc.exact_match and not known.exact_match:
            unique[doc.doc_id] = doc
    return unique


def _contains_context(messages: list[dict[str, str]], context: str) -> bool:
    for message in messages:
        content = message.get("content", "")
        if context in content:
            return True
        if content.startswith("{"):
            try:
                data = json.loads(content)
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("can_cu_truy_xuat") == context:
                return True
    return False


ModelContextFormatter = Callable[[list[RetrievedDoc], dict], str]


def _evaluate_pack(
    tokenizer: ChatTokenizer,
    bundle: EvidenceBundle,
    docs: list[RetrievedDoc],
    render: Callable[[EvidenceBundle], list[dict[str, str]]],
    *,
    baseline_tokens: int,
    context_for_model: ModelContextFormatter | None,
) -> tuple[EvidenceBundle, list[dict[str, str]], int, int]:
    citations = bundle.telemetry.get("academic_citations") or {}
    academic_citations = {doc.doc_id: citations[doc.doc_id] for doc in docs if doc.doc_id in citations}
    context = format_unified_context(docs, academic_citations)
    selected = bundle.model_copy(update={
        "formatted_context": context,
        "evidence": docs,
        "telemetry": {**bundle.telemetry, "academic_citations": academic_citations},
    })
    if context_for_model is not None:
        context = context_for_model(docs, academic_citations)
    messages = render(selected.model_copy(update={"formatted_context": context}))
    prompt_tokens = count_prompt_tokens(tokenizer, messages)
    if context and not _contains_context(messages, context):
        raise PackingError("render_omits_evidence")
    # Tokenize the full payload as it is sent upstream. Count any added overhead
    # from JSON escaping without discounting the evidence's standalone size.
    evidence_tokens = max(
        len(tokenizer.encode(context, add_special_tokens=False)), prompt_tokens - baseline_tokens,
    ) if context else 0
    return selected, messages, prompt_tokens, evidence_tokens


def pack_evidence(
    tokenizer: ChatTokenizer,
    bundle: EvidenceBundle,
    *,
    required_ids: Iterable[str] = (),
    solver_law_ids: Iterable[str] = (),
    render: Callable[[EvidenceBundle], list[dict[str, str]]],
    reserve_tokens: int = DEFAULT_RESERVE_TOKENS,
    evidence_limit: int = MAX_EVIDENCE_TOKENS,
    window_tokens: int = MAX_WINDOW_TOKENS,
    max_sources: int = MAX_SOURCES,
    context_for_model: ModelContextFormatter | None = None,
) -> PackedEvidence:
    """Preserve mandatory passages and fit the actual request to the serving budget.

    The caller supplies all applicable required sources and a pure renderer for the
    complete messages, including history, solver guidance and any system suffixes.
    An optional formatter may give the model a separate view of the selected passages.
    The returned evidence retains its source text. An optional unit that does not fit is skipped.
    A missing or overflowing required unit blocks generation.
    """
    if not (
        0 < evidence_limit <= MAX_EVIDENCE_TOKENS
        and 0 < reserve_tokens < window_tokens <= MAX_WINDOW_TOKENS
        and 0 < max_sources <= MAX_SOURCES
    ):
        raise PackingError("invalid_budget")
    if bundle.abstain.should_abstain or bundle.missing_citations:
        raise PackingError("evidence_unavailable")

    candidates = _unique_docs(bundle.evidence)
    required = set(required_ids) | set(bundle.telemetry.get("required_evidence_ids") or ())
    required |= {key for key, doc in candidates.items() if doc.exact_match}
    available = {key: doc for key, doc in candidates.items()
                 if doc.content.strip() or (doc.comparison_content or "").strip()}
    if missing := required - available.keys():
        raise PackingError("missing_required_evidence", missing_ids=missing)
    # Top-k bounds automatic retrieval. Only laws from a separately verified
    # solver proof can supplement it. Charge all text against both hard caps.
    solver_laws = set(solver_law_ids)
    if any(key not in available or available[key].doc_type != "article" for key in solver_laws):
        raise PackingError("invalid_solver_law")
    required.update(solver_laws)
    if len(required - solver_laws) > max_sources:
        raise PackingError("required_source_count")

    chosen = [doc for key, doc in available.items() if key in required]
    pending = [doc for key, doc in available.items() if key not in required]
    base_messages = render(bundle.model_copy(update={"formatted_context": "", "evidence": []}))
    baseline_tokens = count_prompt_tokens(tokenizer, base_messages)
    if baseline_tokens + reserve_tokens > window_tokens:
        raise PackingError("base_prompt_budget")

    def evaluate(docs: list[RetrievedDoc]):
        return _evaluate_pack(
            tokenizer, bundle, docs, render, baseline_tokens=baseline_tokens,
            context_for_model=context_for_model,
        )

    packed = evaluate(chosen) if chosen else None
    if packed is not None:
        if packed[3] > evidence_limit:
            raise PackingError("required_evidence_budget")
        if packed[2] + reserve_tokens > window_tokens:
            raise PackingError("required_prompt_budget")

    while pending and len(chosen) < max_sources:
        seen_types = {doc.doc_type for doc in chosen}
        # Try one passage from the other corpus early when both corpora returned
        # relevant candidates. The caller controls candidate relevance and ranking.
        preferred = next(
            (i for i, doc in enumerate(pending) if seen_types and doc.doc_type not in seen_types),
            0,
        )
        doc = pending.pop(preferred)
        try:
            candidate_pack = evaluate([*chosen, doc])
        except PackingError as error:
            if error.code != "chat_control_in_prompt":
                raise
            continue
        if candidate_pack[3] <= evidence_limit and candidate_pack[2] + reserve_tokens <= window_tokens:
            packed = candidate_pack
            chosen.append(doc)

    if packed is None:
        raise PackingError("no_fitting_evidence")
    selected, messages, prompt_tokens, evidence_tokens = packed
    kept = tuple(doc.doc_id for doc in chosen)
    kept_set = set(kept)
    return PackedEvidence(
        bundle=selected,
        messages=messages,
        kept_ids=kept,
        solver_law_ids=tuple(sorted(solver_laws)),
        required_ids=tuple(key for key in kept if key in required),
        dropped_ids=tuple(key for key in candidates if key not in kept_set),
        evidence_tokens=evidence_tokens,
        prompt_tokens=prompt_tokens,
        reserve_tokens=reserve_tokens,
        window_tokens=window_tokens,
    )
