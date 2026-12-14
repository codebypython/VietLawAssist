"""Audit displayed amounts and completed ages in the D80 worker-outage exercise."""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import re

from .judge_schema import strict_json


def match_age(text: str, expected: int) -> int:
    m = re.match(r"\*\*Tuổi:\*\* ([0-9]+) tuổi\b", text)
    if not m or int(m[1]) != expected:
        raise ValueError("Completed years differ")
    return int(m[1])


def match_amounts(text: str, expected: dict[str, Fraction], total: int) -> dict[str, int]:
    if sum(expected.values()) != total or any(x < 0 for x in expected.values()):
        raise ValueError("Invalid reference estate")
    result = {}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [part.strip().replace("**", "") for part in line.strip("|").split("|")]
        if len(cells) != 3:
            raise ValueError("Unexpected table structure")
        name, ratio, value = cells
        if name in {"Người hưởng", "Người hoặc tổ chức"} or re.fullmatch("[:-]+", name):
            continue
        amount = value.removesuffix(" đồng")
        if not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", amount):
            raise ValueError("Malformed amount")
        paid = int(amount.replace(",", ""))
        if name == "Tổng":
            if paid != total:
                raise ValueError("Inconsistent estate total")
            continue
        if not name or name in result or (name not in expected and paid):
            raise ValueError("Unverified or repeated payout")
        target = expected.get(name, Fraction())
        if re.fullmatch(r"[0-9]+(?:/[1-9][0-9]*)?", ratio):
            if Fraction(ratio) != (target / total if total else Fraction()):
                raise ValueError("Inconsistent share")
        elif target.denominator != 1:
            raise ValueError("Missing fractional share")
        if abs(paid - target) >= 1:
            raise ValueError("Displayed amount differs by at least one dong")
        result[name] = paid
    for name in expected.keys() - result.keys():
        if expected[name] or not re.search(
            r"^" + re.escape(name) + r" qua đời [^\n.]+ và không nhận trực tiếp di sản\.$", text, re.M
        ):
            raise ValueError("Missing payout")
        result[name] = 0
    if sum(result.values()) != total:
        raise ValueError("Unbalanced estate")
    return result


def audit(reference: Path, observations: Path, *, reference_sha256: str, observations_sha256: str):
    def read(path, pin):
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != pin:
            raise ValueError("Input changed")
        rows = [strict_json(line) for line in raw.decode("utf8").splitlines()]
        index = {r["id"]: r for r in rows}
        if len(index) != len(rows) or len(index) != 80:
            raise ValueError("Expected 80 distinct D80 cases")
        return index

    cases = read(reference, reference_sha256)
    samples = read(observations, observations_sha256)
    if samples.keys() != cases.keys() or any(c["split"] != "development" for c in cases.values()):
        raise ValueError("D80 roster mismatch")
    evidence = []
    for key, row in samples.items():
        case = cases[key]
        if row["source"] != "symbolic":
            continue
        if (row["status"] != 200 or row["outcome"] != "answer" or row["attempted"] is not True
                or case["oracle"]["action"] != "answer" or case["mode"] != row["mode"]):
            raise ValueError("Unexpected fallback")
        expected = case["oracle"]["numeric"]
        answer = row["answer"]
        amounts = {f["label"]: Fraction(f["value"]) for f in expected}
        if len(amounts) != len(expected) or not expected:
            raise ValueError("Invalid reference")
        if case["mode"] == "CRIMINAL_AGE" and len(expected) == 1 and expected[0]["unit"] == "YEARS":
            displayed = {expected[0]["label"]: match_age(answer, int(expected[0]["value"]))}
        elif case["mode"] == "CIVIL_INHERIT" and all(f["unit"] == "VND" for f in expected):
            displayed = match_amounts(answer, amounts, int(case["oracle"]["estate_total"]))
        else:
            raise ValueError("Unexpected numeric task")
        evidence.append({"id": key, "mode": row["mode"], "displayed": displayed,
                         "answer_sha256": sha256(answer.encode()).hexdigest()})
    return {"schema": "vla-outage-numbers/1", "acceptance_evidence": False, "generation_exercised": False,
            "observations_sha256": observations_sha256, "reference_sha256": reference_sha256,
            "matches": dict(Counter(c["mode"] for c in evidence)), "rows": evidence}
