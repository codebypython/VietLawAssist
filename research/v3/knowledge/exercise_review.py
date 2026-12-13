"""Reconcile the five pinned K02 open exercises without replacing their evidence."""
import json
from pathlib import Path

from .branch_checks import verify_annotated
from .oracle import case_digest
from .recovery import checked_path, digest, load_json, publish, require

HOME = Path.home()/".codex/vietlaw-v3/03-knowledge"
PINS = {
    "drafts/oracle/exercises.json": "d6c82421b80738b8ed4959bdbf52a0579b08678405df70c6dcf3c6edf47fe1a9",
    "drafts/oracle/candidate-key.json": "4b263a4f288b89539bc43fccc291f9aec18ac1bc171e1d6c212fd2a7b31b3ccb",
    "evidence/inheritance-003/audit.json": "385859850f5fb36f8273c6dc0f6da0de990344d3634cddf57c7fc31fc68f4f8f",
}
# Separate candidate annotations based on the roles described in each exercise.
# Never infer a branch type by counting its recipients.
ROLES = {
    "ORACLE-K02-001": [("direct",["cha"]),("direct",["con"])],
    "ORACLE-K02-002": [("direct",["vo"]),("direct",["con_gai"]),
                       ("representation",["chau_1","chau_2"])],
    "ORACLE-K02-003": [("direct",["me"]),("direct",["con_truong_thanh"])],
    "ORACLE-K02-004": [("direct",["me"]),("direct",["con"])],
    "ORACLE-K02-005": [],
}
CLARIFY = {
    "ORACLE-K02-004": ("ngay_sinh","Ngày sinh chính xác"),
    "ORACLE-K02-005": ("phan_quyen","tỷ lệ quyền sở hữu"),
}


def crosscheck(cases,keys):
    require([x["id"] for x in cases]==list(ROLES) and set(keys)==set(ROLES), "incomplete cases")
    results=[]
    for case in cases:
        name=case["id"]
        proof=keys[name]
        roles=ROLES[name]
        missing=[]
        if name in CLARIFY:
            key,phrase=CLARIFY[name]
            require(phrase in proof.get("requires",""), "clarification wording")
            missing.append(key)
        require([group for _,group in roles]==case.get("lawful_branches",[])
                and case.get("missing",[])==missing, "annotation drift")
        if name.endswith("004"):
            require("chưa rõ ngày" in case["prompt"] and
                    "Nếu đã thành niên thì người con có khả năng lao động." in case["prompt"]
                    and len(case["scenarios"])==2, "changed condition")
        new_case=dict(case,lawful_branches=[dict(kind=k,recipients=g) for k,g in roles])
        issues=verify_annotated(new_case,dict(proof,requires_keys=missing))
        results.append(dict(id=name,exercise_sha256=case_digest(case),types=[k for k,_ in roles],
                            conditional=len(case.get("scenarios",[])),clarify=missing,
                            diagnostics=issues,status="PENDING_INDEPENDENT_REVIEW"))
    return results


def report():
    for name,pin in PINS.items():
        require(digest(checked_path(HOME,name))==pin,"K02 input drift")
    cases,keys,previous=[load_json(HOME/name) for name in PINS]
    require("khả năng lao động" in previous["cases"][3]["unresolved_facts"][0],
            "unexpected earlier review note")
    rows=crosscheck(cases,keys)
    return dict(owner="03",task="K02",inputs=PINS,checks=len(rows),cases=rows,
                errors=sum(bool(row["diagnostics"]) for row in rows),
                correction=dict(case="ORACLE-K02-004",missing="ngay_sinh",
                                stated_if_adult="co_kha_nang_lao_dong",
                                supersedes="inheritance-003/audit.json#/cases/3/unresolved_facts/0"),
                reviewed=0,release_eligible=False)


def render(result):
    require(result["checks"]==5 and result["errors"]==0 and result["reviewed"]==0,
            "check results before producing correction")
    return """# K02 · Đính chính phiếu đối chiếu 003

**PENDING · Chưa có xác nhận chuyên môn.** Gửi kèm hướng dẫn này cho cả hai bên khi giao lô thử. Tự giải từng bài trên phiếu riêng. Không xem khóa ứng viên hoặc lời giải của bên kia.

- ORACLE-K02-004 cần ngày sinh chính xác của người con để xét tuổi tại ngày mở thừa kế 10/04/2025. Đề đã giả định người con có khả năng lao động nếu đã thành niên. Đối chiếu cả hai trường hợp trong đề. Không yêu cầu bổ sung thông tin đã cho.
- ORACLE-K02-005 cần tỷ lệ quyền sở hữu theo phần của người để lại di sản. Giữ kết quả dưới dạng công thức cho tới khi có tỷ lệ. Không mặc định chia đôi.
- Với mọi bài, ghi rõ nhánh trực tiếp hoặc thế vị dựa trên quan hệ và thời điểm. Số người trong nhánh không đủ để xác định loại nhánh. Nêu căn cứ riêng cho tư cách hưởng và khoản bù nếu có.

Ghi chú này thay phần dữ kiện thiếu của ca 004 ở bản đối chiếu 003 và các hướng dẫn dẫn lại nhận định đó. Năm đề, các phiếu ban đầu và biên nhận cũ giữ nguyên. Đây là bước kiểm tra tính nhất quán của đề. Việc xác nhận pháp lý, số học và quyền sử dụng phải có chứng cứ độc lập.
"""


if __name__=="__main__":
    result=report()
    note=render(result).encode("utf-8")
    from .recovery import no_links
    path=HOME/"drafts/review-004/README.md"
    no_links(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        with path.open("xb") as out:
            out.write(note)
    require(path.read_bytes()==note,"correction changed")
    audit=HOME/"evidence/exercise-004/audit.json"
    if not audit.exists():
        publish(audit,result)
    require(load_json(audit)==result,"wrong report")
    print(json.dumps(dict(checks=result["checks"],errors=result["errors"],sha256=digest(audit),
                          reviewed=0,release_eligible=False)))
