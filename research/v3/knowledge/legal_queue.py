"""Build a content-free queue keyed by instrument and provision, not number alone."""
from collections import Counter
import json
from pathlib import Path
import re

from .recovery import digest, load_json, publish, require


def reconcile(metadata, evidence):
    expected = {(row["law_code"], str(row["article_number"])) for row in metadata}
    require(len(expected) == len(metadata), "duplicate statute")
    mapped = {}
    for law, number, outcome, pin in evidence:
        key = (law, str(number))
        require(key in expected and key not in mapped, "unknown or repeated provision")
        require((pin is None and outcome in ("OFFICIAL_BODY_ABSENT", "NO_PIN"))
                or bool(re.fullmatch("[a-f0-9]{64}", str(pin))), "missing fingerprint")
        mapped[key] = outcome, pin
    result = []
    for row in metadata:
        key = row["law_code"], str(row["article_number"])
        signal, pin = mapped.get(key, ("NO_PIN", None))
        priority = 3
        if signal != "MATCH_NFC_WHITESPACE":
            priority = 2
        if (signal in {"OFFICIAL_BODY_ABSENT", "DIFF_TRAILING_CLAUSE_OMITTED"}
                or row["inherited_dates"] == "DIFFERENT_INHERITED_FIELDS"
                or row["comparison"] == "F_MISSING_CLAUSE"):
            priority = 1
        result.append(dict(code=key[0], article=key[1], alignment=signal, priority=priority,
                           official_normalized_sha256=pin, inherited=row["comparison"],
                           dates=row["inherited_dates"], publishable=False))
    return sorted(result, key=lambda r: (r["priority"], r["code"], r["article"]))


def build(root):
    source = root / "legal-snapshot/comparison.jsonl"
    manifest = load_json(source.with_name("MANIFEST.json"))
    require(digest(source) == manifest["artifacts"][source.name]["sha256"], "changed comparison")
    inherited = [json.loads(line) for line in source.read_bytes().splitlines()]
    legal = root / "evidence"
    bl = legal / "official-recheck/official-evidence.json"
    penal = legal / "penal-audit/audit.json"
    special = legal / "special-laws/audit.json"
    references = []
    for r in load_json(bl)["rows"]:
        if r["code"] == "BLDS2015":
            references.append((r["code"], r["article"], r["comparisons"]["F-STATUTES"]["comparison"],
                               r["official_normalized_sha256"]))
    for r in load_json(penal)["rows"]:
        references.append((r["code"], r["article"], r["body_comparison"]["comparison"],
                           r.get("official_normalized_body_sha256")))
    for doc in load_json(special)["documents"]:
        for r in doc.get("rows", []):
            if r.get("official_body_sha256"):
                references.append((doc["code"], r["article"], r["body_comparison"],
                                   r["official_body_sha256"]))
    records = reconcile(inherited, references)
    require(len(records) == 882, "incomplete queue")
    return dict(owner="03", status="PENDING_REVIEW", source_fingerprints={
        f.relative_to(root).as_posix(): digest(f) for f in (source, bl, penal, special)},
        by_priority=dict(Counter(x["priority"] for x in records)),
        by_signal=dict(Counter(x["alignment"] for x in records)),
        actions=["Kiểm bản gốc và bản hợp nhất, số hiệu, sửa đổi, thay thế và căn cứ quyền.",
                 "Kiểm điểm, khoản và ngày trước, đúng, sau hiệu lực. Rà chuyển tiếp theo sự kiện.",
                 "Duyệt độc lập, ghi chứng cứ theo bản và hash. Cách ly khi thiếu căn cứ."],
        limits="Technical comparison only. Time, title, extraction and legal correctness "
               "are separate determinations. No approval inferred from textual agreement.",
        records=records)


if __name__ == "__main__":
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    result = build(root)
    print(json.dumps(result["by_signal"]))
    publish(root / "drafts/review-legal-001/queue.json", result)
