"""K08 registration of case designs. No prompts, keys or test fingerprints."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import unicodedata

from .exclusions import check_split, normalize
from .recovery import PLAN, digest, load_json, publish, require, verify_plan

SEED = 20261214
MODES = ("QPPL_STRUCTURE", "QHPL_STRUCTURE", "VPPL_ELEMENTS", "CIVIL_INHERIT",
         "CRIMINAL_AGE", "TRUE_FALSE", "GENERAL_THEORY", "FREE_CHAT")
RUBRICS = (
    (("Giả định", 3), ("Quy định tường minh hoặc ngầm định", 3),
     ("Chế tài hoặc vắng mặt", 2), ("Đối chiếu đoạn", 2)),
    (("Chủ thể và năng lực", 3), ("Quyền và nghĩa vụ từng bên", 4),
     ("Khách thể", 2), ("Căn cứ", 1)),
    (("Bốn dấu hiệu", 2), ("Khách quan", 2), ("Chủ quan, lý trí và ý chí", 2),
     ("Chủ thể", 1), ("Khách thể", 1), ("Loại vi phạm và lý do", 2)),
    (("Di sản ròng", 2), ("Suất theo luật", 2), ("Phần bắt buộc 2/3 theo Điều 644", 2),
     ("Phần di chúc hoặc theo luật", 2), ("Bảng phân bổ và bảo toàn tổng", 2)),
    (("Tuổi khi thực hiện hành vi", 2), ("Khung và Điều 9", 3),
     ("Điều 12 và ngoại lệ", 3), ("Kết luận có căn cứ", 2)),
    (("Kết luận dòng đầu", 2), ("Căn cứ", 3), ("Giải thích điều kiện", 3),
     ("Phản ví dụ hoặc minh họa ngoại lệ", 2)),
    (("Định nghĩa", 3), ("Đặc điểm và phân biệt", 3), ("Minh họa", 2), ("Nguồn học thuật", 2)),
    (("Phạm vi và ý định", 2), ("Đáp án từng ý", 4), ("Giải thích và nguồn", 3),
     ("Giới hạn hoặc hỏi tiếp", 1)),
)


def rank(name):
    return sha256(f"{SEED}|{name}".encode()).hexdigest()


def components(rows):
    parent = {r["family_id"]: r["family_id"] for r in rows}

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    owners = {}
    for row in rows:
        for field in ("source_group", "graph", "variant_root"):
            token = normalize(row[field])
            require(token, "empty family feature")
            previous = owners.setdefault((field, token), row["family_id"])
            parent[find(row["family_id"])] = find(previous)
    result = defaultdict(list)
    for node in sorted(parent):
        result[find(node)].append(node)
    return sorted(tuple(group) for group in result.values())


def stratified(rows):
    """Rank inside topic/outcome cells. Spread topics with deterministic tie breaks."""
    cells = defaultdict(list)
    for row in sorted(rows, key=lambda r: rank(r["family_id"])):
        cells[row["topic"], row["outcome"]].append(row)
    ordered = []
    while cells:
        for cell in sorted(cells, key=lambda c: rank(cells[c][0]["family_id"])):
            ordered.append(cells[cell].pop(0))
            if not cells[cell]:
                del cells[cell]
    return ordered


def allocate(designs):
    require(len(designs) == 34 * len(MODES), "expected 34 open designs per mode")
    features = {"task", "topic", "issue", "graph", "outcome", "difficulty"}
    groups = defaultdict(list)
    output = []
    issues = set()
    for spec in designs:
        require(set(spec) == features and all(isinstance(v, str) and v.strip()
                and unicodedata.is_normalized("NFC", v) for v in spec.values()), "invalid design")
        require(spec["task"] in MODES and spec["outcome"] in {"exception", "clarify", "answer"}
                and spec["difficulty"] in {"easy", "medium", "hard"}, "unknown stratum")
        issue = normalize(spec["issue"])
        require(issue and issue not in issues, "duplicate issue")
        issues.add(issue)
        token = sha256(issue.encode()).hexdigest()[:20]
        groups[spec["task"]].append(dict(spec, family_id="fam_"+token, variant_root="root_"+token,
                                         source_group="original_"+token, kind="design"))
    for task in MODES:
        rows = groups[task]
        require(len(rows) == 34, "mode quota")
        for level in ("easy", "medium", "hard"):
            pool = stratified([x for x in rows if x["difficulty"] == level])
            n_val, n_train = (2, 10) if level == "medium" else (1, 5)
            n_dev = len(pool) - n_val - n_train
            require(n_dev == 5 if level == "medium" else n_dev in {2, 3}, "difficulty quota")
            targets = {"medium": "clarify", "hard": "exception"}
            for split, count in (("development", n_dev), ("validation", n_val), ("train", n_train)):
                for i in range(count):
                    want = targets.get(level, "answer") if i == 0 else "answer"
                    pick = next((j for j, r in enumerate(pool) if r["outcome"] == want), 0)
                    output.append(dict(pool.pop(pick), split=split))
        # Reservations have no text, answers, keys or real graph. Actual blind
        # components require custody-side checks and a separate K10 commitment.
        dev = [r for r in output if r["task"] == task and r["split"] == "development"]
        for i, row in enumerate(sorted(dev, key=lambda r: r["family_id"])):
            token = rank(f"reserve|{task}|{i}")[:20]
            output.append(dict(family_id="reserve_"+token, variant_root="slot_"+token,
                               source_group="reserved_"+token, graph="vacant_"+token, task=task,
                               difficulty=row["difficulty"], outcome=row["outcome"],
                               split="test", kind="reservation"))
    require(len(components(output)) == len(output) and not check_split(output),
            "merge related components and replace affected slots before lock")
    return sorted(output, key=lambda r: r["family_id"])


def validate_history(previous, current):
    by_id = {row["family_id"]: row for row in current}
    require(len(by_id) == len(current) and not check_split(current), "duplicate or cross split")
    for group in components(current):
        require(len({by_id[ident]["split"] for ident in group}) == 1,
                "normalized component crosses splits")
    for row in previous:
        require(by_id.get(row["family_id"]) == row, "immutable assignment changed")


def logical(obj):
    return sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def build_locks(allocation):
    base = Path.home() / ".codex/vietlaw-v3"
    plan = base / "02-planning"
    verify_plan(plan)
    rules = load_json(plan / "ACCEPTANCE.json")
    token = load_json(base / "03-knowledge/tokenizer-probe.json")
    pilot = []
    for mode in MODES:
        ids = [r["family_id"] for r in allocation if r["task"] == mode and r["split"] == "development"]
        pilot.extend(sorted(ids, key=rank)[:5])
    rubric = dict(modes={mode: [dict(item=k, weight=v) for k, v in rubric]
                         for mode, rubric in zip(MODES, RUBRICS, strict=True)},
                  grading="Binary atomic items divided evenly within each weight. Severe error makes primary 0.",
                  missing=["decisive fact", "effect", "minimum clarification", "conditional branches"],
                  source_sha256=digest(plan / "11-EVALUATION-AND-RUBRIC.md"))
    protocol = dict(version="3.0-plan.2", plan_manifest_sha256=PLAN, split_seed=SEED,
                    research=rules["research"], design=rules["design_lock"],
                    primary_denominator="all final families, timeout or empty=0",
                    stages=["draft", "checked", "final"], threshold_policy=rules["data"],
                    safety=dict(groups=4, per_group=8, separate=True),
                    pilot_seed=23, pilot_family_ids=pilot, independent_reviews=2,
                    collision=dict(ngram=5, jaccard=.80, manual_from=.70, graph=True,
                                   semantic_review=True, quarantine="connected component"),
                    rules_sha256={name: digest(next(plan.glob(name + "-*.md")))
                                  for name in ("06", "07", "08", "09", "10", "11", "19")},
                    model_revision=token["model_revision"], template_sha256=token["template_sha256"],
                    max_tokens=dict(prompt=1536, target_with_eos=512, total=2048),
                    custody_required=True, actual_test_locked=False)
    split = dict(version="registration-001", split_seed=SEED, schedule="SHA256(seed|family_id)",
                 order=["test reservations", "development", "validation", "train"],
                 family_registry=logical(allocation), protocol_sha256=logical(protocol),
                 rubric_sha256=logical(rubric), reservation_count=80, sealed_test=None,
                 split_by_id={r["family_id"]: r["split"] for r in allocation})
    return {"families.json": allocation, "rubric.lock": rubric, "protocol.lock": protocol,
            "split.lock": split}


def validate_lock(locks):
    rows = locks["families.json"]
    feed = [{key: r[key] for key in ("task", "topic", "issue", "graph", "outcome", "difficulty")}
            for r in rows if r["kind"] == "design"]
    require(allocate(feed) == rows, "registration drift")
    require(locks == build_locks(rows), "lock drift")
    for task in MODES:
        subset = [x for x in rows if x["task"] == task]
        require(Counter(x["split"] for x in subset) ==
                {"train": 20, "validation": 4, "development": 10, "test": 10}, "wrong quota")
        for split in ("development", "test"):
            require(Counter(x["outcome"] for x in subset if x["split"] == split) ==
                    {"clarify": 1, "exception": 1, "answer": 8}, "wrong outcomes")


def main():
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    paths = [root / "drafts/families/curated" / name for name in
             ("civil.json", "structure.json", "concepts.json", "logic.json")]
    allocation = allocate([spec for path in paths for spec in load_json(path)])
    locks = build_locks(allocation)
    validate_lock(locks)
    for name, payload in locks.items():
        path = root / name
        if path.exists():
            require(load_json(path) == payload, "allocate a new registration for any changes")
        else:
            publish(path, payload)
    validate_lock({name: load_json(root / name) for name in locks})
    print(json.dumps({"registration": logical(allocation), "open_designs": 272,
                      "reservations_only": 80, "test_content": 0}))


if __name__ == "__main__":
    main()
