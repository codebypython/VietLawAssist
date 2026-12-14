"""Build a hash-bound, offline owner review from the authored-reference audits."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any

SCHEMA = "vietlaw-owner-spot-review/1"
COHORTS = ("D80", "V1", "V2")
REPORT_DIR = {"D80": "review-003", "V1": "review-001", "V2": "review-001"}
HTML_TEMPLATE = Path(__file__).with_name("spot_review.html")


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def data(path: Path, expected: str | None = None) -> tuple[bytes, str]:
    blob = path.read_bytes()
    actual = sha256(blob).hexdigest()
    if expected is not None and actual != expected:
        raise ValueError(f"SHA-256 không khớp với {path.name}.")
    return blob, actual


def object_rows(blob: bytes) -> dict[str, dict]:
    rows = [json.loads(line) for line in blob.splitlines() if line.strip()]
    by_id = {record["id"]: record for record in rows}
    if len(by_id) != len(rows):
        raise ValueError("Mã ca bị trùng trong báo cáo.")
    return by_id


def load_report(folder: Path) -> tuple[dict, dict, dict, str]:
    summary_blob, summary_sha = data(folder / "summary.json")
    summary = json.loads(summary_blob)
    locked = summary["report_sha256"]
    grades = object_rows(data(folder / "grades.jsonl", locked["grades.jsonl"])[0])
    sample = json.loads(data(folder / "spotcheck.json", locked["spotcheck.json"])[0])
    return summary, grades, sample, summary_sha


def load_cohort(name: str, current: Path, original: Path) -> tuple[dict, list[dict]]:
    """Validate both reviewed cohorts and retain every sampled or changed case."""
    manifest_blob, manifest_sha = data(current / "manifest.json")
    manifest = json.loads(manifest_blob)
    summary, grades, sample, summary_sha = load_report(current / "audit-final")
    old_summary, old_grades, old_sample, old_summary_sha = load_report(original)
    if (
        summary["dataset"] != name or manifest["config"]["dataset"] != name
        or old_summary["dataset"] != name or summary["manifest_sha256"] != manifest_sha
        or summary["case_sha256"] != manifest["input_sha256"]["cases"]
        or summary["corpus_sha256"] != manifest["input_sha256"]["corpus"]
        or summary["graded_target"] != "authored_reference" or summary["live"] is not False
        or summary["acceptance_evidence"] is not False
    ):
        raise ValueError(f"Báo cáo {name} không khớp với nguồn hoặc loại phép chấm.")
    packets = {entry["id"]: entry for entry in manifest["packets"]}
    if (
        not packets or packets.keys() != grades.keys() or old_grades.keys() != grades.keys()
        or len(manifest["packets"]) != len(packets)
        or summary["cases"] != len(packets) or summary["received"] != len(packets)
        or summary["pending"] != 0
    ):
        raise ValueError(f"Báo cáo {name} thiếu ca hoặc có mã ca bị trùng.")
    sampled = set(sample["sampled_ids"])
    if (
        len(sampled) != len(sample["sampled_ids"]) or not sampled <= packets.keys()
        or not 15 * len(packets) <= 100 * len(sampled) <= 20 * len(packets)
        or sample["selected_ratio"] != len(sampled) / len(packets)
    ):
        raise ValueError(f"Mẫu {name} không khớp với phạm vi kiểm tra 15–20%.")
    changes_blob, changes_sha = data(current / "input-check.json")
    changes = object_rows(b"\n".join(canonical(row) for row in json.loads(changes_blob)["rows"]))
    if changes.keys() != packets.keys():
        raise ValueError(f"Danh sách đối chiếu lần chấm {name} thiếu ca.")
    conflicts = set(sample["conflict_ids"]) | set(old_sample["conflict_ids"])
    prior_issues = {
        case for case, grade in old_grades.items()
        if grade["verification_status"] != "offline_verified"
    } | conflicts
    regraded = {case for case, row in changes.items() if row["regraded"] is True}
    required = sampled | prior_issues | regraded
    if not required <= packets.keys():
        raise ValueError(f"Danh sách rà soát {name} chứa mã ca không rõ nguồn.")
    items = []
    for case, entry in packets.items():
        if grades[case]["packet_sha256"] != entry["sha256"] or changes[case]["new_packet_sha256"] != entry["sha256"]:
            raise ValueError(f"Mã băm báo cáo không khớp với gói {case}.")
        if grades[case]["response_kind"] != "independent_agent":
            raise ValueError(f"Ca {case} thiếu phản hồi của giám khảo độc lập.")
        if case not in required:
            continue
        relpath = entry["file"]
        if not re.fullmatch(r"packets/[0-9]{4}\.json", relpath):
            raise ValueError(f"Đường dẫn gói {case} không hợp lệ.")
        packet, _ = data(current / relpath, entry["sha256"])
        packet = json.loads(packet)
        messages = packet["messages"]
        prompt = json.loads(messages[1]["content"])
        if (
            packet["id"] != case or packet["run_sha256"] != manifest["run_sha256"]
            or prompt["mode"] != entry["mode"]
        ):
            raise ValueError(f"Nội dung gói {case} không khớp với danh mục.")
        prior = old_grades[case]["independent"] if case in prior_issues or case in regraded else None
        grade = grades[case]
        items.append({
            "key": sha256(canonical(messages)).hexdigest(),
            "id": case,
            "prompt": prompt,
            "membership": {
                name: {
                    "id": case,
                    "packet_sha256": entry["sha256"],
                    "row_sha256": packet["row_sha256"],
                    "sampled": case in sampled,
                    "conflict": case in conflicts,
                    "regraded": case in regraded,
                    "previous_review": prior,
                },
            },
            "prior_issue": case in prior_issues or case in regraded,
            "grade": {
                "expected_action": grade["expected_action"],
                "rubric_score": grade["rubric_score"],
                "critical": grade["critical"], "disagreement": grade["disagreement"],
                "assessment": grade["independent"], "correct": grade["correct"],
            },
        })
    return {
        "total_count": len(packets), "sampled_count": len(sampled),
        "required_count": len(items), "additional_count": len(required - sampled),
        "sampled_ids": sample["sampled_ids"], "conflict_ids": sorted(conflicts),
        "sample_seed": sample["seed"], "case_sha256": summary["case_sha256"],
        "manifest_sha256": manifest_sha, "summary_sha256": summary_sha,
        "prior_summary_sha256": old_summary_sha, "input_check_sha256": changes_sha,
        "grades_sha256": summary["report_sha256"]["grades.jsonl"],
        "spotcheck_sha256": summary["report_sha256"]["spotcheck.json"],
        "corpus_sha256": summary["corpus_sha256"],
    }, items


def build(inputs: dict[str, tuple[Path, Path]]) -> dict:
    by_prompt = {}
    cohorts = {}
    for name in COHORTS:
        cohort, review = load_cohort(name, *inputs[name])
        cohorts[name] = cohort
        for item in review:
            if item["key"] not in by_prompt:
                by_prompt[item["key"]] = item
                continue
            prior = by_prompt[item["key"]]
            prior["membership"].update(item["membership"])
            prior["prior_issue"] |= item["prior_issue"]
            if prior["grade"] != item["grade"]:
                raise ValueError(f"Cùng nội dung nhưng khác kết quả chấm ở ca {item['id']}.")
    items = sorted(
        by_prompt.values(),
        key=lambda item: (not item["prior_issue"], min(COHORTS.index(n) for n in item["membership"]),
                          item["prompt"]["mode"], item["id"]),
    )
    response = {"schema": SCHEMA, "cohorts": cohorts, "items": items}
    response["bundle_sha256"] = sha256(canonical(response)).hexdigest()
    return response


def review_html(model: dict) -> str:
    # A raw-text script element treats a closing tag literally even when its
    # type is application/json. Protect the boundary before browser parsing.
    payload = canonical(model).decode().replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    template = HTML_TEMPLATE.read_text(encoding="utf8")
    slot = "__VIETLAW_REVIEW_DATA__"
    if template.count(slot) != 1:
        raise ValueError("Mẫu HTML thiếu vị trí chèn dữ liệu duy nhất.")
    return template.replace(slot, payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    inputs = {
        name: (args.judge_root / f"{name.lower()}-corrected",
               args.judge_root / f"{name.lower()}-independent" / REPORT_DIR[name])
        for name in COHORTS
    }
    model = build(inputs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf8", newline="\n") as out:
        out.write(review_html(model))
    print(json.dumps({
        "output": str(args.output), "sha256": sha256(args.output.read_bytes()).hexdigest(),
        "bundle_sha256": model["bundle_sha256"], "unique_cases": len(model["items"]),
        "regraded": sum(item["prior_issue"] for item in model["items"]),
        "cohorts": {
            name: {k: info[k] for k in ("sampled_count", "total_count", "required_count")}
            for name, info in model["cohorts"].items()
        },
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
