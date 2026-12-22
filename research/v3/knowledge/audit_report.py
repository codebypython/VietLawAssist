"""Offline Vietnamese briefing for a pre-publication owner-03 checkpoint."""
from collections import Counter, defaultdict
from html import escape
from pathlib import Path

from .recovery import digest, load_json, require


def summary(rows):
    modes = defaultdict(Counter)
    difficulty = Counter()
    for row in rows:
        split = row["split"]
        require(split in {"train", "validation", "development", "test"}, "unexpected split")
        require(row["kind"] == ("reservation" if split == "test" else "design"),
                "no real test records in this report")
        modes[row["task"]][split] += 1
        if split != "test":
            difficulty[row["difficulty"]] += 1
    return dict(designs=sum(difficulty.values()), reserved=len(rows)-sum(difficulty.values()),
                modes=modes, difficulties=difficulty)


def table(headers, rows):
    head = "".join(f"<th scope='col'>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row)
                   + "</tr>" for row in rows)
    return ('<div class="scroll" tabindex="0"><table><thead><tr>' + head +
            "</tr></thead><tbody>" + body + "</tbody></table></div>")



def progress_002(root):
    if not (root / "evidence/scope-002.json").exists():
        return ""
    settings = load_json(root / "evidence/scope-002.json")
    require(settings["backup_key_custodian"] == "RV01" and not settings["release_exception"]
            and not settings["cloud_authorized"], "reconcile owner scope")
    counts = load_json(root / "evidence/crosswalk-002/audit.json")["counts"]
    stats = counts["by_gap"]
    box = """<h2>RV01 · Việc cần xác nhận</h2>
<p><a href="drafts/rv01-002/RV01.html">Mở phiếu ngoại tuyến</a> ·
<a href="drafts/rv01-002/README.md">Cách nộp riêng và xác nhận quyền</a></p>
<p>6 quyết định, 14 nhóm quyền và 16 mục thử nghiệm. Đã nhận 0/32 lượt rà độc lập.
Chưa có người duyệt chuyên môn thứ hai, biên bản quyền đầy đủ hay ngoại lệ phát hành.
Cần xuất JSON trước khi đóng phiếu. Tệp xuất chỉ chứa đề xuất.</p>"""
    qpath = root / "drafts/review-legal-002/queue.json"
    if qpath.exists():
        q = load_json(qpath)
        batches = load_json(qpath.with_name("BATCHES.json"))
        require(q["keys"] == 882 and q["publishable"] == 0 and batches["items"] == 967,
                "workload drift")
        box += f"""<h2>Đợt bổ sung 002</h2>
<p><a href="drafts/review-legal-002/REVIEW.html">Tra 882 khóa và kiểm mốc hiệu lực</a> ·
<a href="drafts/review-legal-002/BATCHES.json">Danh sách phiếu và SHA</a></p>
<p>Tìm thêm {q['new_locators']}/39 vị trí nguồn. {q['historical_locators']} điều BLHS có bằng chứng
riêng trong bản ban hành năm 2015, không dùng làm căn cứ hiện hành. Đã phân luồng {q['date_checks']}
khóa lệch ngày và {q['boundary_cases']} ca kiểm tra biên ngày. Còn {len(q['unresolved_keys'])} khóa trong
lô bổ sung chưa ghim được vị trí. Mỗi bên A và B có {batches['batches_per_slot']} phiếu chia nhỏ.
Chỉ rà trước các điều và liên kết cần cho lát pilot. Toàn bộ hàng vẫn chờ duyệt.</p>"""
        box += table(["Tín hiệu mới trong 39 khóa", "Số khóa"], sorted(q["additional_comparisons"].items()))
    box += f"""<p><a href="evidence/crosswalk-002/audit.json">Đối chiếu hai chiều</a> ·
{counts['matched_pointers']}/{counts['pointers']} con trỏ có vị trí ứng viên, {counts['reverse_edges']}
liên kết ngược trên {counts['reverse_article_versions']} bản điều.
{stats['AMBIGUOUS_SOURCE_VERSION']} con trỏ có nhiều bản ứng viên,
{stats['NEEDS_OFFICIAL_EXACT_SUBSPAN']} cần kiểm đoạn khoản hoặc điểm chính thức.
Chưa có liên kết được duyệt trích dẫn.</p>
<h2>Sao lưu cục bộ</h2><p>RV01 giữ khóa theo phân công. DPAPI gắn với tài khoản Windows hiện tại.
Chưa có thiết bị độc lập, chưa đạt 3-2-1. Không có ngoại lệ phát hành.</p>"""
    verification = root / "evidence/backup-002/readback.json"
    if verification.exists():
        record = load_json(verification)
        require(record["full_readback"] and record["acl_ok"] and not record["synthetic_only"]
                and not record["release_eligible"], "backup state")
        require(record["sha256"] == digest(root / "backups" / record["archive"] / "checkpoint.dpapi"),
                "backup integrity")
        box += f"""<p>Đã đọc lại {record['files']} tệp kỹ thuật từ bản mã hóa cùng máy.
Chỉ phục hồi thử bằng dữ liệu giả. Không chứa corpus, đề, phiếu, tài liệu cá nhân hay bộ cài.
<a href="evidence/backup-002/readback.json">Biên bản đọc lại</a> · SHA256 <code>{record['sha256']}</code></p>"""
    return box



def progress_003(root):
    folder = root / "drafts/review-003"
    if not (folder / "worklist.json").exists():
        return ""
    book = load_json(folder / "worklist.json")
    require(book["counts"] == dict(units=70, links=85, evidence_rows=8, family=3)
            and book["citations_allowed"] == 0, "003 inventory")
    body = """<h2>Đợt 003 · Vị trí từng khoản và điểm</h2>
<p><a href="drafts/review-003/REVIEW.html">Tra ngoại lệ và mã phiếu</a> ·
<a href="drafts/review-003/README.md">Hướng dẫn kiểm chéo</a></p>
<p>So 2.280 đơn vị thuộc 714 điều P18 với bản công khai. Có 2.210 khớp sau chuẩn hóa,
53 khác vị trí dấu, 15 khác nội dung và 2 không khớp vị trí trong bản so đầu.
Rà trước nhãn d và đ Điều 174 BLHS và bản sửa đổi Điều 54 theo Luật 87/2025.
Đã định vị 27 khoản trong 85 liên kết, 23 khớp tất cả ứng viên. Chưa duyệt trích dẫn.</p>
<p>5 bài K02 có 82 lượt dẫn đến 27 điều. Đã ghim thêm vị trí 3 điều ngoài sổ 882 khóa,
mỗi bên nhận thêm một phiếu. Hai tình huống cần xác minh dữ kiện.
Lô thử 16 mục vẫn riêng. Chưa có chữ ký xác thực.</p>"""
    file = root / "evidence/backup-003/readback.json"
    if file.exists():
        record = load_json(file)
        require(record["archive"] == "local-003" and record["acl_ok"] and record["full_readback"]
                and not record["release_eligible"] and digest(root/"backups/local-003/checkpoint.dpapi")
                == record["sha256"], "archive 003")
        body += f"""<p><a href="evidence/backup-003/readback.json">Sao lưu kỹ thuật 003</a> ·
Đã đọc lại {record['files']} tệp, cùng tài khoản và máy. Chưa đạt 3-2-1.
Bản 002 dưới đây là mốc trước.</p>"""
    return body


def progress_004(root):
    directory = root / "drafts/leakage-004"
    if not (directory/"BATCHES.json").exists():
        return ""
    from .semantic_queue import assemble, verify_bundle
    book = assemble(root)
    verify_bundle(directory,book)
    from .exercise_review import report as exercises, render as exercise_note
    facts = exercises()
    require(load_json(root/"evidence/exercise-004/audit.json") == facts and
            (root/"drafts/review-004/README.md").read_bytes() == exercise_note(facts).encode(),
            "K02 correction drift")
    body = """<h2>Đợt 004 · Lô thử dành cho RV01</h2>
<p><a href="drafts/rv01-002/RV01.html">Mở biểu mẫu gốc</a> ·
<a href="drafts/rv01-002/README.md">Sáu việc cần xác nhận</a> ·
<a href="drafts/review-004/README.md">Đính chính kèm phiếu thừa kế</a></p>
<p><strong>Ca 004 thiếu ngày sinh chính xác.</strong> Đề đã cho khả năng lao động khi thành niên.
Ca 005 thiếu tỷ lệ quyền sở hữu. Đính chính này thay ghi chú dữ kiện thiếu trong mốc 003.
Đã kiểm cấu trúc 5 ca và kiểm số học khi có đủ dữ kiện. Tư cách người hưởng và căn cứ vẫn chờ
hai người thật giải độc lập. Giữ các phiếu gốc riêng.</p>
<p><a href="evidence/branch-004/run.json">Thử nhánh trực tiếp và thế vị</a> ·
<a href="evidence/lookup-004/run.json">Thử bằng chứng trích dẫn</a> ·
<a href="evidence/calibration-004/run.json">Thử tính đồng thuận</a></p>
<p>Hai bộ kiểm chứng cứ và hiệu chuẩn mới chạy trên dữ liệu giả. Chưa xác thực chữ ký,
chưa hiệu chuẩn giám khảo thật. K14 vẫn chờ DEV và bộ kín.</p>
<h2>Rà ngữ nghĩa giữa các tập</h2>
<p><a href="drafts/leakage-004/REVIEW.html">Tra 218 cặp thiết kế mở</a> ·
<a href="drafts/leakage-004/README.md">Hướng dẫn</a> ·
<a href="drafts/leakage-004/BATCHES.json">Mã băm phiếu A và B</a></p>
<p>272 họ mở. Mỗi lượt so 36.856 cặp, trong đó 20.480 cặp khác tập. Ba lượt dùng vấn đề,
mô tả quan hệ và hai trường ghép. Không có cặp chạm ngưỡng Jaccard 0,70 trên cụm 5 từ.
TF-IDF chọn láng giềng để đọc, có 0/436 lượt rà được nhận. Còn chờ câu hỏi và đáp án thật,
đồ thị đã gán nhãn, kiểm chéo dữ liệu cũ và đối chiếu kín. Chưa có kết luận về rò rỉ.</p>
<p><a href="evidence/leakage-004/open.json">Kết quả mở</a> ·
<a href="evidence/graph-004/run.json">Kiểm đồ thị giả</a> ·
<a href="evidence/rare-004/run.json">Kiểm cụm từ giả</a></p>"""
    body += table(["Hai tập", "Cặp chờ rà"], sorted(book["counts"].items()))
    file = root/"evidence/backup-004/readback.json"
    if file.exists():
        record = load_json(file)
        require(record["archive"] == "local-004" and record["acl_ok"] and record["full_readback"]
                and not record["release_eligible"] and not record["independent_media"]
                and digest(root/"backups/local-004/checkpoint.dpapi")==record["sha256"], "archive 004")
        body += f"""<p><a href="evidence/backup-004/readback.json">Bản kỹ thuật 004</a> ·
Đã kiểm đọc lại {record['files']} tệp mã hóa. Cùng máy và tài khoản Windows. RV01 phụ trách giữ khóa.
Mất máy, ổ đĩa hoặc hồ sơ DPAPI có thể gây mất cả hai bản. Chưa đạt 3-2-1.</p>"""
    return body


def progress_005(root):
    if not (root/"drafts/coordination-005/index.json").exists():
        return ""
    from .technical_review import verify_record
    results=verify_record(root)
    q=results["open_designs"]
    require(not results["human_verified"] and not results["release_eligible"],"machine scope")
    body=f"""<h2>Đợt 005 · Điều phối nội bộ</h2>
<p><strong>Chỉ mở sau khi đã lưu lượt giải độc lập.</strong>
<a href="drafts/coordination-005/REVIEW.html">Đối chiếu kết quả AI và bản biên tập</a> ·
<a href="drafts/exercises-005/proposal.json">Năm đề sửa dự kiến, tách khỏi lời giải</a></p>
<p>Hai lượt giải tách biệt cho 5 ca, hai góc rà pháp luật, hai lượt nhận xét 8 mục học liệu
và một lượt kiểm quyền. Đã sử dụng kết quả trên tài liệu mở theo ủy quyền RV01.
Chưa có hai chữ ký thật hoặc giấy phép bổ sung.</p>
<p>Rà kỹ thuật 218 cặp. Tạm giữ {q["signals"]["HOLD"]} cặp thuộc {len(q["hold_components"])} cụm
gồm {q["hold_designs"]} thiết kế để phân xử. Không chuyển họ. Chưa xác nhận cặp nào an toàn.</p>"""
    file=root/"evidence/backup-005/readback.json"
    if file.exists():
        info=load_json(file)
        require(info["head"]=="4e1a449fa5fc87716324d63701e4f732f111ab54" and info["archive"]=="local-005"
                and info["full_readback"] and info["acl_ok"] and not info["release_eligible"]
                and digest(root/"backups/local-005/checkpoint.dpapi")==info["sha256"], "archive 005")
        body+=f"""<p><a href="evidence/backup-005/readback.json">Sao lưu kỹ thuật 005</a> ·
Đã đọc lại {info['files']} tệp cùng máy và tài khoản Windows. Chưa có bản độc lập.</p>"""
    return body


def progress_030(root):
    folder = root/"evidence/scope-030"
    if not (folder/"live.json").exists():
        return ""
    run = load_json(folder/"live.json")
    rows = run["prior"] + run["checks"]
    require(len(rows) == 495 and all(r["status"] == 200 and not r["llm"] for r in rows)
            and not run["official_metric"] and not run["release_eligible"], "030 scope")
    held = sum(r["outcome"] == "abstain" for r in rows)
    partial = sum(r["outcome"] != "abstain" and "CHƯA ĐỦ CĂN CỨ." in r["labels"] for r in rows)
    return f"""<h2>Đợt 030 · Kiểm tra đúng sai và căn cứ theo từng ý</h2>
<p><a href="evidence/scope-030/NOTES.md">Cách chạy thử</a> ·
<a href="evidence/scope-030/live.json">API và Edge</a> ·
<a href="evidence/scope-030/article-653.json">Đối chiếu Điều 653</a> ·
<a href="evidence/scope-030/registry-final.json">Danh sách loại trừ</a> ·
<a href="drafts/scope-030/queue.json">57 ca kiểm tra mở</a></p>
<p>Trong {len(rows)} lượt mở, {len(rows)-held-partial} lượt trả lời đủ các ý nhận diện được,
{partial} lượt trả lời một phần, {held} lượt chưa đủ căn cứ. Đã thay đổi ba câu cũ liên quan đến
con nuôi, ngày nghỉ bù và lương làm thêm. Lý luận về Nhà nước dùng riêng Chương 1.
Ứng dụng cục bộ tắt mô hình sinh. Chưa đo độ chính xác pháp lý hay mô hình. Chưa có phê duyệt.</p>"""


def progress_029(root):
    path=root/"evidence/labor-history-029"
    if not (path/"live.json").is_file():
        return ""
    data=load_json(path/"live.json")
    original=load_json(path/"original.json")
    current=data["checks"]
    previous=data["prior"]
    require(len(current)==79 and len(previous)==359 and len(original["units"])==142
            and not data["llm"] and all(r["status"]==200 for r in previous+current),"029 scope")
    full=sum(x["outcome"]=="answer" and "CHƯA ĐỦ CĂN CỨ." not in x["labels"] for x in previous+current)
    gap=sum(x["outcome"]=="abstain" for x in previous+current)
    part=438-full-gap
    extra=""
    if (root/"evidence/backup-029/readback.json").is_file():
        rec=load_json(root/"evidence/backup-029/readback.json")
        require(rec["archive"]=="local-029" and rec["full_readback"] and rec["acl_ok"]
                and digest(root/"backups/local-029/checkpoint.dpapi")==rec["sha256"],"029 local backup")
        extra=f'<a href="evidence/backup-029/readback.json">Bản sao cùng máy · {rec["files"]} tệp</a>'
    return f"""<h2>Đợt 029 · Lương làm thêm, làm đêm và nghỉ hằng tuần</h2>
<p>Mở ứng dụng trên máy ở cổng 18083. Tất cả 438 lượt thử qua API nhận phản hồi.
Có {full} lượt đủ các ý đã nhận diện, {part} lượt một phần, {gap} lượt chưa đủ căn cứ.
Có 20 lỗi HTTP 503 trên 79 ca bổ sung trước khi thay đổi. Kiểm lại đủ 359 lượt cũ.
Đây là kiểm tra luồng ứng dụng, chưa đo độ chính xác pháp lý hoặc năng lực mô hình.</p>
<p>Đã định vị 142 đoạn thuộc 19 điều trong kho và hai điều bổ trợ.
Khoản 2, 3, 4 Điều 98 còn thiếu trong bản lưu. So khớp các Điều 98, 111, 112 và 220
với bản hợp nhất 18/VBHN-VPQH. Đã tách mốc 01/03/2027 của Luật 52/2026/QH16 và đánh dấu
dẫn chiếu cần rà ở quy định về Điều 139. Thời điểm áp dụng và quyền vẫn cần người có thẩm quyền xác nhận.</p>
<p><a href="drafts/labor-history-029/REVIEW.html">142 đoạn và hai phiếu độc lập</a> ·
<a href="evidence/labor-history-029/NOTES.md">Hướng dẫn kiểm lại</a> ·
<a href="evidence/labor-history-029/live.json">API và Edge</a> ·
<a href="evidence/labor-history-029/changes.json">Văn bản sửa đổi</a> ·
<a href="evidence/labor-history-029/registry.json">Kiểm tra loại trừ</a> · {extra}</p>"""


def progress_028(root):
    scope=root/"evidence/holidays-028"
    if not (scope/"live.json").is_file():
        return ""
    run=load_json(scope/"live.json")
    before=load_json(scope/"before.json")["checks"]
    queue=load_json(root/"drafts/holidays-028/queue.json")
    reg=load_json(scope/"registry-web.json")
    rows=run["prior"]+run["checks"]
    require(len(rows)==reg["copies_caught"]==359 and len(queue["items"])==24
            and len(before)==len(run["checks"])==37 and not run["llm"]
            and all(r["status"]==200 for r in rows),"028 open checks")
    full=sum(r["outcome"]=="answer" and "CHƯA ĐỦ CĂN CỨ." not in r["labels"] for r in rows)
    held=sum(r["outcome"]=="abstain" for r in rows)
    body=f"""<h2>Đợt 028 · Đúng hay sai về nghỉ lễ</h2>
<p>Đã kiểm 359 lượt phát triển trên ứng dụng cục bộ. Có {full} lượt trả lời đủ các ý đã nhận diện,
{len(rows)-full-held} lượt trả lời một phần và {held} lượt chưa đủ căn cứ.
Trong 322 lượt cũ, 5 câu liên quan đến nghỉ lễ thay đổi khi có thêm nguồn.
Trong 37 lượt mới, bản trước có {sum(r['status']==503 for r in before)} lỗi HTTP 503.
Bản này không còn lỗi HTTP trong các lượt trên. Chưa đo độ chính xác pháp lý hoặc chất lượng mô hình.</p>
<p>Quy tắc học tập dùng cấu trúc bản gốc số 45/2019/QH14 đã đối chiếu hai lần.
Điểm d là Quốc tế lao động, điểm đ là Quốc khánh. Khoản 3 Điều 111 chỉ dẫn tới khoản 1 Điều 112.
Bản lưu thiếu hai khoản và lặp điểm e vẫn bị cách ly. Cần xác minh riêng từng thay đổi, ngày áp dụng và lịch năm.</p>
<p><a href="evidence/holidays-028/NOTES.md">Cách kiểm tra ứng dụng</a> ·
<a href="evidence/holidays-028/live.json">Kết quả API và trình duyệt</a> ·
<a href="evidence/holidays-028/source/original.json">Vị trí và mã băm</a> ·
<a href="evidence/holidays-028/registry-web.json">Loại trừ dữ liệu phát triển</a></p>
<p><a href="drafts/holidays-028/REVIEW.html">24 tình huống kiểm duyệt</a> ·
<a href="drafts/holidays-028/A.json">Phiếu A</a> · <a href="drafts/holidays-028/B.json">Phiếu B</a>.
Chưa có chữ ký, xác nhận quyền hoặc phê duyệt phát hành.</p>"""
    backup=root/"evidence/backup-028/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-028" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"]
                and digest(root/"backups/local-028/checkpoint.dpapi")==meta["sha256"],"backup 028")
        body+=f'<p><a href="evidence/backup-028/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_027(root):
    record=root/"evidence/log-027/replay.json"
    if not record.is_file():
        return ""
    evidence=load_json(record)
    require(evidence["first"]["source_sha256"]==evidence["second"]["source_sha256"]
            and not evidence["release_eligible"],"027 fetch comparison")
    body="""<h2>Đợt 027 · Phục hồi nhật ký kiểm tra nguồn</h2>
<p>Giữ nguyên hai nhật ký trên Windows và lỗi ban đầu ở mốc 026. Đã đối chiếu mã băm
trước khi đọc một dòng kết quả lệnh. Quy tắc LF đối với tệp JSON vẫn giữ nguyên.</p>
<p><a href="evidence/log-027/NOTES.md">Đọc cách kiểm</a> ·
<a href="evidence/log-027/replay.json">Đối chiếu hai lần tải</a> ·
<a href="evidence/recovery/final-026.log">Nhật ký lỗi ban đầu</a></p>"""
    backup=root/"evidence/backup-027/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-027" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"] and not meta["release_eligible"]
                and digest(root/"backups/local-027/checkpoint.dpapi")==meta["sha256"],"backup 027")
        body+=f'<p><a href="evidence/backup-027/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_026(root):
    folder=root/"drafts/transition-026"
    scope=root/"evidence/transition-026"
    if not (folder/"queue.json").is_file():
        return ""
    from . import civil_transition as ct
    packet=load_json(folder/"queue.json")
    rows=load_json(scope/"technical.json")
    ct.verify_output(root,packet,rows,load_json(folder/"A.json"),load_json(folder/"B.json"))
    require((folder/"REVIEW.html").read_bytes()==ct.review_page(packet).encode(),"026 reviewer page")
    missing=sum(row["code"]=="MISSING" for row in rows)
    mixed=sum(row["code"]=="MIXED_REVIEW" for row in rows)
    body=f"""<h2>Đợt 026 · Điều khoản chuyển tiếp của Bộ luật Dân sự</h2>
<p>Đối chiếu Điều 688 và 689, tách hai đoạn trong cùng điểm a khoản 1.
Trên {len(rows)} tình huống kỹ thuật có {missing} trường hợp cần thêm dữ kiện và {mixed} trường hợp
cần rà riêng khi nội dung và hình thức không cùng mức phù hợp. Hai phiếu độc lập đang trống.</p>
<p>Đã so 16 vị trí từ hai bản dữ liệu với nội dung chuẩn hóa và định vị 9 phần để kiểm tra.
Chưa xác nhận hiệu lực cho từng vụ việc, quyền sử dụng hoặc nhãn huấn luyện.
Không thay đổi bản chat 025.</p>
<p><a href="drafts/transition-026/REVIEW.html">Mở phiếu và dữ kiện</a> ·
<a href="evidence/transition-026/NOTES.md">Giới hạn và cách chạy lại</a> ·
<a href="evidence/transition-026/online.log">Đối chiếu nguồn</a></p>"""
    backup=root/"evidence/backup-026/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-026" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"] and not meta["release_eligible"]
                and digest(root/"backups/local-026/checkpoint.dpapi")==meta["sha256"],"backup 026")
        body+=f'<p><a href="evidence/backup-026/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_025(root):
    scope=root/"evidence/theory-025"
    if not (scope/"live.json").is_file():
        return ""
    live=load_json(scope/"live.json")
    reg=load_json(scope/"registry.json")
    rows=live["prior"]+live["checks"]
    samples=load_json(scope/"ly-luan.json")["edge"]
    require(len(rows)==322 and all(r["status"]==200 and not r["llm"] for r in rows)
            and reg["copies_caught"]==322 and len(live["edge"])==6 and len(samples)==2
            and not live["changed"],"025 open checks")
    full=sum(r["outcome"]=="answer" and "CHƯA ĐỦ CĂN CỨ." not in r["labels"] for r in rows)
    held=sum(r["outcome"]=="abstain" for r in rows)
    body=f"""<h2>Đợt 025 · Nhận định lý luận và phạm vi phủ định</h2>
<p>Câu của Kiên được trả lời ĐÚNG với học liệu Chương 1. Không có trích dẫn dân sự.
<a href="evidence/theory-025/ly-luan-1350.png">Xem giao diện Đúng/Sai</a> ·
<a href="evidence/theory-025/ly-luan-390.png">Xem giao diện hẹp ở chế độ tự động</a>.</p>
<p>322 lượt qua API cục bộ có {full} lượt trả lời đủ các ý nhận diện được,
{len(rows)-full-held} lượt trả lời một phần và {held} lượt chưa đủ căn cứ.
285 lượt cũ giữ nguyên. Đã chạy 6 trường hợp mới và 2 lượt câu ban đầu qua Edge, kiểm lại sau tải trang.
Ứng dụng dùng quy tắc trên CPU. Đây là phép kiểm phát triển, chưa đo độ chính xác trên bộ mù.</p>
<p><a href="evidence/theory-025/NOTES.md">Cách thử và giới hạn</a> ·
<a href="evidence/theory-025/live.json">Kiểm API và giao diện</a> ·
<a href="evidence/theory-025/registry.json">Loại trừ câu thử</a></p>"""
    backup=root/"evidence/backup-025/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-025" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"]
                and digest(root/"backups/local-025/checkpoint.dpapi")==meta["sha256"],"backup 025")
        body+=f'<p><a href="evidence/backup-025/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_024(root):
    scope=root/"evidence/inheritance-024"
    if not (scope/"live.json").is_file():
        return ""
    live=load_json(scope/"live.json")
    reg=load_json(scope/"registry-final.json")
    rows=live["prior"]+live["checks"]
    require(len(rows)==285 and all(r["status"]==200 and not r["llm"] for r in rows)
            and reg["copies_caught"]==285 and len(live["edge"])==10
            and not live["changed"],"024 open checks")
    full=sum(r["outcome"]=="answer" and "CHƯA ĐỦ CĂN CỨ." not in r["labels"] for r in rows)
    held=sum(r["outcome"]=="abstain" for r in rows)
    body=f"""<h2>Đợt 024 · Đối chiếu nhận định thừa kế</h2>
<p>Đã thử 285 lượt trên dịch vụ tại máy. Có {full} lượt đủ các ý đã nhận diện,
{len(rows)-full-held} lượt trả lời một phần và {held} lượt chưa đủ căn cứ.
Đây là các câu thử công khai trong quá trình phát triển. Không tính điểm mô hình.</p>
<p>50 câu đơn mới được trả lời với căn cứ. 24 câu cần thêm dữ kiện hoặc kiểm lại điều khoản.
Một đề ghép có bốn trong năm ý được trả lời. 210 lượt cũ giữ nguyên kết luận, nguồn và nội dung.
Đã kiểm 10 lượt trên Edge và đối chiếu lại sau khi tải trang.</p>
<p><a href="evidence/inheritance-024/NOTES.md">Phạm vi và ví dụ</a> ·
<a href="evidence/inheritance-024/live.json">Kiểm giao diện và API</a> ·
<a href="evidence/inheritance-024/registry-final.json">Chống lặp 285 lượt thử</a></p>"""
    backup=root/"evidence/backup-024/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-024" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"]
                and digest(root/"backups/local-024/checkpoint.dpapi")==meta["sha256"],"backup 024")
        body+=f'<p><a href="evidence/backup-024/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_023(root):
    scope=root/"evidence/statutes-023"
    if not (scope/"review.json").is_file():
        return ""
    from .civil_scan import verify_local
    counts=verify_local(root,load_json(scope/"scan.json"))
    require(counts["located"]==678 and counts["gaps"]==11 and counts["priority_located"]==24
            and load_json(scope/"review.json")["items"]==35,"023 review")
    body="""<h2>Đợt 023 · Hai tệp Bộ luật Dân sự 2015</h2>
<p>172 trang. Có 678 vị trí tiêu đề đọc được theo thứ tự và 11 vị trí do AI xem trên ảnh.
OCR từng nhầm Điều 102 thành Điều 192. Mọi vị trí đều cần người đối chiếu trước khi trích.
Phần thừa kế nằm ở tệp thứ hai, ngoài phạm vi chữ ký số đã kiểm trên tệp đầu.</p>
<p><a href="drafts/statutes-023/REVIEW.html">Kiểm 35 mục và tải phiếu A/B</a> ·
<a href="drafts/statutes-023/index.json">Tra vị trí 689 điều</a> ·
<a href="evidence/statutes-023/NOTES.md">Phạm vi kiểm chữ ký và OCR</a></p>"""
    backup=root/"evidence/backup-023/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-023" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"]
                and digest(root/"backups/local-023/checkpoint.dpapi")==meta["sha256"],"backup 023")
        body+=f'<p><a href="evidence/backup-023/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_022(root):
    scope=root/"evidence/meaning-022"
    if not (scope/"live.json").is_file():
        return ""
    live=load_json(scope/"live.json")
    reg=load_json(scope/"registry.json")
    rows=live["prior"]+live["checks"]
    require(len(rows)==210 and all(r["status"]==200 and not r["llm"] for r in rows)
            and reg["copies_caught"]==210 and len(live["edge"])==8, "022 open checks")
    full=sum(r["outcome"]=="answer" and "CHƯA ĐỦ CĂN CỨ." not in r["labels"] for r in rows)
    held=sum(r["outcome"]=="abstain" for r in rows)
    body=f"""<h2>Đợt 022 · Chấm nhận định và kiểm căn cứ</h2>
<p>Ứng dụng cục bộ phản hồi 210 lượt. Có {full} lượt trả lời đủ các ý đã nhận diện,
{len(rows)-full-held} lượt trả lời một phần và {held} lượt chưa đủ căn cứ.
Đây là kiểm thử phát triển trên CPU, không đo độ chính xác của mô hình hoặc chấm pháp lý độc lập.</p>
<p>33 câu đơn có đáp án dự kiến trong nhóm mới được trả lời theo Chương 1. 13 câu được giữ lại.
Một đề ghép tách riêng căn cứ từng ý. Đã kiểm giao diện và tải lại 8 lượt.
Đã chặn 210 bản sao đầu vào trong bộ kiểm rò rỉ.</p>
<p><a href="evidence/meaning-022/NOTES.md">Câu thử và giới hạn</a> ·
<a href="evidence/meaning-022/live.json">Kết quả ứng dụng</a> ·
<a href="evidence/meaning-022/registry.json">Đối chiếu câu đã dùng</a></p>"""
    backup=root/"evidence/backup-022/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-022" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"]
                and digest(root/"backups/local-022/checkpoint.dpapi")==meta["sha256"],"backup 022")
        body+=f'<p><a href="evidence/backup-022/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_021(root):
    scope=root/"evidence/originals-021"
    if not (scope/"review.json").is_file():
        return ""
    counts=load_json(scope/"locations.json")["counts"]
    require(counts["distinct_articles"]==66 and counts["missing_in_snapshot"]==35
            and counts["approved"]==0 and load_json(scope/"refetch.json")["exit"]==0,"021 source")
    body="""<h2>Đợt 021 · Vị trí bản ban hành trên cơ sở dữ liệu quốc gia</h2>
<p>Đã tìm được 35 điều còn thiếu trong danh mục đợt 020. Tổng cộng 66 điều có định vị,
gồm 31 điều lao động và 35 điều hôn nhân và gia đình. Đã kiểm lại 346 đoạn từ nguồn công khai.
Chưa cập nhật kho trả lời hay xác nhận hiệu lực. Điều 112 BLLĐ tiếp tục cách ly.</p>
<p><a href="drafts/originals-021/REVIEW.html">Đối chiếu 66 điều</a> ·
<a href="evidence/originals-021/NOTES.md">Phạm vi và cách kiểm</a> ·
<a href="evidence/originals-021/locations.json">Vị trí từng đoạn</a></p>"""
    backup=root/"evidence/backup-021/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-021" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"]
                and digest(root/"backups/local-021/checkpoint.dpapi")==meta["sha256"],"backup 021")
        body+=f'<p><a href="evidence/backup-021/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_020(root):
    scope=root/"evidence/readiness-020"
    if not (scope/"review.json").is_file():
        return ""
    review=load_json(scope/"review.json")
    probes=load_json(scope/"exposure.json")
    counts=load_json(scope/"sections.json")["counts"]
    require(review["items"]==74 and not review["release_eligible"]
            and probes["copies_caught"]==163,"020 registry")
    body=f"""<h2>Đợt 020 · Kiểm nguồn và tách câu đã dùng khi phát triển</h2>
<p>Đã thử lại 163 câu từng dùng để sửa ứng dụng. Bộ kiểm phát hiện đủ 163 bản sao.
272 thiết kế ban đầu vẫn chờ dữ liệu thật và đối soát kín. Bản chạy ứng dụng giữ mốc 019.</p>
<p>Trong 55 mục về lao động và gia đình, {counts["with_candidates"]} mục có ít nhất một điều luật
đề xuất để rà. {counts["explicit_gaps"]} mục còn lại cần bổ sung nguồn hoặc kiểm lý luận.
Đã định vị 8 dẫn chiếu dân sự. Chưa xác nhận hiệu lực, quyền hay phê duyệt chuyên môn.</p>
<p><a href="drafts/readiness-020/REVIEW.html">74 mục rà soát</a> ·
<a href="evidence/readiness-020/NOTES.md">Bằng chứng và giới hạn</a> ·
<a href="evidence/readiness-020/exposure.json">Bộ kiểm trùng</a></p>"""
    backup=root/"evidence/backup-020/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-020" and meta["acl_ok"] and meta["full_readback"]
                and not meta["independent_media"]
                and digest(root/"backups/local-020/checkpoint.dpapi")==meta["sha256"],"backup 020")
        body+=f'<p><a href="evidence/backup-020/readback.json">Sao lưu cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_019(root):
    scope=root/"evidence/questions-019"
    if not (scope/"live.json").is_file():
        return ""
    run=load_json(scope/"live.json")
    rows=run["prior"]+run["checks"]
    require(len(rows)==163 and all(r["status"]==200 and not r["llm"] for r in rows)
            and not run["release_eligible"],"019 application")
    partial=sum("CHƯA ĐỦ CĂN CỨ." in r["labels"] and r["outcome"]=="answer" for r in rows)
    unresolved=sum(r["outcome"]=="abstain" for r in rows)
    body=f"""<h2>Đợt 019 · Câu đúng sai và căn cứ của từng ý</h2>
<p>163 lượt HTTP trên bộ câu hỏi mở. Có {len(rows)-partial-unresolved} lượt trả lời đủ các ý đã nhận diện,
{partial} lượt trả lời một phần và {unresolved} lượt chưa đủ căn cứ. Bốn lỗi HTTP 503 trong nhóm mới đã được xử lý.
Kiểm thêm {len(run["edge"])} lượt trên Edge. Bộ giải chạy theo quy tắc, mô hình tắt. Kết quả chưa qua kiểm duyệt pháp lý.</p>
<p><a href="evidence/questions-019/NOTES.md">Cách dùng và giới hạn</a> ·
<a href="evidence/questions-019/live.json">Kiểm thử ứng dụng</a> ·
<a href="drafts/evidence-018/REVIEW.html">Hàng đợi RV01</a></p>"""
    backup=root/"evidence/backup-019/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-019" and meta["head"]==run["head"] and meta["acl_ok"]
                and meta["full_readback"] and not meta["independent_media"]
                and digest(root/"backups/local-019/checkpoint.dpapi")==meta["sha256"],"backup 019")
        body+=f'<p><a href="evidence/backup-019/readback.json">Sao lưu cục bộ · {meta["files"]} tệp</a></p>'
    return body


def progress_018(root):
    scope=root/"evidence/evidence-018"
    if not (scope/"live.json").is_file():
        return ""
    run=load_json(scope/"live.json")
    counts=load_json(scope/"academic/audit.json")["counts"]
    rows=run["prior"]+run["checks"]
    require(len(rows)==127 and all(r["status"]==200 and not r["llm"] for r in rows)
            and not run["release_eligible"] and counts["admitted"]==0,"018 status")
    body=f"""<h2>Đợt 018 · Nguồn ngay trong câu trả lời</h2>
<p>Giao diện tách lệnh công bố và mục lục Công báo khỏi căn cứ áp dụng luật.
Đã kiểm {len(run["edge"])} lượt qua Edge cả sau khi tải lại, cùng {len(rows)} yêu cầu HTTP.
Các ca mở dùng quy tắc trên CPU. Kết quả chưa đo năng lực mô hình.</p>
<p>Đã đối chiếu {counts["links"]} liên kết học liệu. Sáu liên kết cần kiểm nội dung trước.
Hai bài thừa kế thiếu dữ kiện vẫn cần làm rõ. Chưa nhận chữ ký, chưa cấp quyền hay phát hành.</p>
<p><a href="drafts/evidence-018/REVIEW.html">Mở hàng đợi và mẫu A/B</a> ·
<a href="evidence/evidence-018/NOTES.md">Phạm vi và cách chạy</a> ·
<a href="evidence/evidence-018/live.json">Kiểm thử ứng dụng</a></p>"""
    backup=root/"evidence/backup-018/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-018" and meta["head"]==run["head"] and meta["acl_ok"]
                and meta["full_readback"] and not meta["independent_media"]
                and digest(root/"backups/local-018/checkpoint.dpapi")==meta["sha256"],"backup 018")
        body+=f'<p><a href="evidence/backup-018/readback.json">Bản sao cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_017(root):
    path=root/"evidence/sources-017/live.json"
    if not path.is_file():
        return ""
    live=load_json(path)
    audit=load_json(path.with_name("audit.json"))
    require(not live["llm"] and all(not row["release_eligible"] for row in audit.values()),"scope")
    body=f"""<h2>Đợt 017 · Ngày công bố và giới hạn của bản lưu</h2>
<p>Luật 59/2024/QH15 được Quốc hội thông qua ngày 30/11/2024. Lệnh 30/2024/L-CTN ghi
ngày 02/12/2024. Số Công báo đăng lệnh và phần đầu của luật ghi ngày 30/12/2024.
Đã định vị bảy khoản và mười điểm của Điều 179, kiểm 66 trường hợp quanh các mốc ngày.</p>
<p>Điều 14 BLHS có đủ vị trí ba khoản. Khoản 1 khác bản F ở ngoại lệ. Điều 112 BLLĐ
thiếu khoản 2 và 3 trong bản F, một điểm sai nhãn. Tiếp tục cách ly các bản chưa duyệt.</p>
<p>Chạy lại 107 câu trước đó và 20 câu mới qua HTTP. Kiểm {len(live["edge"])} lượt
trình duyệt sau tải lại. Không dùng LLM. Các mốc tra cứu thuộc hồ sơ xuất bản.</p>
<p><a href="drafts/sources-017/REVIEW.html">Rà từng khoản và mốc ngày</a> ·
<a href="evidence/sources-017/audit.json">Vị trí văn bản</a> ·
<a href="evidence/sources-017/NOTES.md">Cách chạy và giới hạn</a> ·
<a href="evidence/sources-017/live.json">Kiểm tra ứng dụng</a></p>"""
    backup=root/"evidence/backup-017/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-017" and meta["head"]==live["head"]
                and meta["full_readback"] and not meta["release_eligible"] and not meta["independent_media"]
                and digest(root/"backups/local-017/checkpoint.dpapi")==meta["sha256"],"backup 017")
        body+=f'<p><a href="evidence/backup-017/readback.json">Sao lưu cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_016(root):
    path=root/"evidence/authority-016/live.json"
    if not path.is_file():
        return ""
    live=load_json(path)
    audit=load_json(path.with_name("audit.json"))
    require(not live["llm"] and not audit["release_eligible"],"unexpected app grant")
    cases=live["additional"]
    count=sum(item["outcome"]=="answer" for item in cases)
    body=f"""<h2>Đợt 016 · Đúng sai và đối chiếu căn cứ</h2>
<p>Trong {len(cases)} câu mở mới có {count} lượt được trả lời toàn bộ hoặc một phần và
{len(cases)-count} lượt chưa đủ căn cứ. Các lượt trả lời một phần ghi rõ từng ý chưa giải.
Kiểm thêm {len(live['checks'])} câu trước đây và {len(live['edge'])} lượt Edge có tải lại trang.
Ứng dụng cục bộ dùng quy tắc CPU, tắt mô hình. Đây là kiểm thử chức năng.</p>
<p>Rà 10 điều dân sự với VBPL, 13 đơn vị có khác biệt vị trí dấu thanh và 21 đơn vị đối chứng.
Còn ba khoản của Điều 14 BLHS thiếu vị trí chính thức. Điều 112 BLLĐ vẫn cách ly.</p>
<p><a href="drafts/authority-016/REVIEW.html">Phiếu kiểm duyệt</a> ·
<a href="evidence/authority-016/audit.json">Dấu vết nguồn</a> ·
<a href="evidence/authority-016/NOTES.md">Cách chạy và giới hạn</a> ·
<a href="evidence/authority-016/live.json">Kiểm thử ứng dụng</a></p>"""
    backup=root/"evidence/backup-016/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-016" and meta["head"]==live["head"] and meta["acl_ok"]
                and meta["full_readback"] and not meta["release_eligible"] and not meta["independent_media"]
                and digest(root/"backups/local-016/checkpoint.dpapi")==meta["sha256"],"backup 016")
        body+=f'<p><a href="evidence/backup-016/readback.json">Sao lưu cùng máy · {meta["files"]} tệp</a></p>'
    return body


def progress_015(root):
    path=root/"evidence/admission-015/audit.json"
    if not path.is_file():
        return ""
    row=load_json(path)
    counts=row["counts"]
    require(counts["admitted"]==0 and not row["release_eligible"],"unexpected grant")
    body=f"""<h2>Đợt 015 · Kiểm căn cứ và quyền sử dụng</h2>
<p>Kiểm {counts['legal_units']} vị trí trên {counts['legal_versions']} bản điều luật.
Đối chiếu {counts['academic_nodes']} mục học liệu và {len(row['links'])} liên kết tới
{counts['distinct_targets']} địa chỉ pháp lý. Chưa cho phép dùng vào pilot.</p>
<p><a href="drafts/admission-015/REVIEW.html">{len(row['review_order'])} vị trí ưu tiên</a> ·
<a href="evidence/admission-015/audit.json">Bảng liên kết hai chiều</a> ·
<a href="evidence/admission-015/NOTES.md">Cách kiểm và giới hạn</a> ·
<a href="evidence/admission-015/focused.log">Kiểm thử kỹ thuật</a> ·
<a href="evidence/admission-015/live.json">Kiểm tra lại ứng dụng</a>.</p>"""
    backup=root/"evidence/backup-015/readback.json"
    if backup.is_file():
        meta=load_json(backup)
        require(meta["archive"]=="local-015" and meta["head"]==load_json(
                    root/"evidence/history/015/STATE.json" if (root/"evidence/history/015/STATE.json").exists()
                    else root/"STATE.json")["head"]
                and not meta["release_eligible"] and meta["full_readback"] and meta["acl_ok"]
                and not meta["independent_media"] and
                digest(root/"backups/local-015/checkpoint.dpapi")==meta["sha256"],"backup 015")
        body+=f'<p><a href="evidence/backup-015/readback.json">Bản sao trên máy · {meta["files"]} tệp</a></p>'
    return body


def progress_014(root):
    path=root/"evidence/inheritance-014/live.json"
    if not path.is_file():
        return ""
    run=load_json(path)
    state_file=root/"evidence/history/014/STATE.json"
    if not state_file.exists():
        state_file=root/"STATE.json"
    require(run["head"]==load_json(state_file)["local_app"]["head"] and not run["llm"]
            and run["persisted"] and not run["release_eligible"],"local chat revision")
    total=len(run["checks"])
    answers=sum(i["outcome"]=="answer" for i in run["checks"])
    body=f"""<h2>Đợt 014 · Thử ứng dụng cục bộ</h2>
<p><a href="evidence/inheritance-014/USAGE.md">Cách chạy và giới hạn</a> ·
<a href="evidence/inheritance-014/live.json">{total} câu mở qua API</a> ·
{answers} lượt có trả lời, {total-answers} lượt yêu cầu làm rõ.
<a href="evidence/inheritance-014/nhan-dinh-final.png">Câu hỏi về Nhà nước</a>.
Dùng quy tắc trên CPU. Chưa kiểm định mô hình hoặc phát hành dữ liệu.</p>
<p><a href="evidence/inheritance-014/qa/README.md">Kiểm tra kỹ thuật năm đề mở K02</a>.
Chưa có hai người duyệt độc lập.</p>"""
    file=root/"evidence/backup-014/readback.json"
    if file.is_file():
        meta=load_json(file)
        require(meta["head"]==run["head"] and meta["archive"]=="local-014" and meta["full_readback"]
                and meta["acl_ok"] and not meta["release_eligible"] and not meta["independent_media"]
                and digest(root/"backups/local-014/checkpoint.dpapi")==meta["sha256"],"backup 014")
        body+=f'<p><a href="evidence/backup-014/readback.json">Bản sao cục bộ · {meta["files"]} tệp</a></p>'
    return body


def progress_013(root):
    file=root/"evidence/backup-013/readback.json"
    if not file.is_file():
        return ""
    meta=load_json(file)
    require(meta["head"]==load_json(root/"evidence/history/013/STATE.json")["head"] and meta["archive"]=="local-013"
            and meta["full_readback"] and meta["acl_ok"] and not meta["release_eligible"]
            and digest(root/"backups/local-013/checkpoint.dpapi")==meta["sha256"],"backup 013")
    return f"""<h2>Đợt 013 · Kiểm tra phục hồi</h2>
<p><a href="evidence/log-reader-013/NOTES.md">Đọc nhật ký Windows và kiểm SHA256</a> ·
<a href="evidence/backup-013/readback.json">Đọc lại {meta["files"]} tệp kỹ thuật trên cùng máy</a>.
Tại mốc 013, ứng dụng dùng mã 012. Chưa có bản sao độc lập.</p>"""


def progress_012(root):
    file=root/"evidence/academic-012/live.json"
    if not file.is_file():
        return ""
    data=load_json(file)
    require(not data["llm"] and data["persisted"] and len(data["checks"])==27,"academic evidence")
    counts=data["inventory"]
    body=f"""<h2>Đợt 012 · Phiên bản học liệu và câu nhận định</h2>
<p><a href="drafts/academic-012/REVIEW.html">Rà {counts['units']} mục và hai phiếu độc lập</a>.
{counts['exact']} mục trùng nội dung và tiêu đề. {counts['tone']} mục khác vị trí dấu.
Có {counts['topic_edges']} liên kết chủ đề dự kiến và {counts['passages']} vị trí kiểm tra trong kho cục bộ.
Chưa xác nhận trang sách, quyền và nội dung. Chưa phát hành.</p>
<p><a href="evidence/academic-012/USAGE.md">Dùng ứng dụng cục bộ</a> ·
<a href="evidence/academic-012/live.json">27 câu mở</a> ·
<a href="evidence/academic-012/protocol-final.log">144 cặp thử theo thứ tự</a>.
Các phép kiểm này chỉ đánh giá quy tắc, cách chọn nguồn và luồng giao diện.</p>"""
    path=root/"evidence/backup-012/readback.json"
    if path.is_file():
        meta=load_json(path)
        require(meta["head"]==load_json(root/"evidence/history/012/STATE.json")["head"]
                and meta["archive"]=="local-012"
                and meta["full_readback"] and meta["acl_ok"] and not meta["release_eligible"]
                and digest(root/"backups/local-012/checkpoint.dpapi")==meta["sha256"],"backup 012")
        body+=f'<p><a href="evidence/backup-012/readback.json">Bản sao trên máy · {meta["files"]} tệp</a></p>'
    return body


def progress_011(root):
    path=root/"evidence/citation-011/live.json"
    if not path.is_file():
        return ""
    info=load_json(path)
    require(not info["llm"] and info["persisted"] and len(info["checks"])==18, "local app check")
    body="""<h2>Đợt 011 · Tra điều khoản trên ứng dụng cục bộ</h2>
<p>Kiểm 18 câu mở trước và sau thay đổi. Xem <a href="evidence/citation-011/live.json">kết quả</a>
và <a href="evidence/citation-011/USAGE.md">cách tra, giới hạn và trường hợp từ chối</a>.
Đối chiếu trên máy với bản lưu. Không đo độ chính xác mô hình hay xác nhận hiệu lực.</p>"""
    path=root/"evidence/backup-011/readback.json"
    if path.is_file():
        copy=load_json(path)
        require(copy["head"]==load_json(root/"evidence/history/011/STATE.json")["head"]
                and copy["archive"]=="local-011"
                and copy["full_readback"] and copy["acl_ok"] and not copy["release_eligible"]
                and digest(root/"backups/local-011/checkpoint.dpapi")==copy["sha256"],"archive 011")
        body+=f'<p><a href="evidence/backup-011/readback.json">Sao lưu cùng máy · {copy["files"]} tệp</a></p>'
    return body


def progress_010(root):
    path=root/"drafts/corrections-010/index.json"
    if not path.is_file():
        return ""
    from .correction_audit import verify_pack
    info=verify_pack(root)
    body=f"""<h2>Đợt 010 · Đối chiếu điều khoản theo phiên bản</h2>
<p><a href="drafts/corrections-010/REVIEW.html">Kiểm {info["units"]} mục thuộc {info["articles"]} điều</a>
và 4 vị trí tìm ngược. Bản đọc mới bất đồng với đợt 003 ở 4 mục trong Luật 87.
Ghi nhận 52 mục khác vị trí dấu và 1 khác khoảng trắng trong nhóm 53 mục cũ.
<a href="drafts/corrections-010/index.json">{info["probes"]} lượt kiểm tra bản áp dụng</a>.
Chưa cấp quyền trích dẫn.</p>"""
    path=root/"evidence/backup-010/readback.json"
    if path.is_file():
        copy=load_json(path)
        require(copy["head"]==load_json(root/"evidence/history/010/STATE.json")["head"]
                and copy["archive"]=="local-010"
                and copy["full_readback"] and copy["acl_ok"] and not copy["release_eligible"]
                and digest(root/"backups/local-010/checkpoint.dpapi")==copy["sha256"],"archive 010")
        body+=f'<p><a href="evidence/backup-010/readback.json">Sao lưu cùng máy · {copy["files"]} tệp</a></p>'
    return body


def progress_009(root):
    file = root/"evidence/reasoning-009/live.json"
    if not file.is_file():
        return ""
    proof = load_json(file)
    require(proof["llm"] is False and proof["persisted"] and proof["wrong_sources"] == 0,
            "check reasoning probes")
    body = f"""<h2>Đợt 009 · Kiểm tra nhận định và căn cứ</h2>
<p>Đối chiếu {proof['cases']} lượt thử mở qua ứng dụng cục bộ. Kiểm câu trong ảnh, các cách diễn đạt khác,
thực hiện pháp luật và các trường hợp dân sự. Dùng quy tắc trên CPU. Chưa đo chất lượng mô hình.
<a href="evidence/reasoning-009/live.json">Biên bản</a> ·
<a href="evidence/reasoning-009/USAGE.md">Thử trên ứng dụng</a></p>"""
    file = root/"evidence/backup-009/readback.json"
    if file.is_file():
        info = load_json(file)
        require(info["head"] == load_json(root/"evidence/history/009/STATE.json")["head"]
                and info["archive"] == "local-009"
                and info["full_readback"] and info["acl_ok"] and not info["release_eligible"]
                and digest(root/"backups/local-009/checkpoint.dpapi") == info["sha256"], "archive 009")
        body += f'<p><a href="evidence/backup-009/readback.json">Bản sao cùng máy · {info["files"]} tệp</a></p>'
    return body


def progress_008(root):
    folder = root/"evidence/mixed-008"
    if not (folder/"edge.json").is_file():
        return ""
    matrix = load_json(folder/"pairs.json")
    require(matrix["raw_sha256"] == digest(folder/"matrix.log")
            == load_json(folder/"matrix.json")["log_sha256"], "open matrix log drift")
    require(matrix["checked"] == 196 and not matrix["official_metric"], "check open regressions")
    body = """<h2>Đợt 008 · Chấm từng nhận định trong một lượt chat</h2>
<p>Đã thử 196 cặp có thứ tự ghép từ 14 câu mở để phát hiện đảo nhãn, trộn nguồn hoặc bỏ sót câu.
Đây là kiểm tra hồi quy, chưa đo độ chính xác trên đề kín. Xem
<a href="evidence/mixed-008/edge.json">biên bản hai màn hình</a> và
<a href="evidence/mixed-008/USAGE.md">hướng dẫn gửi đề</a>.</p>"""
    file = root/"evidence/backup-008/readback.json"
    if file.is_file():
        info = load_json(file)
        require(info["head"] == load_json(root/"evidence/history/008/STATE.json")["head"]
                and info["archive"] == "local-008"
                and info["full_readback"] and info["acl_ok"] and not info["release_eligible"]
                and digest(root/"backups/local-008/checkpoint.dpapi") == info["sha256"], "archive 008")
        body += f'<p><a href="evidence/backup-008/readback.json">Đọc lại {info["files"]} tệp kỹ thuật</a> trên cùng máy.</p>'
    return body


def progress_007(root):
    if not (root/"drafts/review-007/index.json").is_file():
        return ""
    from .review_links import verify_packet
    require(verify_packet(root) == 34, "invalid supplementary review")
    body = """<h2>Đợt 007 · Đối chiếu đến cấp khoản</h2>
<p><a href="drafts/review-007/REVIEW.html">34 mục kiểm mới</a> ·
<a href="drafts/review-007/index.json">Tra cả hai chiều</a> ·
<a href="evidence/supplement-007/anchors.json">Vị trí tài liệu</a></p>
<p>Đã nối 82 lượt tra cũ đến phiếu. 54 lượt dùng phiếu đúng cấp có sẵn,
20 lượt tách khoản và tám lượt thêm căn cứ. Sáu mục liên quan cần rà riêng.
Cả 68 lượt A/B mới còn trống. Không có kết luận duyệt hoặc quyền trích dẫn.</p>
<p><b>Đính chính phạm vi.</b> Điều 179 Luật 59/2024/QH15 trải từ trang PDF 10–12 của phần tiếp.
Đối chiếu Luật 85/2025/QH15, Điều 3 khoản 9–10 và Điều 6. Kiểm lại ký tự c ở bản ký trang 19.
Ngày 01/03/2027 phải xét Điều 81 và Điều 83 Luật 32/2026/QH16 khi chuyển từ Luật 64.
Mọi mô tả tại các đợt cũ được giữ để đối chiếu lịch sử.</p>"""
    file = root/"evidence/backup-007/readback.json"
    if file.is_file():
        info = load_json(file)
        require(info["head"] == load_json(root/"evidence/history/007/STATE.json")["head"] and info["archive"] == "local-007"
                and info["full_readback"] and info["acl_ok"] and not info["release_eligible"]
                and digest(root/"backups/local-007/checkpoint.dpapi") == info["sha256"], "archive 007")
        body += f'<p><a href="evidence/backup-007/readback.json">Đọc lại {info["files"]} tệp kỹ thuật</a> trên cùng máy.</p>'
    return body


def progress_006(root):
    if not (root/"drafts/alternatives-006/proposal.json").exists():
        return ""
    from .alternatives import verify_files
    plan=verify_files(root)
    d=plan["diagnostics"]
    require(not plan["registration_changed"] and not plan["release_eligible"], "registration scope")
    box=f"""<h2>Đợt 006 · Giữ độ phủ khi có họ bị cách ly</h2>
<p><a href="drafts/alternatives-006/REVIEW.html">Tra thiết kế và họ gần nhất</a> ·
<a href="drafts/alternatives-006/review.json">Danh sách cần phân xử</a></p>
<p>45 thiết kế thay thế dự kiến cho 21 vị trí train, 9 validation và 15 DEV.
Có 7 vị trí thuộc danh sách pilot đã khóa. Sổ cũ vẫn giữ nguyên. Phương án mới giữ phân bố
dạng, chủ đề, độ khó và kết quả mong đợi. Cần xử lý trùng, xác nhận nguồn, thẩm định và khóa phiên bản mới.</p>
<p>Mỗi lượt kiểm {d["pairs_per_view"]} cặp có ít nhất một thiết kế mới.
Có {len(d["flagged_candidates"])} đề xuất bị gắn cờ theo đối chiếu chuỗi từ.
Chưa kiểm câu hỏi, đáp án hoặc bộ kín.</p>"""
    if (root/"drafts/revision-006/index.json").exists():
        from .revision import verify_review
        current=verify_review(root)
        require(current["approval_count"]==0,"review scope")
        box="""<h2>Kiểm thử ứng dụng VietLaw</h2>
<p>Giao diện React gửi câu hỏi đến FastAPI trên <code>http://127.0.0.1:18083/</code>.
Xem <a href="runtime-007/README.md">cách khởi động lại và phạm vi trả lời</a>.
Câu về hai mặt của bản chất Nhà nước được đối chiếu với mục lý luận Chương 1.
Quy tắc trên CPU xử lý từng nhận định đã hỗ trợ. LLM tắt. Không thay đổi production hoặc cấp phép dữ liệu.</p>
<h2>Đợt 006 · Kết quả rà lần hai</h2>
<p><a href="drafts/revision-006/REVIEW.html">45 đề xuất sau khi thay 17 mô tả</a> ·
<a href="evidence/routes-006/routes.json">Tra nguồn K07 hai chiều</a></p>
<p>Trong 82 lượt tra nguồn của tám mục, 54 lượt khớp đúng mục trong lô K06,
20 lượt mới định vị được cấp điều, tám lượt còn thiếu. Chưa cho phép trích dẫn.
Phương án lần một bên dưới được giữ để đối chiếu.</p>"""+box
    file=root/"evidence/backup-006/readback.json"
    if file.exists():
        info=load_json(file)
        require(info["head"]==load_json(root/"evidence/history/006/STATE.json")["head"] and info["archive"]=="local-006"
                and info["full_readback"] and info["acl_ok"] and not info["release_eligible"]
                and digest(root/"backups/local-006/checkpoint.dpapi")==info["sha256"], "archive 006")
        box+=f"""<p><a href="evidence/backup-006/readback.json">Bản sao kỹ thuật 006</a> ·
Đã đọc lại {info['files']} tệp, cùng máy và tài khoản. Chưa đạt 3-2-1.</p>"""
    return box


def render(root):
    def get(name):
        return load_json(root / name)

    state = get("STATE.json")
    require(not get("RELEASE-INDEX.json")["releases"] and not list((root / "releases").glob("*/*")),
            "pre-publication report cannot represent a published release")
    inv = get("inventory-rights.json")
    source_table = table(["Nguồn", "Số lượng", "Đọc", "Lưu", "Train", "Cloud", "Phân phối", "SHA256"],
                         [[r["source_id"], ", ".join(f"{k} {v}" for k, v in r.get("counts", {}).items())
                           or "Theo hồ sơ", *(r["rights"][op]["status"] for op in inv["right_actions"]),
                           r.get("sha256") or r["expected_sha256"]] for r in inv["sources"]])
    modes = summary(get("families.json"))
    allocation = table(["Dạng", "Train", "Validation", "D80", "Giữ chỗ T80"],
                       [[key, *(v[k] for k in ("train", "validation", "development", "test"))]
                        for key, v in sorted(modes["modes"].items())])
    legal = get("legal-snapshot/MANIFEST.json")
    academic = get("academic-snapshot/MANIFEST.json")
    for name, manifest in (("legal", legal), ("academic", academic)):
        directory = root / (name + "-snapshot")
        target = name + ".sqlite"
        records = manifest.get("files", manifest.get("artifacts", {}))
        if name == "legal":
            require(digest(directory / target) == manifest["sqlite_file_sha256"], "legal drift")
        if target in records:
            require(digest(directory / target) == records[target]["sha256"], "snapshot drift")
    official = get("evidence/official-recheck/official-evidence.json")
    official_table = table(["Văn bản", "Kho", "Kết quả so văn bản", "Điều"],
                           [[r["code"], r["dataset"], r["comparison"], r["count"]]
                            for r in official["counts"]])
    modes_diff = modes["difficulties"]
    status = table(["ID", "Trạng thái", "Phụ thuộc", "SHA256 biên nhận"],
                   [[key, row["state"], ", ".join(row["depends_on"]) or "—",
                     row["receipt_sha256"] or "—"] for key, row in state["tasks"].items()])
    probe = get("tokenizer-probe.json")
    tokens = table(["Nhánh", "Prompt", "Đích kèm EOS", "Padding", "Mất đích"],
                   [[key, v["prompt_tokens"], v["loss_tokens"], v["padding_tokens"],
                     "Có" if v["target_cut"] else "Không"] for key, v in probe["arms"].items()])
    numbers = legal["comparison_counts"]
    counts = academic["counts"]
    q = get("drafts/review-001/queue.json")
    tests = root / "evidence/current-suite.json"
    outcome = ""
    if tests.is_file():
        suite = load_json(tests)
        if (suite["head"] == state["head"]
                and digest(root.parent / suite["log"]) == suite["log_sha256"]):
            outcome = f'<p>Kiểm thử riêng của 03 tại SHA trên · {escape(suite["result"])}.</p>'
    checks = legal["checks"]
    extra = ""
    qpath = root / "drafts/review-legal-001/queue.json"
    signals = ""
    if qpath.is_file():
        queue = load_json(qpath)
        by = queue["by_signal"]
        measured = sum(by.values()) - by.get("NO_PIN", 0) - by.get("OFFICIAL_BODY_ABSENT", 0)
        signals = (f"<p>{measured} khóa có thân điều tham chiếu. Bảng chỉ tính mỗi khóa một lần. "
                   "Sai khác có thể do phiên bản, trích xuất hoặc nội dung. "
                   "Cần kiểm từng trường hợp trước khi cho trích dẫn.</p>"
                   + table(["Đối chiếu seed với nguồn công khai", "Khóa"],
                           sorted(by.items())) +
                   '<p><a href="drafts/review-legal-001/queue.json">Danh mục rà 882 khóa</a></p>')
    for label, loc in (("Rà thêm BLHS", "penal-audit"), ("Rà các luật chuyên ngành", "special-laws")):
        path = "evidence/" + loc + "/audit.json"
        if (root / path).is_file():
            extra += f'<li><a href="{path}">{label}</a> · xem phạm vi, bản áp dụng và giới hạn.</li>'
    return f"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>VietLawAssist V3 · Bằng chứng của 03</title>
<style>
:root{{--ink:#132d36;--paper:#faf9f4;--accent:#045a52;--line:#c8d4d1;--light:#e5efeb;--wait:#813800}}
*{{box-sizing:border-box}}body{{margin:auto;max-width:72rem;padding:clamp(1rem,4vw,3rem);background:var(--paper);color:var(--ink);font:1rem/1.55 system-ui,sans-serif}}
header{{border-top:5px solid var(--accent)}}h1,h2{{line-height:1.18}}h1{{font-size:clamp(1.85rem,4vw,3.1rem);letter-spacing:-.035em}}h2{{margin-top:2.4rem}}
p,li{{max-width:78ch}}a{{color:var(--accent);text-underline-offset:.18em}}strong{{color:var(--wait)}}code,td,pre{{overflow-wrap:anywhere}}pre{{white-space:pre-wrap;background:var(--light);padding:1rem}}
.scroll{{overflow:auto}}table{{border-collapse:collapse;font-size:.9rem;width:100%;text-align:left;min-width:39rem}}
th,td{{vertical-align:top;padding:.6rem;border-bottom:1px solid var(--line)}}th{{background:var(--light)}}td:last-child{{max-width:21rem;font: .83rem/1.5 monospace}}
div.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(11rem,1fr));gap:.8rem}}.metrics div{{border-top:1px solid var(--line);padding-block:.65rem}}b{{display:block;font-size:1.85rem;color:var(--accent)}}
@media print{{body{{font-size:10pt}}table{{min-width:0;font-size:8pt}}.scroll{{overflow:visible}}tr{{break-inside:avoid}}}}
</style></head><body>
<header><p>VIETLAWASSIST V3 · 03 · {escape(state['updated_at'])}</p>
<h1>Kiểm kê và kiểm duyệt tri thức</h1>
<p><strong>V1 chưa phát hành.</strong> Chưa đủ điều kiện bàn giao cho 04. Chỉ kiểm CPU, chi phí cloud 0 USD.</p>
<div class="metrics"><div><b>{legal['counts']['comparison_rows']}</b>khóa điều đã so</div>
<div><b>{modes['designs']}</b>phác thảo họ mở</div><div><b>{q['received']}/{q['assignments']}</b>lượt rà lô đầu</div>
<div><b>0</b>hàng đã ký để phát hành</div></div></header>
<p><a href="STATE.json">Trạng thái</a> · <a href="BLOCKERS.md">Việc cần quyết định</a> ·
<a href="drafts/review-001/README.md">Hướng dẫn duyệt</a> · <a href="CHECKPOINT.md">Khôi phục</a></p>
{progress_030(root)}
{progress_029(root)}
{progress_028(root)}
{progress_027(root)}
{progress_026(root)}
{progress_025(root)}
{progress_024(root)}
{progress_023(root)}
{progress_022(root)}
{progress_021(root)}
{progress_020(root)}
{progress_019(root)}
{progress_018(root)}
{progress_017(root)}
{progress_016(root)}
{progress_015(root)}
{progress_014(root)}
{progress_013(root)}
{progress_012(root)}
{progress_011(root)}
{progress_010(root)}
{progress_009(root)}
{progress_008(root)}
{progress_007(root)}
{progress_006(root)}
{progress_005(root)}
{progress_004(root)}
{progress_003(root)}
{progress_002(root)}
<h2>Kiểm tra pháp luật</h2>
<p>P18 có 714 điều, 2.280 hàng khoản hoặc điểm. F có 882 khóa thuộc 17 văn bản.
Trong 714 khóa chung, {numbers['IDENTICAL_BYTES']} thân điều trùng byte, {numbers['TONE_PLACEMENT_CANDIDATE']} khác vị trí dấu thanh,
{numbers['F_MISSING_CLAUSE']} thiếu khoản. Seed thiếu khoản 2 Điều 9 BLHS. Có {numbers['F_ONLY']} khóa chỉ ở F.
Có {legal['inherited_date_counts']['DIFFERENT_INHERITED_FIELDS']} khóa khác trường ngày kế thừa. Phải rà hiệu lực theo ngày tình huống.</p>
<p>FTS5 tra nhãn và vị trí. Kiểm SQLite {checks['quick_check']}, {checks['foreign_key_violations']} lỗi khóa ngoại.
Chưa duyệt căn cứ trích dẫn theo từng phiên bản. <a href="legal-snapshot/MANIFEST.json">Manifest luật</a> ·
<a href="coverage-8.json">Độ phủ 8 dạng</a> · <a href="profiles.json">Bốn kho</a></p>
<h3>Đường cơ sở 001 trước khi rà bổ sung</h3>{signals}
<h3>Đối chiếu chính thức đợt đầu</h3>{official_table}
<ul><li><a href="evidence/official-recheck/official-evidence.json">Nguồn, vị trí và mốc chuyển tiếp</a></li>{extra}</ul>
<h2>Học liệu và quyền sử dụng</h2>
<p>{counts['section']} mục trong 7 chương, {counts['concept']} khái niệm, {counts['family']} nhóm và {counts['curriculum']} đơn vị.
{counts['law_pointers']} liên kết luật chờ xác nhận. {counts['private_draft_notes']} ghi chú nháp.
Đối chiếu metadata 298 trang, cách ly đủ 1.348 đoạn OCR, trong đó 1.323 còn chờ rà.
Không mở PDF cá nhân. Chưa có bằng chứng DUT duyệt ấn bản.</p>
<p>ALLOWED chỉ trong phạm vi kiểm kê hoặc fixture ghi ở <a href="inventory-rights.json">sổ quyền</a>.
UNKNOWN chặn thao tác tương ứng. SHA PDF theo hồ sơ. <a href="academic-snapshot/MANIFEST.json">Manifest học liệu</a> ·
<a href="edition-audit.json">Kiểm ấn bản</a></p>{source_table}
<h2>Thiết kế V1 trước khi viết câu</h2>
<p>Dễ {modes_diff['easy']}, vừa {modes_diff['medium']}, khó {modes_diff['hard']}. Số liệu dưới đây là vị trí thiết kế.
T80 mới giữ chỗ, chưa khóa nội dung. S32 riêng chưa niêm phong. Chưa hoàn tất đối chiếu kín và rà ngữ nghĩa của mẫu thật.</p>
{allocation}
<p>Hạt giống 20261214. Mỗi dạng có 5 vị trí dev dành cho pilot.
Lô rà đầu gồm 5 ca thừa kế, 3 mục pháp lý và 8 ghi chú. Chờ hai người giải và ký độc lập. Chưa đo được giờ công.</p>
<h2>Token và kiểm thử</h2>
<p>Qwen2.5-7B-Instruct tại <code>{probe['model_revision']}</code>. Số token sau đây chỉ đo trên ca giả công khai.
Giới hạn prompt 1.536, đích 512, tổng 2.048. Chưa đo hàng pilot.</p>{tokens}
<p>LAW180 mặc định trả mã 1, fixture lịch sử trả mã 0. Hai ca thừa kế cũ còn chờ phân xử.
Khôi phục 6 tệp giả trên cùng máy. Chưa đạt sao lưu 3-2-1. <a href="restore-fixture.json">Diễn tập</a>.</p>
<p>HEAD <code>{state['head']}</code></p>{outcome}
<h2>Kiểm lại từ cây 03</h2>
<pre>$env:VLA_K05_HOME="$HOME/.codex/vietlaw-v3/03-knowledge"
$env:CUDA_VISIBLE_DEVICES="-1"
$env:VIETLAW_AUTO_SPAWN_DAEMON="0"
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"
$env:TEMP="$env:VLA_K05_HOME/evidence"
$env:TMP=$env:TEMP
$py="$env:VLA_K05_HOME/envs/data/Scripts/python.exe"
&amp; $py -B -m research.v3.knowledge.recovery
&amp; $py -B -m pytest -q -p no:cacheprovider engine/tests/v3_knowledge</pre>
<h2>Biên nhận và phụ thuộc</h2>{status}</body></html>
"""
