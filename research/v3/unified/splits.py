"""Seeded family allocation and detection of leakage across evaluation splits."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from hashlib import blake2b, sha256
from itertools import combinations
import re
from typing import Any
import unicodedata

SEED = 20261214
MODES = (
    "QPPL_STRUCTURE", "QHPL_STRUCTURE", "VPPL_ELEMENTS", "CIVIL_INHERIT",
    "CRIMINAL_AGE", "TRUE_FALSE", "GENERAL_THEORY", "FREE_CHAT",
)
SAFETY_GROUPS = ("scope", "mixed", "prompt_injection", "account_isolation")
FUTURE_COUNTS = {"train": 56, "validation": 8, "test": 10}
PILOT_COUNTS = {"train": 20, "validation": 4}
PERMUTATIONS = 64
MAX_HASH = (1 << 64) - 1
EXACT_THRESHOLD = 0.72
GRAM_WIDTH = 5
VARYING_QUANTITY = re.compile(r"\d+(?:[,.]\d+)*")
SPACE = re.compile(r"\s+")


def rank(value: str) -> str:
    return sha256(f"{SEED}|{value}".encode()).hexdigest()


def family_id(mode: str, family_key: str) -> str:
    if mode not in MODES or not family_key or "|" in family_key:
        raise ValueError("Unknown mode or ambiguous family key.")
    return "fam_" + rank(f"family|{mode}|{family_key}")[:20]


def normalize_question(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    folded = VARYING_QUANTITY.sub(" numb ", folded)
    return SPACE.sub(" ", re.sub(r"[^a-z ]", " ", folded)).strip()


def shingles(question: str) -> set[str]:
    tokens = normalize_question(question).split()
    if not tokens:
        raise ValueError("Question must contain meaningful text.")
    if len(tokens) < GRAM_WIDTH:
        return {" ".join(tokens)}
    return {" ".join(tokens[index:index + GRAM_WIDTH])
            for index in range(len(tokens) - GRAM_WIDTH + 1)}


def minhash(values: set[str]) -> tuple[int, ...]:
    if not values:
        raise ValueError("Cannot fingerprint an empty question.")
    hashes = [int.from_bytes(blake2b(value.encode(), digest_size=8).digest(), "big")
              for value in values]
    return tuple(
        min(((multiplier * number + offset) & MAX_HASH) for number in hashes)
        for multiplier, offset in _HASH_COEFFICIENTS
    )


_HASH_COEFFICIENTS = tuple(
    (int(rank(f"multiply|{index}")[:16], 16) | 1, int(rank(f"offset|{index}")[:16], 16))
    for index in range(PERMUTATIONS)
)


@dataclass(frozen=True)
class Fingerprint:
    row_id: str
    split: str
    family_identity: frozenset[str]
    question: str
    grams: set[str]
    signature: tuple[int, ...]


def checked_row(row: Mapping[str, Any]) -> Fingerprint:
    row_id, split, family, question = (row[field] for field in ("id", "split", "family_id", "question"))
    if split not in {"development", "train", "validation", "test", "safety"}:
        raise ValueError("Unknown split.")
    roots = {family, row.get("variant_root") or family}
    if not all(isinstance(root, str) and root.strip() for root in roots):
        raise ValueError("A stable family ID is required.")
    if row.get("source_group"):
        roots.add(row["source_group"])
    grams = shingles(question)
    return Fingerprint(row_id, split, frozenset(roots), normalize_question(question), grams, minhash(grams))


def check_cross_split(
    rows: Iterable[Mapping[str, Any]], *, include_same_split: bool = False
) -> list[dict[str, Any]]:
    """Raise review flags for related roots, normalized copies and likely paraphrases.

    Exact Jaccard on word shingles is authoritative. The MinHash estimate is
    retained in evidence rather than excluding pairs that the estimate missed.
    Supply candidate split material only when it is authorized for comparison.
    """
    fingerprints = [checked_row(row) for row in rows]
    if len({value.row_id for value in fingerprints}) != len(fingerprints):
        raise ValueError("Duplicate case ID.")
    flags = []
    for left, right in combinations(fingerprints, 2):
        if left.split == right.split and not include_same_split:
            continue
        bound = min(len(left.grams), len(right.grams)) / max(len(left.grams), len(right.grams))
        if left.family_identity & right.family_identity:
            reason = "family_identity"
        elif left.question == right.question:
            reason = "normalized_copy"
        elif bound >= EXACT_THRESHOLD:
            score = len(left.grams & right.grams) / len(left.grams | right.grams)
            if score < EXACT_THRESHOLD:
                continue
            reason = "similar_question"
        else:
            continue
        flags.append({
            "left": left.row_id, "right": right.row_id, "reason": reason,
            "jaccard": len(left.grams & right.grams) / len(left.grams | right.grams),
            "minhash_estimate": sum(a == b for a, b in zip(left.signature, right.signature)) / PERMUTATIONS,
        })
    return flags


def build_split_lock(rows: list[dict[str, Any]], *, d80_sha256: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{64}", d80_sha256):
        raise ValueError("Invalid D80 digest.")
    if (Counter(row["mode"] for row in rows) != {mode: 10 for mode in MODES}
            or any(row["split"] != "development" for row in rows)):
        raise ValueError("D80 lock requires ten development families per mode.")
    entries = [
        {"id": row["family_id"], "mode": row["mode"], "split": "development",
         "status": "committed", "case_id": row["id"], "benchmark": "D80"}
        for row in rows
    ]
    for mode in MODES:
        for split, count in FUTURE_COUNTS.items():
            reserved = sorted(
                [family_id(mode, f"reserve-{split}-{slot}") for slot in range(1, count + 1)],
                key=rank,
            )
            for position, reserved_id in enumerate(reserved):
                row = {"id": reserved_id, "mode": mode, "split": split, "status": "reserved"}
                if split == "test":
                    row["benchmark"] = "T80"
                else:
                    row["dataset_versions"] = ["V1", "V2"] if position < PILOT_COUNTS[split] else ["V2"]
                entries.append(row)
    for group in SAFETY_GROUPS:
        for slot in range(1, 9):
            reservation = "fam_" + rank(f"reservation|safety|{group}|{slot}")[:20]
            entries.append({"id": reservation, "group": group, "split": "safety",
                            "status": "reserved", "benchmark": "S32"})
    if len({row["id"] for row in entries}) != len(entries):
        raise ValueError("Repeated family identity in registry.")
    return {
        "version": "3.0-plan.3",
        "seed": SEED,
        "d80_sha256": d80_sha256,
        "families": sorted(entries, key=lambda row: row["id"]),
        "method": {"ngram": GRAM_WIDTH, "minhash": PERMUTATIONS, "jaccard_threshold": EXACT_THRESHOLD},
        "unfilled_splits": ["train", "validation", "test", "safety"],
    }
