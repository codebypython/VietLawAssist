"""Build the owner-03 checkpoint 006 draft source-review routes offline."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from .academic_crosswalk import canonical_target
from .recovery import checked_path, publish, require, verify


INDEX = "drafts/coordination-005/index.json"
REVIEW = "evidence/k07-b005/review.json"
ORIGINAL = "drafts/academic/notes.json"
BATCH_ROOT = "drafts/review-legal-002"
BATCHES = f"{BATCH_ROOT}/BATCHES.json"
PINS = {
    INDEX: "54957d8355527e92ac289133ee401081d5ca4eae6e15450a7d149b0cf0bb22cd",
    REVIEW: "5d8b43369248145c5ab2f71cb05b4f1cd59c8b6801c3ff0214826720ec03cec0",
    ORIGINAL: "90a07bbae8bfb50a0d32aca156368143ed08c5397fafb9f124eb581164e9463a",
    BATCHES: "4373cc723bb3dc42aa1707caa2b218de7e8e84481fec72b0e2ba83992dfb3c28",
}
NOTE_IDS = tuple(f"AC-{number:02}" for number in range(1, 9))
BATCH_PATH = re.compile(r"([AB])/(K06-[123]-[0-9]{3})\.json")
EXPECTED_BATCHES = {f"K06-{group}-{number:03}"
                    for group, count in ((1, 3), (2, 7), (3, 46))
                    for number in range(1, count + 1)}

# Reviewed prose is pinned above. These are explicit locators in the revised notes,
# transcribed here so a range or a topic label cannot be mistaken for an exact key.
REVISED_REFS = {
    "AC-01": (),
    "AC-02": ("BLDS2015:494", "BLDS2015:495", "BLDS2015:496", "BLDS2015:497",
              "BLDS2015:498", "BLDS2015:499"),
    "AC-03": (),
    "AC-04": ("BLDS2015:612", "BLDS2015:615", "BLDS2015:644", "BLDS2015:650",
              "BLDS2015:651", "BLDS2015:652", "BLDS2015:658"),
    "AC-05": ("BLHS2015:7", "BLHS2015:9", "BLHS2015:12"),
    "AC-06": ("BLDS2015:21:2", "BLDS2015:21:4"),
    "AC-07": (),
    "AC-08": ("BLDS2015:494",),
}

# The labels used for the three amending instruments are local lookup keys.
# Keep the official numbers explicit, including when the K06 queue has no item.
INSTRUMENTS = {
    "LUAT122017": "12/2017/QH14",
    "LUAT862025": "86/2025/QH15",
    "LUAT592024": "59/2024/QH15",
}

# Each group's sentence is a human review task. Checkpoints with several locators
# keep the same scope note on each route so either review direction remains usable.
GUIDANCE = {
    "AC-01": (
        ("VBQPPL2015:2 VBQPPL2025:2 VBQPPL2025:72",
         "Nếu cần định nghĩa theo luật, xác minh đúng ấn bản và hiệu lực theo ngày cần xét. "
         "Tách khái niệm văn bản quy phạm pháp luật khỏi cấu trúc của từng quy phạm."),
    ),
    "AC-02": (
        ("BLDS2015:494", "Kiểm tra căn cứ cho việc sử dụng không trả tiền và hoàn trả chính tài sản."),
        ("BLDS2015:495 BLDS2015:496 BLDS2015:497 BLDS2015:498 BLDS2015:499",
         "Chọn điều hoặc khoản theo chủ thể, quyền hoặc nghĩa vụ đang minh họa. "
         "Đối chiếu riêng bảo quản, hoàn trả và mục đích sử dụng."),
        ("BLDS2015:554", "Chỉ rà nếu giữ ví dụ gửi giữ. Kiểm tra thỏa thuận bảo quản và hoàn trả."),
        ("BLDS2015:21 BLDS2015:117",
         "Chỉ rà khi phân tích việc giao kết. Xác định tuổi, loại giao dịch và vai trò của đại diện."),
    ),
    "AC-03": (
        ("BLHS2015:10:1 BLHS2015:10:2 BLHS2015:11:1 BLHS2015:11:2",
         "Cách ly bốn khoản báo DIFF_CONTENT. Đối chiếu đúng ranh giới khoản trong bản chính thức "
         "và ghi nhận riêng lý trí, ý chí ở từng dạng lỗi."),
        ("BLDS2015:584:1 BLDS2015:584:2",
         "Chỉ rà cho tình huống bồi thường ngoài hợp đồng. Xác minh căn cứ phát sinh và ngoại lệ "
         "của từng khoản trước khi liên hệ với tình tiết."),
    ),
    "AC-04": (
        ("BLDS2015:611 BLDS2015:612", "Xác nhận mốc mở thừa kế, tài sản riêng và tỷ lệ quyền trong tài sản chung."),
        ("BLDS2015:615 BLDS2015:658", "Tách phạm vi thực hiện nghĩa vụ khỏi thứ tự thanh toán."),
        ("BLDS2015:620 BLDS2015:620:2 BLDS2015:621 BLDS2015:644 BLDS2015:644:2",
         "Kiểm điều kiện bảo vệ, khoản ngoại lệ, việc từ chối và trường hợp không có quyền hưởng. "
         "Xác minh phần đã nhận trước khi xác định phần còn thiếu."),
        ("BLDS2015:630 BLDS2015:643", "Kiểm tính hợp pháp và hiệu lực của di chúc theo dữ kiện."),
        ("BLDS2015:650 BLDS2015:651 BLDS2015:652",
         "Tách trường hợp chia theo pháp luật, hàng thừa kế và thế vị khi có liên quan."),
        ("BLDS2015:688 BLDS2015:689",
         "Xác minh mốc 01/01/2017 và điều kiện chuyển tiếp theo hồ sơ, kể cả thời hiệu nếu phát sinh."),
    ),
    "AC-05": (
        ("BLHS2015:7 BLHS2015:7:2 BLHS2015:7:3",
         "Đối chiếu ngày hành vi và phiên bản áp dụng. Kiểm riêng quy định có lợi và bất lợi."),
        ("BLHS2015:9 BLHS2015:9:1 BLHS2015:12 BLHS2015:12:1 BLHS2015:12:2",
         "Xác minh ngày sinh, ngày hành vi, tội danh và mức cao nhất của khung. Đối chiếu cả danh mục "
         "và loại tội ở nhóm tuổi giới hạn. Rà phần cuối bị thiếu của Điều 9 theo bản chính thức."),
        ("LUAT122017:1:2 LUAT122017:1:3",
         "Xác minh nội dung sửa Điều 9, Điều 12 và mốc 01/01/2018 trên bản luật được xác thực."),
        ("LUAT862025:3 LUAT862025:4 BLHS2015:248 BLHS2015:249 BLHS2015:250 BLHS2015:251 BLHS2015:252",
         "Rà mốc 01/07/2025 và nhánh có lợi, bất lợi theo từng tội danh. Kiểm riêng Điều 250 và Điều 252 "
         "để xác định chuyển tiếp theo thời điểm và giai đoạn tố tụng."),
        ("LUAT592024:177 LUAT592024:178 LUAT592024:179",
         "Kiểm mốc 01/01/2026, ngoại lệ thời điểm tại Điều 178 và chuyển tiếp theo giai đoạn tại Điều 179."),
        ("BLHS2015:14 BLHS2015:15 BLHS2015:16",
         "Chỉ mở nhánh này khi câu hỏi liên quan đến giai đoạn thực hiện. Kiểm căn cứ riêng theo tội danh và tuổi."),
    ),
    "AC-06": (
        ("BLDS2015:21 BLDS2015:21:2 BLDS2015:21:4",
         "So cùng một loại giao dịch giữa nhóm dưới 6 và nhóm từ đủ 15 đến dưới 18. "
         "Đối chiếu từng khoản và ngoại lệ trước khi duyệt phản ví dụ."),
        ("BLDS2015:21:3", "Chỉ thêm khi tóm tắt toàn điều. Kiểm ngoại lệ nhu cầu sinh hoạt phù hợp lứa tuổi."),
    ),
    "AC-07": (
        ("BLDS2015:3 BLDS2015:5",
         "Chỉ rà nếu đưa tập quán dân sự vào ví dụ. Kiểm điều kiện, giới hạn và nguyên tắc áp dụng."),
        ("HP2013:16:1 HP2013:16:2",
         "Chỉ rà nếu luận điểm về bình đẳng hoặc không phân biệt đối xử. Xác minh đúng khoản "
         "của Hiến pháp và phiên bản áp dụng."),
        ("BLDS2015:463 BLDS2015:466",
         "Nếu giữ ví dụ về khoản vay, đối chiếu căn cứ hình thành quan hệ và nghĩa vụ trả nợ."),
        ("VBQPPL2025:4", "Khi phân loại nguồn của nghĩa vụ, kiểm loại văn bản, thẩm quyền và phiên bản theo ngày."),
    ),
    "AC-08": (
        ("BLDS2015:494", "Xác định phần câu hỏi chỉ yêu cầu giải thích giao dịch mượn."),
        ("BLDS2015:21 BLDS2015:117:1 BLDS2015:117:2",
         "Tách năng lực theo tuổi, điều kiện hiệu lực và yêu cầu về hình thức khi luật quy định."),
        ("BLDS2015:158 BLDS2015:188 BLDS2015:195",
         "Xác minh tư cách chủ sở hữu hoặc người được giao tài sản và căn cứ định đoạt. "
         "Kiểm giới hạn quyền chiếm hữu theo giao dịch và điều kiện với người không phải chủ sở hữu."),
        ("BLDS2015:135 BLDS2015:138 BLDS2015:141 BLDS2015:142 BLDS2015:143",
         "Khi có người đại diện, kiểm căn cứ, phạm vi và việc có hay vượt quá quyền đại diện."),
        ("BLDS2015:688 BLDS2015:689", "Hỏi ngày giao dịch và tình trạng thực hiện để xác định chuyển tiếp."),
    ),
}

NOTE_ACTIONS = {
    "AC-01": "Xác định loại hồ sơ, cơ quan, ngày và căn cứ thời hạn. "
             "Với ví dụ giả định, ghi riêng chỗ cần tìm nếu chưa có chế tài hoặc điều dẫn chiếu.",
    "AC-02": "Giữ ba thành phần chủ thể, nội dung và khách thể. Ghi căn cứ riêng cho từng quyền, nghĩa vụ.",
    "AC-03": "Nêu nghĩa vụ hoặc điều cấm cụ thể theo chế độ áp dụng. Kiểm nhân quả khi cần quy hậu quả.",
    "AC-04": "Xác minh ngày mở thừa kế, tỷ lệ sở hữu, nghĩa vụ, di chúc và người hưởng trước khi duyệt phép chia.",
    "AC-05": "Ghi phiên bản, ngày hành vi, tội danh, khung và ngoại lệ. "
             "Yêu cầu bổ sung mục rà chính thức cho văn bản sửa đổi chưa có trong K06.",
    "AC-06": "Ghi một loại giao dịch và hai nhóm tuổi cụ thể. Xác minh ngoại lệ của từng nhóm.",
    "AC-07": "Xác định căn cứ pháp lý của nghĩa vụ trong ví dụ. Kiểm chủ thể, thẩm quyền và phạm vi áp dụng.",
    "AC-08": "Hỏi tư cách người định đoạt, tuổi, loại tài sản, ngày giao dịch và phạm vi đại diện.",
}

RESOLUTION_ACTIONS = {
    "EXACT_QUEUE_ITEM": "Mở đúng mục K06 và xác minh ấn bản, phạm vi điều khoản và ngày áp dụng.",
    "ARTICLE_QUEUE_ITEM_ONLY": "Mở mục K06 cấp điều. Ghi phạm vi khoản hoặc điểm cần kiểm và "
                               "ghim vị trí chính thức trước khi duyệt.",
    "UNRESOLVED_NO_QUEUE_ITEM": "Bổ sung mục rà K06 và nguồn chính thức đúng ấn bản trước khi duyệt.",
}


def read_pinned(root, relative, expected_sha, expected_size=None):
    raw = checked_path(root, relative).read_bytes()
    require(sha256(raw).hexdigest() == expected_sha, f"digest changed for {relative}")
    require(expected_size is None or len(raw) == expected_size, f"size changed for {relative}")
    return json.loads(raw)


def index_batches(owner_root, manifest):
    require(manifest["status"] == "PENDING_REVIEW" and manifest["slots"] == 2
            and manifest["human_signatures"] == manifest["approved"] == 0, "unexpected K06 gate")
    batches = defaultdict(dict)
    for descriptor in manifest["files"]:
        match = BATCH_PATH.fullmatch(descriptor["path"])
        if not match:
            continue
        slot, batch_id = match.groups()
        require(slot not in batches[batch_id], "duplicate K06 batch slot")
        batches[batch_id][slot] = descriptor
    require(set(batches) == EXPECTED_BATCHES, "unexpected K06 batch inventory")

    index = {}
    for batch_id, slots in sorted(batches.items()):
        require(slots.keys() == {"A", "B"}, f"missing review slot for {batch_id}")
        documents = {}
        for slot, descriptor in sorted(slots.items()):
            path = f"{BATCH_ROOT}/{descriptor['path']}"
            document = read_pinned(owner_root, path, descriptor["sha256"], descriptor["bytes"])
            require((document["batch"], document["slot"], document["state"], document["approval"])
                    == (batch_id, slot, "PENDING", False), f"invalid review slot for {path}")
            documents[slot] = document
        require(documents["A"]["items"] == documents["B"]["items"], f"K06 slots differ in {batch_id}")
        require(all(documents["A"][key] == documents["B"][key]
                    for key in ("queue_sha256", "academic_sha256")), f"K06 slot inputs differ in {batch_id}")
        for item in documents["A"]["items"]:
            target = item["target"]
            canonical_target(target)
            require(item["task"] == "K06" and target not in index, f"invalid K06 item for {target}")
            index[target] = {
                "target": target,
                "batch_id": batch_id,
                "item_id": item["id"],
                "item_sha256": item["item_sha256"],
                "priority": item["priority"],
                "pending": item["pending"],
                "slots": {slot: {"path": f"{BATCH_ROOT}/{descriptor['path']}",
                                 "sha256": descriptor["sha256"]}
                          for slot, descriptor in sorted(slots.items())},
            }
    return index, sum(map(len, batches.values()))


def make_candidate(target, origins, entries, pointers, queue_index, risk_ids, task):
    code, article, _, _ = canonical_target(target)
    queue = queue_index.get(target)
    resolution = "EXACT_QUEUE_ITEM"
    if queue is None:
        queue = queue_index.get(f"{code}:{article}")
        resolution = "ARTICLE_QUEUE_ITEM_ONLY" if queue else "UNRESOLVED_NO_QUEUE_ITEM"
    pointer = pointers.get(target, {})
    entry = entries.get(target, {})
    metadata = entry.get("article_metadata")
    require(not entry.get("citation_allowed") and not pointer.get("citation_allowed"),
            f"unexpected citation permission {target}")
    pointer_id = entry.get("subspan_pointer_id") or pointer.get("pointer_id")
    if entry.get("subspan_pointer_id"):
        require(pointer.get("pointer_id") == pointer_id, f"subspan provenance mismatch {target}")
    return {
        "target": target,
        "instrument": INSTRUMENTS.get(code, code),
        "origins": sorted(origins),
        "resolution": resolution,
        "status": "PENDING_HUMAN_REVIEW",
        "citation_allowed": False,
        "queue": queue,
        "review_pointer_id": pointer_id,
        "review_pointer_comparisons": pointer.get("comparisons", {}),
        "review_article_metadata": metadata,
        "risk_groups": risk_ids.get(target, []),
        "review_task_vi": task,
        "next_action_vi": RESOLUTION_ACTIONS[resolution],
    }


def route_note(proposal, original, review_row, pointers, queue_index, risk_ids):
    note_id = proposal["id"]
    refs = review_row["source_references"]
    draft = refs["draft"]
    require(draft == {"path": ORIGINAL, "note_id": note_id, "origin": original["origin"]},
            f"draft provenance mismatch {note_id}")
    require(original["metadata_refs"] == refs["academic_index"], f"academic index mismatch {note_id}")
    require(original["legal_refs"] == [entry["target"] for entry in refs["registered_legal_refs"]],
            f"original references mismatch {note_id}")
    require(proposal["status"] == "PENDING_HUMAN_REVIEW"
            and proposal["training_permission"] == original["training_permission"] == "UNKNOWN",
            f"unexpected note gate {note_id}")

    guidance = {target: task for targets, task in GUIDANCE[note_id] for target in targets.split()}
    origins = defaultdict(set)
    entries = {}
    for origin, field in (("ORIGINAL_REGISTERED", "registered_legal_refs"),
                          ("REVIEW_PROPOSED", "proposed_legal_checks")):
        for entry in refs[field]:
            target = entry["target"]
            require(target not in entries, f"duplicate K07 review reference {note_id} {target}")
            entries[target] = entry
            origins[target].add(origin)
    for target in REVISED_REFS[note_id]:
        origins[target].add("REVISED_NOTE")
    for target in guidance.keys() - origins.keys():
        origins[target].add("SUPPLEMENT_PROPOSED")
    require(origins.keys() == guidance.keys(), f"missing review task {note_id}")
    return {
        "id": note_id,
        "proposal_id": proposal["proposal_id"],
        "parent_sha256": proposal["parent_sha256"],
        "title": proposal["title"],
        "academic_index": refs["academic_index"],
        "academic_index_use": "TOPIC_INDEX_ONLY",
        "status": "PENDING_HUMAN_REVIEW",
        "training_permission": "UNKNOWN",
        "review_action_vi": NOTE_ACTIONS[note_id],
        "candidates": [
            make_candidate(target, tags, entries, pointers, queue_index, risk_ids, guidance[target])
            for target, tags in sorted(origins.items())
        ],
    }


def reverse_routes(notes):
    batches = defaultdict(dict)
    for note in notes:
        for route in note["candidates"]:
            queue = route["queue"]
            if queue is None:
                continue
            item = batches[queue["batch_id"]].setdefault(queue["target"], {
                "queue": queue, "references": [],
            })
            item["references"].append({
                "note_id": note["id"],
                "target": route["target"],
                "origins": route["origins"],
                "resolution": route["resolution"],
            })
    return {batch_id: list(dict(sorted(items.items())).values())
            for batch_id, items in sorted(batches.items())}


def build_routes(owner_root):
    revised, review, original, manifest = (read_pinned(owner_root, path, expected)
                                            for path, expected in PINS.items())
    require((revised["owner"], revised["scope"], review["series"], review["scope"])
            == ("03", "AI_ANALYSIS_OPEN", "K07-B005", "AI_ANALYSIS_OPEN"), "unexpected K07 identity")
    require(revised["input_pins"]["k07-b005"] == PINS[REVIEW]
            and review["input_sha256"][ORIGINAL] == PINS[ORIGINAL], "K07 input chain differs")
    require(not (revised["human_verified"] or review["human_verified"]
                 or revised["release_eligible"] or review["release_eligible"])
            and revised["human_signatures"] == 0, "unexpected K07 gate")
    for rows in (revised["academic"], original["notes"], review["rows"]):
        require(tuple(row["id"] for row in rows) == NOTE_IDS, "unexpected note inventory or order")

    queue_index, checked_count = index_batches(owner_root, manifest)
    summary = review["pointer_summary"]
    pointers = {pointer["target"]: pointer for pointer in summary["pointers"]}
    require(len(pointers) == len(summary["pointers"]) == summary["counts"]["pointers"],
            "invalid pointer inventory")
    risk_register = {}
    risk_ids = defaultdict(list)
    for number, risk in enumerate(summary["risk_groups"], 1):
        risk_id = f"K07-B005-RISK-{number}"
        risk_register[risk_id] = risk
        for target in risk["targets"]:
            risk_ids[target].append(risk_id)
    notes = [route_note(proposal, draft, row, pointers, queue_index, risk_ids)
             for proposal, draft, row in zip(revised["academic"], original["notes"], review["rows"],
                                             strict=True)]
    reverse = reverse_routes(notes)
    all_routes = [candidate for note in notes for candidate in note["candidates"]]
    by_resolution = Counter(candidate["resolution"] for candidate in all_routes)
    return {
        "owner": "03",
        "scope": "AI_ANALYSIS_OPEN",
        "status": "PENDING_HUMAN_REVIEW",
        "human_verified": False,
        "release_eligible": False,
        "citation_allowed": False,
        "training_allowed": False,
        "source_pins": dict(PINS),
        "verified_k06_batch_files": checked_count,
        "counts": {
            "notes": len(notes),
            "candidate_checks": len(all_routes),
            "unique_candidate_targets": len({candidate["target"] for candidate in all_routes}),
            "routed": sum(candidate["queue"] is not None for candidate in all_routes),
            "unresolved": by_resolution["UNRESOLVED_NO_QUEUE_ITEM"],
            "review_batches": len(reverse),
            "by_resolution": dict(sorted(by_resolution.items())),
        },
        "academic_to_k06": notes,
        "k06_to_academic": reverse,
        "known_risks": risk_register,
        "unresolved_note_links_vi": review["unresolved_cross_links"],
        "gates_vi": [
            "Giữ trạng thái chờ duyệt cho mọi mục, kể cả khi băm so khớp.",
            "Yêu cầu người duyệt xác thực điều, khoản, ấn bản, ngày và chuyển tiếp trước khi duyệt căn cứ.",
            "Xác nhận phạm vi quyền đọc, lưu, huấn luyện và phân phối bằng bằng chứng có thẩm quyền.",
            "Dùng bản đồ để giao việc rà soát nguồn. Chỉ mục học thuật dùng để tra chủ đề.",
        ],
    }


def main():
    base = Path.home() / ".codex/vietlaw-v3"
    owner_root = base / "03-knowledge"
    verify(Path.cwd(), base)
    result = build_routes(owner_root)
    publish(owner_root / "evidence/routes-006/routes.json", result)
    print(json.dumps(result["counts"], ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
