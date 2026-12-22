"""Prepare a separated, unsigned workload for professional review.

Measurement here only covers the first mixed source-audit batch. Training-row
authoring effort must be timed separately once the corresponding gates open.
"""
from math import isfinite
from pathlib import Path

from .intake import review_digest
from .recovery import digest, load_json, publish, require


def assemble(root):
    """Return identifiers and review targets, never the proposed allocation key."""
    meta = load_json(root / "oracle-dev.json")
    for entry in meta["artifacts"]:
        if entry["path"] in {"drafts/oracle/review-A.json", "drafts/oracle/review-B.json"}:
            require(digest(root / entry["path"]) == entry["sha256"], "packet changed")
    items = [dict(task="K02", id=name, digest=sha, reference="drafts/oracle/review-{slot}.json",
                  check="Tự giải bằng phân số trước khi xem bất cứ kết quả đề xuất nào. "
                        "Kiểm người hưởng, mốc thời gian, phần bắt buộc, bảng tổng và dữ kiện thiếu.")
             for name, sha in meta["case_input_sha256"].items()]
    queue = load_json(root / "drafts/academic/review-queue.json")
    require(queue["draft_file_sha256"] == digest(root / "drafts/academic/notes.json"),
            "academic drafts changed")
    for row in queue["items"]:
        items.append(dict(task="K07", id=row["id"], digest=row["binding_sha256"],
                          reference=row["locator"], check="Kiểm định nghĩa, ví dụ, phản ví dụ, "
                          "nguồn và quyền từng thao tác. Xác định chủ thể quyền bản thảo."))
    audit = load_json(root / "evidence/official/BLHS-audit.json")
    for article in ("9", "12"):
        ref = audit["article_" + article]
        items.append(dict(task="K06", id="BLHS-"+article, digest=review_digest(ref),
                          reference=audit["reference"]["url"] + "#page=" + str(ref["page"]),
                          binding="evidence/official/BLHS-audit.json#article_" + article,
                          check="Đối chiếu nguyên văn từng khoản, chú thích sửa đổi và mốc áp dụng. "
                                "Xác nhận đầy đủ của seed, chỉ rõ sai khác hoặc phạm vi cần loại."))
    source = load_json(root / "evidence/K02/source-audit.json")
    clause = next(x for x in source["articles"] if x["article"] == "688")
    items.append(dict(task="K06", id="BLDS-688", digest=clause["body_sha256"],
                      reference="evidence/K02/source-audit.json#688",
                      check="Phân loại các nhánh chuyển tiếp và thời hiệu. Gắn ngày, điều kiện và nguồn."))
    require(len(items) == len({x["id"] for x in items}) == 16, "first batch size")
    return items


def pending(batch, slot):
    require(slot in {"A", "B"}, "unassigned slot")
    return [dict(**{k: v for k, v in x.items() if k != "reference"},
                 reference=x.get("reference", "").replace("{slot}", slot),
                 slot=slot, person_id=None, role=None, signed_utc=None, minutes=None,
                 independent_solution=None, sources=None, outcome=None, proof=None)
            for x in batch]


def measure(batch, submissions, *, verified):
    """Count actual work only. No signature verifier is supplied by this module."""
    unknown = dict(status="UNMEASURED", person_minutes=None)
    if not verified:
        return unknown
    expected = {(x["id"], slot): x["digest"] for x in batch for slot in ("A", "B")}
    total, people = 0, {}
    for row in submissions:
        if verified(row) is not True:
            return unknown
        key = (row["id"], row["slot"])
        require(key in expected and expected.pop(key) == row["digest"], "binding mismatch")
        person = row["person_id"]
        require(isinstance(person, str) and person.strip() and row["proof"], "missing evidence")
        ids = people.setdefault(row["id"], set())
        ids.add(person.strip().casefold())
        minutes = row["minutes"]
        require(type(minutes) in (int, float) and isfinite(minutes) and minutes > 0, "invalid time")
        total += minutes
    if expected or not people:
        return unknown
    require(all(len(ids) == 2 for ids in people.values()), "two reviewers required")
    return dict(status="TIMED_ONLY", person_minutes=total, item_count=len(batch))


def main():
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    dest = root / "drafts/review-001"
    queue = assemble(root)
    for slot in ("A", "B"):
        publish(dest / f"packet-{slot}.json", pending(queue, slot))
    publish(dest / "queue.json", dict(status="PENDING", tasks={"K02": 5, "K06": 3, "K07": 8},
                                       item_count=len(queue), assignments=2*len(queue),
                                       received=0, measurement=measure(queue, [], verified=None),
                                       scope="source audit only, excludes all release approvals",
                                       items=queue))


if __name__ == "__main__":
    main()
