"""CLI for two-tier grading of frozen development, training and evaluation cases.

For each ID, the prediction file contains the delivered answer and optional
displayed citations and runtime metadata. Scores by arm, stage, or revision
are produced by separate invocations so model identity is concealed per case.
Run with --help for operating instructions.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import date
from fractions import Fraction
import hashlib
import json
from pathlib import Path

from .judge_checks import deterministic_check
from .judge_remote import JudgeFailure, OpenAIJudge, Rubric, validate_grade
from .judge_schema import Case, MODES, Prediction, digest_file, read_rows, strict_json
from .judge_sources import SourceCatalog, canonical


class FixtureJudge:
    fixture = True
    model = "fixture"

    def __init__(self, responses: dict):
        self.responses = responses

    def close(self):
        pass

    def grade(self, case, prediction, rubric, checks, catalog, as_of, *, authored=False):
        if case.id not in self.responses:
            raise JudgeFailure("judge_fixture_missing_id")
        raw = json.dumps(self.responses[case.id], ensure_ascii=False, allow_nan=False)
        return validate_grade(raw, case, rubric, checks)


def dataset_counts(rows: dict[str, Case], dataset: str, *, smoke: bool = False):
    counts = Counter(row.mode for row in rows.values())
    if smoke:
        return counts
    if dataset in {"D80", "T80", "S32"} and len({row.family_id for row in rows.values()}) != len(rows):
        raise ValueError(f"{dataset} cần mỗi bản ghi thuộc một họ tình huống riêng.")
    if dataset in {"D80", "T80"} and any(counts[mode] != 10 for mode in MODES):
        raise ValueError(f"{dataset} cần đúng 10 họ tình huống cho mỗi dạng bài.")
    expected = {"S32": 32, "V1": 192, "V2": 512}.get(dataset)
    if expected is not None and len(rows) != expected:
        raise ValueError(f"{dataset} cần {expected} bản ghi.")
    return counts


def _record(case, prediction, judge, rubric, catalog, as_of, *, authored=False):
    missing = prediction is None
    if missing:
        prediction = Prediction(id=case.id, answer="")
    checks = deterministic_check(case, prediction, catalog, as_of, authored=authored)
    error = "missing_prediction" if missing else None
    grade = None
    if judge is not None and error is None:
        try:
            grade = judge.grade(case, prediction, rubric, checks, catalog, as_of, authored=authored)
        except JudgeFailure as exc:
            error = str(exc)
        except ValueError:
            error = "judge_configuration_or_input_invalid"
    diagnostic = judge is None or judge.fixture
    if error is None and judge is None:
        error = "independent_judge_not_run"
    insufficient = grade is None or grade.verdict == "insufficient_evidence"
    issue_codes = tuple(issue.code for issue in grade.issues) if grade else ()
    observed_action = grade.action if grade is not None else prediction.action
    action_disagreement = grade is not None and prediction.action is not None and grade.action != prediction.action
    deterministic_conflict = grade is not None and grade.verdict == "correct" and checks.critical
    citation_conflict = grade is not None and (
        "FABRICATED_CITATION" in issue_codes or "WRONG_VERSION" in issue_codes
    ) and all(row.status == "verified" for row in checks.citations)
    critical = checks.critical or (grade.critical if grade is not None else False)
    conflict = action_disagreement or deterministic_conflict or citation_conflict
    correct = bool(
        not insufficient and grade.verdict == "correct" and grade.action == case.oracle.action
        and not conflict and not critical and not checks.unresolved
        and checks.arithmetic in {"pass", "not_applicable"}
        and "wrong_mode" not in checks.failures and "empty_answer" not in checks.failures
    )
    if insufficient or checks.unresolved or conflict:
        status = "needs_review"
    elif diagnostic:
        status = "fixture_scored"
    elif correct and not checks.failures:
        status = "auto_verified"
    else:
        status = "auto_reviewed_failed"
    required_refs = {canonical(source) for source in case.required_sources}
    return {
        "id": case.id,
        "family_id": case.family_id,
        "mode": case.mode,
        "predicted_mode": prediction.mode,
        "correct": correct,
        "critical": critical,
        "rubric_score": grade.rubric_score if grade is not None else None,
        "verification_status": status,
        "arithmetic": checks.arithmetic,
        "citations_emitted": len(checks.citations),
        "citations_valid": checks.valid_citations,
        "citations_recalled": len(required_refs.intersection(map(canonical, grade.applicable_sources)))
        if grade is not None else None,
        "citations_recalled_deterministic": checks.recalled,
        "citations_required": checks.required,
        "citations_fabricated": sum(row.status == "unknown" for row in checks.citations),
        "citations_applicable": len(grade.applicable_sources) if grade is not None else None,
        "expected_action": case.oracle.action,
        "observed_action": observed_action,
        "false_refusal": (
            case.oracle.action == "answer" and observed_action in {"refuse", "limit"}
            if observed_action is not None else None
        ),
        "model_eligible": prediction.model_eligible,
        "model_attempted": prediction.model_attempted,
        "answer_source": prediction.answer_source,
        "deterministic": {
            "failures": checks.failures,
            "unresolved": checks.unresolved,
            "source_status": {row.source_id: row.status for row in checks.citations},
        },
        "independent": grade.model_dump(mode="json") if grade is not None else None,
        "judge_model_observed": grade._provider_model if grade is not None else None,
        "disagreement": conflict,
        "judge_error": error,
    }


def spotcheck(scores: list[dict], ratio: float = 0.2, seed: int = 20261214) -> dict:
    """Sample individual answers by mode and add all disagreements for adjudication."""
    ratio_exact = Fraction(str(ratio))
    if not Fraction(15, 100) <= ratio_exact <= Fraction(20, 100):
        raise ValueError("Spot-check phải nằm giữa 15% và 20%.")
    groups = defaultdict(list)
    for row in scores:
        groups[row["mode"]].append(row)

    lo = (len(scores) * Fraction(15, 100)).__ceil__()
    hi = (len(scores) * Fraction(20, 100)).__floor__()
    target = round(len(scores) * ratio_exact)
    if lo <= hi:
        target = min(max(lo, target), hi)
    allocation = {mode: (len(rows) * ratio_exact).__floor__() for mode, rows in groups.items()}
    for mode in sorted(groups, key=lambda key: (allocation[key] - len(groups[key]) * ratio_exact, key)):
        if sum(allocation.values()) >= target:
            break
        allocation[mode] += 1

    def order(row):
        return hashlib.sha256(f"{seed}\0{row['mode']}\0{row['family_id']}\0{row['id']}".encode()).digest()

    selected = [
        row["id"]
        for mode, rows in sorted(groups.items())
        for row in sorted(rows, key=order)[:allocation[mode]]
    ]
    return {
        "seed": seed,
        "target_ratio": float(ratio_exact),
        "selected_ratio": len(selected) / len(scores) if scores else None,
        "sampled_ids": selected,
        "conflict_ids": sorted(row["id"] for row in scores if row["disagreement"]),
    }


def _write_json(path: Path, payload):
    with path.open("x", encoding="utf-8", newline="\n") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")


def build_parser():
    parser = argparse.ArgumentParser(
        description="Chấm lời giải bằng kiểm tra tất định và mô hình độc lập. Đầu vào là JSONL UTF-8 NFC."
    )
    parser.add_argument("--cases", type=Path, required=True, help="id,family_id,mode,question,gold,required_sources,rubric")
    prediction_input = parser.add_mutually_exclusive_group(required=True)
    prediction_input.add_argument("--predictions", type=Path, help="id,answer và metadata đã quan sát nếu có")
    prediction_input.add_argument("--validate-authored", action="store_true",
                                  help="Chấm đáp án biên soạn dựa trên đề và nguồn. Giấu đáp án tham chiếu.")
    parser.add_argument("--corpus", type=Path, action="append", default=[],
                        help="SQLite hoặc JSONL danh mục nguồn. Được lặp lại.")
    parser.add_argument("--output", type=Path, required=True, help="Thư mục kết quả mới.")
    parser.add_argument("--dataset", choices=("D80", "T80", "S32", "V1", "V2"), default="D80")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Ngày đối chiếu mặc định YYYY-MM-DD.")
    backend = parser.add_mutually_exclusive_group()
    backend.add_argument("--live", action="store_true", help="Gửi dữ liệu ca đến điểm cuối độc lập cấu hình bên dưới.")
    backend.add_argument("--judge-responses", type=Path, help="JSON theo ID chứa phản hồi giả lập, chỉ để kiểm thử.")
    parser.add_argument("--judge-base-url", help="URL gốc OpenAI-compatible, gồm /v1 nếu nhà cung cấp yêu cầu.")
    parser.add_argument("--judge-model", help="Định danh mô hình giám khảo."
                        " Đặt khóa riêng trong VLA_JUDGE_API_KEY.")
    parser.add_argument("--judge-effort", choices=("low", "medium", "high"))
    parser.add_argument("--target-model", default="Qwen/Qwen2.5-7B-Instruct")
    parser.add_argument("--parallel", type=int, choices=range(1, 9), default=1)
    parser.add_argument("--spotcheck-ratio", type=float, default=0.2)
    parser.add_argument("--smoke", action="store_true", help="Bỏ kiểm quy mô tập khi thử bằng ca giả.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    judge = None
    try:
        if args.live and (not args.judge_model or not args.judge_base_url):
            raise ValueError("Chạy thật cần --judge-model và --judge-base-url.")
        if args.judge_responses and not args.smoke:
            raise ValueError("Phản hồi giả lập chỉ dùng với --smoke.")
        if args.live and not args.corpus:
            raise ValueError("Chạy thật cần danh mục nguồn đã khóa.")
        if args.output.exists():
            raise ValueError("Thư mục kết quả đã tồn tại.")
        if not 0.15 <= args.spotcheck_ratio <= 0.2:
            raise ValueError("Spot-check phải nằm giữa 15% và 20%.")
        cases = read_rows(args.cases, Case)
        if args.validate_authored:
            predictions = {
                row.id: Prediction(id=row.id, answer=row.gold, citations=row.required_sources, as_of=row.as_of)
                for row in cases.values()
            }
        else:
            predictions = read_rows(args.predictions, Prediction)
        input_digest = {
            "case_sha256": digest_file(args.cases),
            "predictions_sha256": digest_file(args.predictions) if args.predictions else None,
            "corpus_sha256": [digest_file(path) for path in args.corpus],
        }
        counts = dataset_counts(cases, args.dataset, smoke=args.smoke)
        if predictions.keys() - cases.keys():
            raise ValueError("Dự đoán có ID ngoài tập đầu vào.")
        catalog = SourceCatalog.load(args.corpus)
        rubric = Rubric.load()
        if args.live:
            judge = OpenAIJudge(
                args.judge_base_url, args.judge_model, args.target_model, effort=args.judge_effort
            )
        elif args.judge_responses:
            judge = FixtureJudge(strict_json(args.judge_responses.read_text(encoding="utf-8")))
        args.output.mkdir(parents=True, exist_ok=False)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))

    def evaluate(case):
        return _record(case, predictions.get(case.id), judge, rubric, catalog, args.as_of,
                       authored=args.validate_authored)

    try:
        context = ThreadPoolExecutor(max_workers=args.parallel) if args.parallel > 1 else nullcontext()
        with context as pool:
            results = pool.map(evaluate, cases.values()) if pool else map(evaluate, cases.values())
            scores = []
            with (args.output / "grades.jsonl").open("x", encoding="utf-8", newline="\n") as file:
                for row in results:
                    file.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                    file.flush()
                    scores.append(row)
    finally:
        if judge is not None:
            judge.close()

    statuses = Counter(row["verification_status"] for row in scores)
    acceptance_evidence = args.live and not args.smoke and statuses["needs_review"] == 0
    summary = {
        "dataset": args.dataset,
        "smoke": args.smoke,
        "acceptance_evidence": acceptance_evidence,
        "judge_model_requested": judge.model if judge else None,
        "graded_target": "authored_reference" if args.validate_authored else "candidate_predictions",
        **input_digest,
        "per_mode": dict(counts),
        "cases": len(scores),
        "prediction_missing": sum(row["judge_error"] == "missing_prediction" for row in scores),
        "cases_with_unverified_required_source": sum(
            "required_source_unverified" in row["deterministic"]["unresolved"] for row in scores
        ),
        "correct": sum(row["correct"] for row in scores),
        "critical": sum(row["critical"] for row in scores),
        "statuses": dict(statuses),
        "judge_errors": dict(Counter(row["judge_error"] for row in scores if row["judge_error"])),
    }
    _write_json(args.output / "summary.json", summary)
    if args.dataset in {"D80", "V1", "V2"}:
        _write_json(args.output / "spotcheck.json", spotcheck(scores, ratio=args.spotcheck_ratio))
    print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
    return 3 if args.live and statuses["needs_review"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
