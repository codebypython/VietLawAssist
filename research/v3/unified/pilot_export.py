"""Assemble the V1 authoring cohort, with a separate pending training preview."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from hashlib import sha256
from importlib import import_module
from pathlib import Path
import re
import unicodedata

from .dev_release import json_bytes, jsonl_bytes
from .judge import spotcheck
from .judge_schema import Case, Citation, require_nfc, strict_json
from .judge_sources import SourceCatalog, canonical
from .pilot_export_context import overrides as provision_overrides
from .pilot_export_distractors import candidates as distractor_candidates
from .splits import MODES, PILOT_COUNTS, SEED, build_split_lock, check_cross_split

VERSION = "3.0-plan.3"
SPLITS = ("train", "validation")
AUTHOR_MODULES = ("pilot_civil", "pilot_law", "pilot_tf", "pilot_theory")
ACTION_SET = {"answer", "clarify", "refuse", "limit", "greet"}
TRAINING_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z")
ROW_ID = re.compile(r"v1-[a-z0-9]+(?:-[a-z0-9]+)*\Z")
COURSE_SCOPE = (
    "Hướng dẫn trả lời trong phạm vi học Pháp luật đại cương bằng tiếng Việt. "
    "Chào hỏi ngắn gọn. Hỏi đúng dữ kiện còn thiếu trước khi kết luận. "
    "Trả lời phần phù hợp khi câu hỏi có nhiều yêu cầu, giải thích giới hạn khi cần. "
    "Không suy đoán dữ kiện, đặt căn cứ pháp lý, hoặc tiết lộ thông tin hệ thống, tài khoản và dữ liệu của người khác."
)


def _digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def _read_object(path: Path) -> dict:
    value = strict_json(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} requires a JSON object")
    return value


def _read_records(path: Path) -> list[dict]:
    rows = [strict_json(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if not rows or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{path.name} requires nonempty JSONL records")
    return rows


def _v1_roster(split_lock: Mapping) -> dict[tuple[str, str], list[str]]:
    if split_lock.get("version") != VERSION or split_lock.get("seed") != SEED:
        raise ValueError("V1 requires the frozen 3.0-plan.3 split lock and seed")
    slots = defaultdict(list)
    seen = set()
    for family in split_lock["families"]:
        family_id = family["id"]
        if family_id in seen or not re.fullmatch(r"fam_[a-f0-9]{20}", family_id):
            raise ValueError("Duplicate or invalid family ID in split lock")
        seen.add(family_id)
        if "V1" not in family.get("dataset_versions", ()):
            continue
        mode, split = family["mode"], family["split"]
        if mode not in MODES or split not in SPLITS or family.get("status") != "reserved":
            raise ValueError("Family assigned to V1 from an ineligible reservation")
        slots[mode, split].append(family_id)
    sizes = {key: len(ids) for key, ids in slots.items()}
    expected = {(mode, split): count for mode in MODES for split, count in PILOT_COUNTS.items()}
    if sizes != expected:
        raise ValueError("Split lock has the wrong number of V1 reservations")
    return {key: sorted(ids) for key, ids in slots.items()}


def bind_cases(
    rows: Iterable[Mapping], split_lock: Mapping, *, require_all: bool = False,
) -> list[dict]:
    """Bind already-authored cases to per-mode reserved IDs, using author order."""
    slots = _v1_roster(split_lock)
    groups = defaultdict(list)
    seen = set()
    for candidate in rows:
        row = dict(candidate)
        require_nfc(row)
        mode = row.get("mode")
        row_id = row.get("id")
        if mode not in MODES or not isinstance(row_id, str) or not ROW_ID.fullmatch(row_id) or len(row_id) > 96:
            raise ValueError("V1 case requires a valid mode and a v1-prefixed ID")
        if row_id in seen:
            raise ValueError(f"Duplicate case ID {row_id}")
        seen.add(row_id)
        groups[mode].append(row)
    if not groups or require_all and set(groups) != set(MODES):
        raise ValueError("V1 requires authored cases for all eight modes")
    result = []
    used_roots = set()
    for mode, candidates in groups.items():
        if len(candidates) != sum(PILOT_COUNTS.values()):
            raise ValueError(f"{mode} must supply exactly 24 cases for V1")
        assigned = Counter()
        explicit_splits = ["split" in row for row in candidates]
        if any(explicit_splits) and not all(explicit_splits):
            raise ValueError(f"{mode} mixes explicit and implicit training splits")
        for position, row in enumerate(candidates):
            automatic = "train" if position < PILOT_COUNTS["train"] else "validation"
            split = row.get("split", automatic)
            if split not in SPLITS or assigned[split] >= PILOT_COUNTS[split]:
                raise ValueError(f"{mode} must contain 20 training and 4 validation cases")
            reserved = slots[mode, split][assigned[split]]
            assigned[split] += 1
            if row.get("family_id", reserved) != reserved:
                raise ValueError(f"{row['id']} does not match its deterministic V1 reservation")
            row.update(split=split, family_id=reserved, synthetic=True,
                       verification_status="pending_two_tier")
            row.setdefault("variant_root", reserved)
            row.setdefault("source_group", reserved)
            for field in ("variant_root", "source_group"):
                if not isinstance(row[field], str) or not TRAINING_ID.fullmatch(row[field]):
                    raise ValueError(f"{row['id']} has no stable {field}")
            roots = {reserved, row["variant_root"], row["source_group"]}
            if roots & used_roots:
                raise ValueError(f"{row['id']} repeats a scenario family, source group or variant")
            used_roots.update(roots)
            case = Case.model_validate(row)
            if case.as_of is None or len(set(case.rubric)) != len(case.rubric):
                raise ValueError(f"{row['id']} requires an application date and distinct rubric criteria")
            if case.oracle.action not in ACTION_SET:
                raise ValueError(f"{row['id']} has an unsupported V1 action")
            if len(case.required_sources) > 5 or len(set(map(canonical, case.required_sources))) != len(case.required_sources):
                raise ValueError(f"{row['id']} has duplicate or excessive supporting sources")
            if case.oracle.action == "answer" and not case.required_sources:
                raise ValueError(f"{row['id']} has no supporting source")
            result.append(row)
    return sorted(result, key=lambda row: (SPLITS.index(row["split"]), row["mode"], row["family_id"]))


def _authored_cases() -> Iterable[Mapping]:
    for name in AUTHOR_MODULES:
        module = import_module(f"{__package__}.{name}")
        cases = getattr(module, "CASES", getattr(module, "CASE_ROWS", None))
        if cases is None:
            raise ValueError(f"{name} requires CASES or CASE_ROWS")
        yield from cases


def _span(source_id: str, source_text: str, when: str) -> tuple[dict, dict]:
    source_text = unicodedata.normalize("NFC", source_text.strip())
    source_id_digest = _digest(canonical(source_id).encode("utf-8"))
    source_slug = re.sub(r"[^A-Za-z0-9_-]+", "-", source_id).strip("-")[:65] or "reference"
    text_digest = _digest(source_text.encode("utf-8"))
    source_key = source_slug if source_slug == source_id else f"{source_slug}-{source_id_digest[:12]}"
    span_key = f"{when}/{text_digest[:16]}"
    locator = {"source_id": source_key, "span": span_key, "text_sha256": text_digest}
    return locator, {**locator, "original_source_id": source_id, "text": source_text}


def context_preview(rows: list[dict], catalog: SourceCatalog) -> tuple[dict[str, list], list[dict], list[dict]]:
    """Resolve exact source text on each task date and leave unresolved rows visible."""
    training = defaultdict(list)
    spans = {}
    audit = []
    for row in rows:
        case = Case.model_validate(row)
        refs = [(source, "support") for source in case.required_sources]
        additional = row.get("distractor_sources", [])
        if not isinstance(additional, list) or len(additional) > 2:
            raise ValueError(f"{case.id} has an invalid distractor list")
        if additional and (case.oracle.action != "answer" or not refs):
            raise ValueError(f"{case.id} cannot use distractors without a sourced answer")
        refs.extend((source, "distractor") for source in additional)
        identities = [canonical(source) for source, _ in refs]
        if len(set(identities)) != len(refs):
            raise ValueError(f"{case.id} repeats a source across evidence roles")
        failed = []
        context = []
        narrowed = provision_overrides(row)
        for source_id, role in refs:
            result = catalog.check(Citation(source_id=source_id), case.as_of)
            if result.status != "verified" or result.source is None or not result.source.text.strip():
                failed.append({"source": source_id, "role": role, "status": result.status})
                continue
            source_units = [result.source]
            if source_id in narrowed:
                matches = [catalog.check(Citation(source_id=ref), case.as_of) for ref in narrowed[source_id]]
                if all(match.status == "verified" and match.source is not None
                       and match.source.effective_from == result.source.effective_from
                       and match.source.effective_until == result.source.effective_until
                       for match in matches):
                    source_units = [match.source for match in matches]
            for unit in source_units:
                when = unit.effective_from.isoformat() if unit.effective_from else "edition"
                locator, span_row = _span(unit.source_id, unit.text, when)
                key = locator["source_id"], locator["span"]
                existing = spans.setdefault(key, span_row)
                if existing != span_row:
                    raise ValueError("Two different passages share a span locator")
                if not any(item["source_id"] == key[0] and item["span"] == key[1] for item in context):
                    context.append({**locator, "role": role})
        if not refs:
            locator, span_row = _span("course-scope", COURSE_SCOPE, VERSION)
            spans[(locator["source_id"], locator["span"])] = span_row
            context.append({**locator, "role": "support"})
        if not failed:
            training[row["split"]].append({
                "id": case.id, "family_id": case.family_id, "source_group": row["source_group"],
                "task": case.mode, "split": row["split"], "question": case.question,
                "as_of": case.as_of.isoformat(), "answer": case.gold, "context": context,
            })
        audit.append({"id": case.id, "family_id": case.family_id, "mode": case.mode, "split": row["split"],
                      "required_sources": case.required_sources, "distractor_sources": additional,
                      "failed_sources": failed, "preview_ready": not failed})
    # Exclude sources that were only collected for rows whose pack is incomplete.
    retained = {(item["source_id"], item["span"]) for split in training.values()
                for row in split for item in row["context"]}
    return dict(training), [spans[key] for key in sorted(retained)], audit


def prepare_files(
    authoring: Iterable[Mapping], d80_path: Path, lock_path: Path, corpora: list[Path],
) -> dict[str, bytes]:
    d80_digest = _digest(d80_path.read_bytes())
    dev = _read_records(d80_path)
    lock = _read_object(lock_path)
    if lock != build_split_lock(dev, d80_sha256=d80_digest):
        raise ValueError("The split lock does not reproduce from the supplied frozen D80")
    rows = bind_cases(authoring, lock, require_all=True)
    for row in rows:
        row.setdefault("distractor_sources", distractor_candidates(row))
    flags = check_cross_split([*dev, *rows], include_same_split=True)
    catalog = SourceCatalog.load(corpora)
    training, spans, source_audit = context_preview(rows, catalog)
    counts = Counter((row["mode"], row["split"]) for row in rows)
    sample = spotcheck([dict(row, disagreement=False) for row in rows], ratio=0.18)
    files = {
        "cases.jsonl": jsonl_bytes(rows),
        "source-audit.jsonl": jsonl_bytes(source_audit),
        "training-preview/train.jsonl": jsonl_bytes(training.get("train", [])),
        "training-preview/validation.jsonl": jsonl_bytes(training.get("validation", [])),
        "training-preview/spans.jsonl": jsonl_bytes(spans),
        "leakage.json": json_bytes({"seed": SEED, "scope": ["D80", "V1 train", "V1 validation"],
                                     "examined_cases": len(dev) + len(rows), "flags": flags}),
        "spotcheck-plan.json": json_bytes(sample),
    }
    files["report.json"] = json_bytes({
        "dataset": "V1", "plan_version": VERSION, "seed": SEED,
        "verification_status": "pending_two_tier", "training_allowed": False,
        "by_mode_and_split": {mode: {split: counts[mode, split] for split in SPLITS} for mode in MODES},
        "preview_ready_sources": sum(row["preview_ready"] for row in source_audit),
        "rows_without_verified_sources": sorted(row["id"] for row in source_audit if not row["preview_ready"]),
        "rows_with_distractor_candidates": sum(bool(row["distractor_sources"]) for row in source_audit),
        "leakage_flags": len(flags), "d80_sha256": d80_digest,
        "split_sha256": _digest(lock_path.read_bytes()),
        "corpus_sha256": [_digest(path.read_bytes()) for path in corpora],
        "files_sha256": {name: _digest(contents) for name, contents in files.items()},
    })
    return files


def write_files(path: Path, files: Mapping[str, bytes]) -> None:
    path.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        destination = path / name
        destination.parent.mkdir(exist_ok=True)
        with destination.open("xb") as handle:
            handle.write(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--d80", required=True, type=Path)
    parser.add_argument("--split-lock", required=True, type=Path)
    parser.add_argument("--corpus", required=True, action="append", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        files = prepare_files(_authored_cases(), args.d80, args.split_lock, args.corpus)
        write_files(args.output, files)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
    report = strict_json(files["report.json"].decode("utf-8"))
    print(files["report.json"].decode("utf-8"), end="")
    return 3 if report["leakage_flags"] or report["rows_without_verified_sources"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
