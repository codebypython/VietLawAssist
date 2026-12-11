"""Join two sealed AI-assisted score sheets with the paired replay arm key."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from statistics import mean, median


HERE = Path(__file__).resolve().parent
CLOUD = HERE.parent.parent
TRAIN = CLOUD / "training" / "overnight_20261211"
OUT = TRAIN / "paired_output"
ARM_NAMES = ("base", "pilot")


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(path, sidecar):
    value = digest(path)
    require(value in sidecar.read_text(encoding="utf-8-sig").lower().split(), f"SHA mismatch: {path.name}")
    return value


def unique(rows, key):
    result = {}
    for row in rows:
        k = key(row)
        require(k not in result, f"Duplicate key {k}")
        result[k] = row
    return result


def scores(name, expected, rubric):
    if name == "R1":
        folder = HERE / "blind_review_r1"
        file, seal, label, total, components, critical = (
            "scores.jsonl", "scores.sha256", "answer", "score", "criterion_scores", "critical_failure"
        )
    else:
        folder = HERE / "blind_review_r2"
        file, seal, label, total, components, critical = (
            "scores_r2.jsonl", "scores_r2.sha256", "side", "score_10", "criteria", "critical_error"
        )
    sha = verify(folder / file, folder / seal)
    values = unique(load_rows(folder / file), lambda x: (x["id"], x[label]))
    require(set(values) == expected, f"Missing or unexpected grades in {name}")
    result = {}
    for k, row in values.items():
        caps = {v["id"]: v["max_points"] for v in rubric[row["mode"]]["criteria"]}
        parts = row[components]
        require(parts.keys() == caps.keys(), f"Wrong criteria for {k}")
        number = 0.0
        for criterion, v in parts.items():
            if isinstance(v, dict):
                v = next(v[t] for t in ("score", "points", "awarded") if t in v)
            require(0 <= v <= caps[criterion], f"Out-of-range score for {k}")
            number += v
        require(math.isclose(number, row[total]) and 0 <= number <= 10, f"Total mismatch for {k}")
        require(type(row[critical]) is bool, f"Critical flag missing for {k}")
        result[k] = (row["mode"], number, row[critical])
    return sha, result


def main():
    h = load(TRAIN / "paired_eval_handoff.json")
    blind_path = TRAIN / h["blind_file"]
    blind = unique(load_rows(blind_path), lambda x: x["id"])
    require(digest(blind_path) == h["blind_sha256"], "Blind input changed")
    expected = {(case, side) for case in blind for side in ("A", "B")}
    require(len(blind) == h["case_count"] == 12 and len(expected) == h["candidate_answer_count"], "Cohort changed")
    rub = load(CLOUD / "contracts" / "eval_rubric_schema.json")["mode_rubrics"]
    sheets = {name: scores(name, expected, rub) for name in ("R1", "R2")}

    key_path = OUT / "paired_blind_key.json"
    raw_path = OUT / "paired_raw.jsonl"
    key_sha = verify(key_path, OUT / "paired_blind_key.json.sha256")
    raw_sha = verify(raw_path, OUT / "paired_raw.jsonl.sha256")
    key = load(key_path)
    raw = unique(load_rows(raw_path), lambda x: (x["id"], x["arm"]))
    run = load(OUT / "paired_receipt.json")
    require(set(key) == set(blind), "Key and blind packet disagree")
    require(set(raw) == {(case, arm) for case in blind for arm in ARM_NAMES}, "Incomplete raw pairs")
    table, disagreements = [], []
    for case in sorted(blind):
        require(set(key[case]) == {"A", "B"} and set(key[case].values()) == set(ARM_NAMES), f"Bad arm map for {case}")
        left, right = (raw[(case, a)] for a in ARM_NAMES)
        for field in ("context_sha256", "prompt_sha256", "input_token_ids_sha256"):
            require(left[field] and left[field] == right[field], f"Unequal paired inputs {case}/{field}")
        entry = {"case": case}
        for side, arm in key[case].items():
            gen = raw[(case, arm)]
            require(blind[case][side] == gen["answer"], f"Blind/raw text mismatch {case}/{side}")
            a, b = (sheets[who][1][(case, side)] for who in ("R1", "R2"))
            require(a[0] == b[0], f"Grading mode differs {case}")
            entry["mode"] = a[0]
            entry[arm] = {"side": side, "R1": a[1], "R2": b[1], "R1_critical": a[2],
                          "R2_critical": b[2], "tokens": gen["output_tokens"], "finish": gen["finish_reason"]}
            if a[2] != b[2] or abs(a[1] - b[1]) >= 2:
                disagreements.append({"case": case, "side": side, "score_gap": abs(a[1] - b[1]),
                                      "critical_disagreement": a[2] != b[2]})
        table.append(entry)
    summary = {}
    for who in ("R1", "R2"):
        delta = [r["pilot"][who] - r["base"][who] for r in table]
        summary[who] = {
            a: {"mean": round(mean(r[a][who] for r in table), 4),
                "critical": sum(r[a][who + "_critical"] for r in table)} for a in ARM_NAMES}
        summary[who].update(mean_delta=round(mean(delta), 4), median_delta=median(delta),
                            wins=sum(v > 0 for v in delta), ties=sum(v == 0 for v in delta),
                            losses=sum(v < 0 for v in delta))
    caps = {arm: sum(r[arm]["tokens"] >= run["max_new_tokens"] for r in table) for arm in ARM_NAMES}
    require(sum(caps.values()) == h["cap_hits_total"], "Cap count differs from handoff")
    out = {"scope": h["scope"], "unit": "12 paired questions, two AI-assisted graders",
           "human_checked": False, "live_api_evaluation": False,
           "input_hashes": {"blind": h["blind_sha256"], "key": key_sha, "raw": raw_sha,
                            **{who: val[0] for who, val in sheets.items()}},
           "corpus": h["corpus_sha256"], "base_revision": run["revision"],
           "adapter": run["adapter_zip_sha256"], "max_new_tokens": run["max_new_tokens"],
           "cap_hits": caps, "retained_evidence_cases": h["contexts_with_retained_docs"],
           "per_reviewer": summary, "critical_disagreements": sum(x["critical_disagreement"] for x in disagreements),
           "review_flags": disagreements, "cases": table}
    destination = HERE / "paired_unblinded_summary.json"
    destination.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # A reproducible human sample, kept anonymous and distinct from disagreement review.
    order = sorted(expected, key=lambda k: hashlib.sha256(
        (h["blind_sha256"] + "/" + k[0] + "/" + k[1]).encode("utf-8")).digest())
    sample = set(order[:math.ceil(len(order) * 0.2)])
    flagged = {(item["case"], item["side"]) for item in disagreements}
    template = [{"case": case, "masked_side": side, "random_sample": (case, side) in sample,
                 "review_flag": (case, side) in flagged, "human_score": None,
                 "human_critical": None, "human_comment": ""}
                for case, side in sorted(sample | flagged)]
    (HERE / "paired_human_spotcheck_template.json").write_text(
        json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"pairs": len(table), "reviewers": summary, "caps": caps,
                      "flags": len(disagreements), "critical_disagreements": out["critical_disagreements"],
                      "summary_sha256": digest(destination)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
