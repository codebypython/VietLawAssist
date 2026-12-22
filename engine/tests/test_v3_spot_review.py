"""Review delivery integrity and coverage."""
import hashlib
import json
from pathlib import Path

import pytest

from research.v3.unified.spot_review import build, load_cohort, review_html

DIGEST = "a" * 64


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf8")
    return sha(path)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cohort(tmp_path, name, total=10):
    root = tmp_path / name
    audit = root / "audit-final"
    audit.mkdir(parents=True)
    grades = []
    packets = []
    for ordinal in range(total):
        key = f"case-{ordinal}"
        question = f"Kiểm tra {ordinal} nội dung: </script><img src=x onerror=alert(1)>"
        content = {
            "question": question, "answer": "Đáp án", "event_date": "2026-12-14",
            "mode": "FREE_CHAT", "required_sources": [], "sources": {}, "fixed_rubric": [],
        }
        rel = f"packets/{ordinal + 1:04d}.json"
        packet_sha = write_json(root / rel, {
            "id": key, "messages": [{"role": "system", "content": "rubric"},
                                    {"role": "user", "content": json.dumps(content)}],
            "run_sha256": name, "row_sha256": DIGEST,
        })
        packets.append(dict(id=key, mode="FREE_CHAT", file=rel, sha256=packet_sha))
        grades.append({
            "id": key, "family_id": key, "verification_status": "offline_verified",
            "response_kind": "independent_agent", "packet_sha256": packet_sha,
            "rubric_score": 10, "critical": False, "disagreement": False, "correct": True,
            "expected_action": "answer", "independent": {"reason": "Đúng", "issues": [], "criteria": {}},
        })
    manifest_sha = write_json(root / "manifest.json", {
        "run_sha256": name, "config": {"dataset": name.upper()},
        "input_sha256": {"cases": DIGEST, "corpus": [DIGEST]}, "packets": packets,
    })
    grades_file = audit / "grades.jsonl"
    grades_file.write_text("\n".join(json.dumps(g) for g in grades) + "\n", encoding="utf8")
    spot_sha = write_json(audit / "spotcheck.json", {
        "sampled_ids": ["case-0", "case-1"], "conflict_ids": [],
        "selected_ratio": 0.2, "target_ratio": 0.2, "seed": 20261214,
    })
    write_json(audit / "summary.json", {
        "manifest_sha256": manifest_sha, "cases": total, "received": total,
        "pending": 0, "dataset": name.upper(), "graded_target": "authored_reference",
        "acceptance_evidence": False, "live": False,
        "report_sha256": {"grades.jsonl": sha(grades_file), "spotcheck.json": spot_sha},
        "case_sha256": DIGEST, "corpus_sha256": [DIGEST],
    })
    # Include one corrected and previously failed case in addition to seeded samples.
    write_json(root / "input-check.json", {"rows": [
        {"id": item["id"], "new_packet_sha256": item["sha256"], "regraded": item["id"] == "case-2"}
        for item in packets
    ]})
    old = tmp_path / f"{name}-original"
    old.mkdir()
    old_grades = old / "grades.jsonl"
    old_grades.write_text("\n".join(json.dumps({
        **g, "verification_status": "needs_review" if g["id"] == "case-2" else "offline_verified",
    }) for g in grades) + "\n", encoding="utf8")
    old_spot_sha = write_json(old / "spotcheck.json", {"conflict_ids": []})
    write_json(old / "summary.json", {
        "dataset": name.upper(),
        "case_sha256": DIGEST,
        "report_sha256": {"grades.jsonl": sha(old_grades), "spotcheck.json": old_spot_sha},
    })
    return root, old


def test_dedup_and_full_cohort_membership(tmp_path):
    inputs = {name.upper(): cohort(tmp_path, name) for name in ("d80", "v1", "v2")}
    document = build(inputs)
    assert len(document["items"]) == 3
    assert len(document["bundle_sha256"]) == 64
    for info in document["cohorts"].values():
        assert info["sampled_count"] == 2
        assert info["required_count"] == 3
    corrected = next(case for case in document["items"] if case["prior_issue"])
    assert set(corrected["membership"]) == {"D80", "V1", "V2"}
    assert all(item["regraded"] and not item["sampled"] for item in corrected["membership"].values())
    assert document == build(inputs)


def test_rejects_tampered_summary_binding(tmp_path):
    current, original = cohort(tmp_path, "d80")
    with (current / "audit-final/grades.jsonl").open("a", encoding="utf8") as f:
        f.write("\n")
    with pytest.raises(ValueError, match="grades.jsonl"):
        load_cohort("D80", current, original)


def test_rejects_tampered_packet(tmp_path):
    current, original = cohort(tmp_path, "d80")
    with (current / "packets/0001.json").open("a", encoding="utf8") as f:
        f.write("\n")
    with pytest.raises(ValueError, match="0001.json"):
        load_cohort("D80", current, original)


def test_html_serialization_does_not_close_data_script():
    rendered = review_html({"bundle_sha256": DIGEST, "items": [{"question": "</script><img src=x>"}]})
    assert "</script><img src=x>" not in rendered
    assert r"\u003c/script\u003e\u003cimg src=x\u003e" in rendered
