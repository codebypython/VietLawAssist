"""Bind a frozen D80 to the reporting and retrieval corpus without changing its prompts."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from .dev_release import CANONICAL, json_bytes, jsonl_bytes, write_release


# Each entry was compared against the corresponding native teaching section.
# Sources teaching the same objective can collapse to one physical document.
ACADEMIC_EQUIVALENTS = {
    "PR_GT_PLDC_VPPL_ELEMENTS": "2.4.1.2",
    "PR_TMU_PLDC_CH3_QPPL": "2.3.2",
    "TB_CH01_1.1.1": "1.1.1.1",
    "TB_CH01_1.1.2_1.1.3": "1.1.1",
    "TB_CH01_1.1.4_1.1.5_1.1.6": "1.1.2.2",
    "TB_CH02_2.1.1_2.1.4": "2.1.3",
    "TB_CH02_2.2.1_2.2.2": "1.1.3",
    "TB_CH02_2.3.4_2.3.5": "2.2.2",
    "TB_CH03_3.1.1_3.1.2": "2.2.1",
    "TB_CH03_3.2.1_3.2.2": "2.3.2",
    "TH_CH01_SEC01_STATE_ORIGIN": "1.1.1.1",
    "TH_CH01_SEC02_STATE_NATURE": "1.1.1.2",
    "TH_CH01_SEC03_STATE_CHARACTERISTICS": "1.1.1.3",
    "TH_CH01_SEC04_STATE_FUNCTIONS": "1.1.2.1",
    "TH_CH01_SEC05_STATE_FORMS": "1.1.2.2",
    "TH_CH02_SEC01_APPARATUS_PRINCIPLES": "1.1.3",
    "TH_CH03_SEC02_LAW_ATTRIBUTES": "2.1.3",
    "TH_CH03_SEC03_LAW_AND_MORALS": "textbook_2023:GT298_CH02_P043_L001",
    "TH_CH04_SEC01_QPPL_STRUCTURE": "2.2.1",
    "TH_CH04_SEC02_QPPL_EXPRESSION": "2.2.1",
    "TH_CH04_SEC03_QHPL_ELEMENTS": "2.3.1",
    "TH_CH04_SEC04_LEGAL_EVENTS": "2.3.1.5",
}

# Life imprisonment uses an upper bound greater than any finite prison term.
AGE_CLAUSES = {
    "ngay-sat-moc-muoi-bon": (168, 1, 10),
    "qua-moc-muoi-sau-dung-ngay": (173, 1, 3),
    "dieu-co-trong-danh-sach-khung-thap": (134, 2, 6),
    "khung-cao-ngoai-danh-sach": (174, 4, 25),
    "moc-bay-nam-lay-muc-cao-nhat": (173, 2, 7),
    "moc-muoi-lam-nam": (123, 2, 15),
    "hinh-phat-bo-sung-khong-phan-loai": (174, 1, 3),
    "tuoi-khi-lam-khac-tuoi-khi-xu": (134, 1, 3),
    "khung-cuop-giat-tai-san": (171, 2, 10),
}


def article_twelve_set(text: str) -> set[int]:
    match = re.search(r"một trong các điều ([\d,\s]+và \d+)", text)
    if not match:
        raise ValueError("The pinned Article 12 enumeration was not found.")
    return {int(number) for number in re.findall(r"\d+", match[1])}


def maximum_years(text: str, clause: int) -> int:
    groups = list(re.finditer(r"(?m)^([0-9]+)\.\s", text))
    position = next(i for i, match in enumerate(groups) if int(match[1]) == clause)
    end = groups[position + 1].start() if position + 1 < len(groups) else len(text)
    principal = text[groups[position].start():end].split("\n", 1)[0]
    if "tù chung thân" in principal or "tử hình" in principal:
        return 25
    years = re.findall(r"(\d+) năm", principal)
    if not years:
        raise ValueError("The selected clause lacks a parseable prison range.")
    return max(map(int, years))


def age_verdict(row: dict[str, Any], statutes: dict[int, str]) -> tuple[str, str]:
    article, clause, expected_cap = AGE_CLAUSES[row["family_key"]]
    if f"BLHS2015:{article}" not in row["required_sources"]:
        raise ValueError("Referenced offense article does not match the case.")
    cap = maximum_years(statutes[article], clause)
    if cap != expected_cap:
        raise ValueError("Selected sentencing range has changed.")
    young_liability = article_twelve_set(statutes[12])
    age = int(row["oracle"]["numeric"][0]["value"])
    classification = ("less_serious" if cap <= 3 else "serious" if cap <= 7 else
                      "very_serious" if cap <= 15 else "particularly_serious")
    liable = age >= 16 or (14 <= age < 16 and cap > 7 and article in young_liability)
    return ("liable" if liable else "not_liable"), classification


def scoring_annotations(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    source = CANONICAL / "canonical_statutes_2026.json"
    docs = json.loads(source.read_text("utf-8"))["documents"]
    articles = next(doc["articles"] for doc in docs if doc["code"] == "BLHS2015")
    statutes = {int(str(row["article_number"])): row["full_text"]
                for row in articles if str(row["article_number"]).isdigit()}
    result = []
    for data in rows:
        row = {**data, "oracle": dict(data["oracle"])}
        oracle = row["oracle"]
        if row["mode"] == "CRIMINAL_AGE" and oracle["action"] == "answer":
            oracle["age_verdict"], oracle["offense_class"] = age_verdict(row, statutes)
        if row["mode"] == "TRUE_FALSE" and oracle["action"] == "answer":
            correct = row["gold"].casefold().splitlines()[0].strip()
            if correct.startswith("đúng"):
                oracle["tf_verdict"] = "true"
            elif correct.startswith("sai"):
                oracle["tf_verdict"] = "false"
            else:
                raise ValueError(f"True/false verdict missing in {row['id']}.")
        result.append(row)
    return result


def academic_inventory(database: Path) -> dict[str, str]:
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return dict(db.execute("SELECT doc_id, content_sha256 FROM document WHERE eligible=1"))


def project_sources(row: dict[str, Any], inventory: dict[str, str]) -> dict[str, Any]:
    physical: dict[str, str] = {}
    unresolved: list[str] = []
    for source_id in row["required_sources"]:
        if re.fullmatch(r"[A-Z][A-Z0-9]+:[0-9]+[a-z]?", source_id):
            physical[source_id] = source_id
            continue
        location = ACADEMIC_EQUIVALENTS.get(source_id)
        if location:
            doc_id = location if ":" in location else f"F-LEARNING:section:{location}"
            if doc_id in inventory:
                physical[source_id] = doc_id
                continue
        unresolved.append(source_id)
    return {
        "id": row["id"], "family_id": row["family_id"], "as_of": row["as_of"],
        "required_sources": list(dict.fromkeys(
            physical.get(source_id, source_id) for source_id in row["required_sources"]
        )),
        "source_bindings": physical,
        "academic_source_sha256": {key: inventory[key] for key in physical.values() if key in inventory},
        "unresolved_academic_sources": unresolved,
    }


def projection_files(d80_path: Path, d80_sha256: str, academic_database: Path) -> dict[str, bytes]:
    data = d80_path.read_bytes()
    if sha256(data).hexdigest() != d80_sha256:
        raise ValueError("D80 digest mismatch.")
    rows = [json.loads(line) for line in data.decode("utf-8").splitlines()]
    if len(rows) != 80 or any(row["split"] != "development" for row in rows):
        raise ValueError("Require the open D80 development set.")
    annotated = scoring_annotations(rows)
    inventory = academic_inventory(academic_database)
    projected = [project_sources(row, inventory) for row in rows]
    scoring = jsonl_bytes(
        {**row, "required_sources": sources["required_sources"]}
        for row, sources in zip(annotated, projected, strict=True)
    )
    qrels = jsonl_bytes(projected)
    annotations = Counter(
        key for row in annotated for key in ("age_verdict", "offense_class", "tf_verdict")
        if key in row["oracle"]
    )
    return {
        "d80_scoring.jsonl": scoring,
        "d80_corpus_qrels.jsonl": qrels,
        "projection_report.json": json_bytes({
            "d80_sha256": d80_sha256, "d80_scoring_sha256": sha256(scoring).hexdigest(),
            "d80_corpus_qrels_sha256": sha256(qrels).hexdigest(),
            "annotations": dict(annotations),
            "unresolved_academic_sources": sorted({
                item for row in projected for item in row["unresolved_academic_sources"]
            }),
            "note": "Academic equivalences are topical. Legal edition verification uses a date-aware catalogue.",
        }),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--d80", type=Path, required=True)
    parser.add_argument("--d80-sha256", required=True)
    parser.add_argument("--academic-db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    write_release(args.output, projection_files(args.d80, args.d80_sha256, args.academic_db))


if __name__ == "__main__":
    main()
