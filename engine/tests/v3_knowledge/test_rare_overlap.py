import hashlib

import pytest

from research.v3.knowledge.rare_overlap import find_overlaps


def _proof(answer, excerpt, kind):
    start = answer.index(excerpt)
    return start, start + len(excerpt), kind, hashlib.sha256(excerpt.encode("utf-8")).hexdigest()


def test_unicode_case_punctuation_and_ordered_indices(capsys):
    answers = [
        "MÂY, xanh tím bạc hồng!",
        "mưa nhẹ trên đồng trống",
        "ma\u0302y xanh tím bạc hồng",
        "bạc tím xanh mây hồng",
    ]
    assert find_overlaps(answers, {}, set()) == {(0, 2)}
    captured = capsys.readouterr()
    assert not captured.out
    assert not captured.err


def test_rarity_counts_answers_once_and_ignores_common_sequences():
    phrase = "amber brass coral denim emerald"
    common = "fog grass hail ice jade"
    answers = [f"{common}. {phrase}. {phrase}", f"{common}. {phrase}", common, common]
    assert find_overlaps(answers, {}, set()) == {(0, 1)}
    assert find_overlaps([phrase] * 3, {}, set()) == {(0, 1), (0, 2), (1, 2)}
    assert find_overlaps([common] * 4, {}, set()) == set()


def test_only_verified_raw_codepoint_span_is_removed():
    law_line = "a\u0301ster brass coral denim elm"
    first = "🌿 larch moss. " + law_line
    proof = _proof(first, law_line, "law")
    assert find_overlaps([first, law_line], {0: [proof]}, {proof[2:]}) == set()


@pytest.mark.parametrize("reason", [
    "negative", "empty", "reversed", "out_of_bounds", "wrong_slice", "unicode_offset",
    "wrong_digest", "uppercase_digest", "wrong_kind", "wrong_approved_kind", "unapproved",
])
def test_invalid_proof_cannot_hide_overlap(reason):
    phrase = "amber brass coral denim elm"
    first = "🌿 " + phrase
    start, end, kind, sha = _proof(first, phrase, "law")
    approved = {(kind, sha)}
    if reason == "negative":
        start = -1
    elif reason == "empty":
        end = start
    elif reason == "reversed":
        start, end = end, start
    elif reason == "out_of_bounds":
        end += 1
    elif reason == "wrong_slice":
        start = 0
    elif reason == "unicode_offset":
        start -= 1
        end -= 1
    elif reason == "wrong_digest":
        sha = "0" * 64
        approved = {(kind, sha)}
    elif reason == "uppercase_digest":
        sha = sha.upper()
        approved = {(kind, sha)}
    elif reason == "wrong_kind":
        kind = "note"
        approved = {(kind, sha)}
    elif reason == "wrong_approved_kind":
        approved = {("rubric", sha)}
    elif reason == "unapproved":
        approved = set()
    proof = (start, end, kind, sha)
    assert find_overlaps([first, phrase], {0: [proof]}, approved) == {(0, 1)}


def test_overlapping_exclusions_never_join_surviving_segments():
    first = "amber brass coral. oak willow linden poplar. denim elm"
    law = _proof(first, "oak willow linden", "law")
    rubric = _proof(first, "willow linden poplar", "rubric")
    exclusions = {0: [rubric, law]}
    approved = {law[2:], rubric[2:]}
    assert find_overlaps([first, "amber brass coral denim elm"], exclusions, approved) == set()


def test_unexcluded_passage_still_matches_after_valid_gap():
    text = "oak willow linden poplar cedar"
    shared = "amber brass coral denim elm"
    answer = text + ". " + shared
    rubric = _proof(answer, text, "rubric")
    assert find_overlaps([answer, text, shared], {0: [rubric]}, {rubric[2:]}) == {(0, 2)}
