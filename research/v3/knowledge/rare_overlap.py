"""Find shared rare five-word sequences without exposing text or fingerprints."""

from collections import defaultdict
from collections.abc import Iterator
from hashlib import sha256
from itertools import combinations

from .exclusions import grams, normalize
import unicodedata

MAX_ANSWER_FREQUENCY = 3


def _unexcluded_segments(
    answer: str,
    exclusions: list[tuple[int, int, str, str]],
    approved: set[tuple[str, str]],
) -> Iterator[str]:
    spans = []
    for proof in exclusions:
        if not isinstance(proof, tuple) or len(proof) != 4:
            continue
        start, end, kind, digest = proof
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(answer)
            or kind not in ("law", "rubric")
            or not isinstance(digest, str)
            or (kind, digest) not in approved
        ):
            continue
        try:
            raw = answer[start:end].encode("utf-8")
        except UnicodeEncodeError:
            continue
        if sha256(raw).hexdigest() == digest:
            spans.append((start, end))

    cursor = 0
    for start, end in sorted(spans):
        if cursor < start:
            yield answer[cursor:start]
        cursor = max(cursor, end)
    if cursor < len(answer):
        yield answer[cursor:]


def answer_segments(answer, proofs, approved):
    """Keep offsets in the original text. Remove format codes only after slicing."""
    for segment in _unexcluded_segments(answer, proofs, approved):
        clean = "".join(c for c in segment if unicodedata.category(c) != "Cf")
        tokens = normalize(clean)
        if tokens:
            yield tokens


def find_overlaps(
    answers: list[str],
    exclusions: dict[int, list[tuple[int, int, str, str]]],
    approved: set[tuple[str, str]],
    *,
    open_count: int | None = None,
) -> set[tuple[int, int]]:
    """Return index pairs sharing a five-word sequence in two or three answers.

    Count each answer once per sequence. The fixed ceiling keeps repeated
    formulaic phrases from producing large groups of candidate pairs and still
    flags a phrase copied into as many as three answers, even in a small corpus.
    Sequence normalization matches the existing K08 tokenizer. All frequencies
    are computed after exclusions.

    Treat the caller's approved law and rubric digests as the policy allowlist.
    Check Unicode codepoint offsets and SHA-256 against the exact raw UTF-8
    slice before normalization. Invalid proofs leave the text in the scan.
    Tokenize each surviving segment independently so a sequence never spans
    an excluded region. Only ordered, zero-based index pairs leave this call.
    """
    # In custody, determine rarity separately in the two inventories.
    # Adding a reference must never suppress an existing open signal.
    if open_count is None:
        open_count = len(answers)
    if type(open_count) is not int or not 0 <= open_count <= len(answers):
        raise ValueError("invalid inventory boundary")
    postings = defaultdict(lambda: ([], []))
    for index, answer in enumerate(answers):
        answer_grams = set()
        for segment in answer_segments(answer, exclusions.get(index, []), approved):
            answer_grams.update(grams(segment))
        for gram in answer_grams:
            indices = postings[gram][int(index >= open_count)]
            # Retain at most one index above the ceiling to mark common phrases.
            if len(indices) <= MAX_ANSWER_FREQUENCY:
                indices.append(index)

    pairs = set()
    for left, right in postings.values():
        for indices in (left, right):
            if 2 <= len(indices) <= MAX_ANSWER_FREQUENCY:
                pairs.update(combinations(indices, 2))
        if max(len(left), len(right)) <= MAX_ANSWER_FREQUENCY:
            pairs.update((i,j) for i in left for j in right)
    return pairs
