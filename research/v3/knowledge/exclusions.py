"""Deny legacy provenance. The private matcher has no file, model or logging API."""
import re
import unicodedata
from collections import Counter

from .recovery import BASE, digest, git, load_json, publish, verify_plan

FORBIDDEN = (
    "legacy_training", "model_weights_or_config", "legacy_examples_or_solutions",
    "blind_or_holdout", "real_student_material", "private_ocr_or_pdf",
    "notebooks_or_experiments", "synthetic_fixture", "unreviewed_solver",
)


def exclusions():
    from pathlib import Path
    base = Path.home() / ".codex/vietlaw-v3"
    verify_plan(base / "02-planning")
    metadata = base / "01-foundation/qa-inputs.json"
    manifest = base / "01-foundation/MANIFEST.json"
    from .recovery import AUDIT
    import json
    if digest(manifest) != AUDIT or digest(metadata) != json.loads(
            manifest.read_text("utf-8-sig"))["files"]["qa-inputs.json"]["sha256"]:
        raise ValueError("untrusted legacy metadata")
    frozen = json.loads(metadata.read_text("utf-8-sig"))
    blocked = sorted({value for path, value in frozen.items()
                      if "15k" in path.casefold() or "/training/" in path})
    if any(not re.fullmatch("[0-9a-f]{64}", h) for h in blocked):
        raise ValueError("unknown metadata format")
    # Count risk categories using Git tree names alone, without requesting blobs.
    paths = git(Path.cwd(), "ls-tree", "-r", "--name-only", BASE).splitlines()
    tags = Counter()
    for name in paths:
        for tag, pattern in {
            "evaluation": r"holdout|blind|/eval/|benchmark",
            "old_training": r"15k|/training/|dataset_gold|finetun",
            "model": r"adapter|checkpoint|gguf|lora",
            "exam": r"exam_dropbox|student",
            "notebook": r"\.ipynb$",
        }.items():
            if re.search(pattern, name, re.I):
                tags[tag] += 1
    inventory = base / "03-knowledge/inventory-rights.json"
    sources = load_json(inventory)
    return dict(owner="03", default="DENY", excluded=FORBIDDEN,
                foundation=BASE, metadata_sha256=digest(metadata),
                foundation_path_count=len(paths), overlapping_path_flags=dict(tags),
                frozen_legacy_digests=blocked, inventory_sha256=digest(inventory),
                non_question_sources=[r["source_id"] for r in sources["sources"]],
                allowed_origin="original with separately verified provenance",
                private_overlap="PENDING_CUSTODIAN", sealed_material_read=False,
                thresholds={"word_ngram": 5, "near": .80, "manual_review_from": .70},
                policy="Only in private custody. Return candidate ID and reason codes only. "
                       "Require semantic review and graph mapping before release.")


def allow_new(origin, sha, catalogue, approved):
    """An independently checked allowlist is required even on hash misses."""
    return bool(origin == "original" and re.fullmatch("[a-f0-9]{64}", sha)
                and catalogue["default"] == "DENY" and sha in approved
                and sha not in catalogue["frozen_legacy_digests"])


def normalize(text):
    folded = unicodedata.normalize("NFC", text).casefold()
    return " ".join(re.findall(r"[^\W_]+", folded))


def masked(item):
    text = normalize(item["text"])
    for name in sorted(item["entities"], key=len, reverse=True):
        entity = normalize(name)
        if entity:
            text = re.sub(r"\b" + re.escape(entity) + r"\b", "entity", text)
    return re.sub(r"\d+", "number", text)


def grams(text):
    words = normalize(text).split()
    return {tuple(words[i:i + 5]) for i in range(len(words) - 4)}


def compare_private(candidate, references):
    """Custodian-side all-pairs scan. Supply answers stripped of public boilerplate.

    No hits cannot certify rights, graph annotations, semantic review, or coverage.
    Never return a score, matching key, fingerprint or reference position.
    """
    if not references:
        return ["REFERENCE_MISSING"]
    codes = set()
    seen = False
    try:
        for reference in references:
            seen = True
            for x in (candidate, reference):
                if (not normalize(x["text"]) or not x["graph"]
                        or not isinstance(x["entities"], list)):
                    return ["INCOMPLETE"]
            if candidate["graph"] == reference["graph"]:
                codes.add("GRAPH")
            if normalize(candidate["text"]) == normalize(reference["text"]):
                codes.add("EXACT")
            a, b = masked(candidate), masked(reference)
            if a == b:
                codes.add("MASKED")
            for left, right in [(candidate["text"], reference["text"]), (a, b)]:
                first, second = grams(left), grams(right)
                ratio = len(first & second) / max(1, len(first | second))
                if ratio >= .8:
                    codes.add("NEAR")
                elif ratio >= .7:
                    codes.add("REVIEW")
            if grams(candidate["answer"]) & grams(reference["answer"]):
                codes.add("ANSWER")
    except (TypeError, KeyError, AttributeError, ValueError):
        return ["INCOMPLETE"]
    return sorted(codes) if seen else ["REFERENCE_MISSING"]


def check_split(items):
    seen = {}
    for item in items:
        if not item.get("split"):
            return ["INCOMPLETE"]
        for field in ("family_id", "source_group", "graph", "variant_root"):
            if not item.get(field):
                return ["INCOMPLETE"]
            if seen.setdefault((field, item[field]), item["split"]) != item["split"]:
                return ["CROSS_SPLIT"]
    return []


if __name__ == "__main__":
    from pathlib import Path
    publish(Path.home() / ".codex/vietlaw-v3/03-knowledge/exclusions.json", exclusions())
