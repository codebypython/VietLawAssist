"""Select complete verified provisions when a V1 prompt concerns only part of an article."""

from __future__ import annotations

import re

# Each override preserves the entire relevant clause or point. The parent
# article must still be verified at the same date by the regular source audit.
EXACT_PROVISIONS = {
    "v1-nguoi-huong-di-chuc-lam-chung-duy-nhat": {
        "BLDS2015:630": ("BLDS2015:630:1", "BLDS2015:630:4"),
        "BLDS2015:650": ("BLDS2015:650:1:b",),
        "BLDS2015:651": ("BLDS2015:651:1:a", "BLDS2015:651:2"),
    },
    "v1-to-chuc-giai-the-truoc-mo-thua-ke": {
        "BLDS2015:643": ("BLDS2015:643:2", "BLDS2015:643:4"),
        "BLDS2015:650": ("BLDS2015:650:2:c",),
        "BLDS2015:651": ("BLDS2015:651:1:a", "BLDS2015:651:2"),
    },
    "v1-vppl-van-chuyen-trai-phep-biet-ro": {
        "BLHS2015:250": ("BLHS2015:250:1",),
    },
}
CRIMINAL_CLAUSE = re.compile(r"\bkhoản\s+(\d+)\s+Điều\s+(\d+)\s+BLHS\b", re.IGNORECASE)
CRIMINAL_ARTICLE = re.compile(r"BLHS2015:(\d+)\Z")


def overrides(row: dict) -> dict[str, tuple[str, ...]]:
    specific = EXACT_PROVISIONS.get(row["id"], {})
    if row["mode"] != "CRIMINAL_AGE":
        return specific
    selected = {}
    for ref in row["required_sources"]:
        match = CRIMINAL_ARTICLE.fullmatch(ref)
        if match is None:
            continue
        article = match[1]
        # Article 9(1) classifies natural persons. Article 9(2) concerns legal
        # entities and is not needed in these personal-age case questions.
        if article == "9":
            selected[ref] = ("BLHS2015:9:1",)
        elif article != "12":
            # Only narrow an offense to the clause or clauses named by the
            # authored prompt. Keep all listed alternatives for clarification.
            clauses = sorted({int(clause) for clause, number in CRIMINAL_CLAUSE.findall(row["question"])
                              if number == article})
            if clauses:
                selected[ref] = tuple(f"{ref}:{clause}" for clause in clauses)
    return selected
