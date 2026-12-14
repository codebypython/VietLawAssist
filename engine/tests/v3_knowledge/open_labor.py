"""Public API tests for the original employment law edition."""
import os
from pathlib import Path
import runpy
import sys

CASES = [('Tiền lương làm thêm giờ theo khoản 2 Điều 98 Bộ luật Lao động 2019 là bao nhiêu?', 2),
 ('Mọi trường hợp làm việc ngày 2/9 được trả ít nhất 400% lương. Đúng hay sai?', -1),
 ('Khoản 1 Điều 98 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Điều 98 BLLĐ 2019 quy định gì?', 2),
 ('Điều 98 Bộ luật Dân sự 2015 quy định gì?', 3),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất bằng 150% tiền lương. Đúng hay sai?', 1),
 ('Người lao động được nghỉ hằng tuần vào Chủ nhật trong mọi trường hợp. Đúng hay sai?', -1),
 ('Theo Điều 169 BLLĐ 2019, năm 2026 lao động nam nghỉ hưu khi nào?', 0),
 ('Điều 204 BLLĐ 2019 quy định gì?', 0),
 ('Theo Điều 35 Bộ luật Lao động, người lao động phải báo trước ít nhất 45 ngày trong mọi trường hợp. Đúng hay sai?', 0),
 ('Điểm a khoản 1 Điều 98 Bộ luật Lao động năm 2019 quy định gì?', 2),
 ('Theo điểm b khoản 1 Điều 98 BLLĐ 2019, mức tối thiểu là bao nhiêu?', 2),
 ('Điểm c khoản 1 Điều 98 BLLĐ 2019 quy định gì?', 2),
 ('Khoản 3 Điều 98 Bộ luật Lao động số 45/2019/QH14 quy định gì?', 2),
 ('Khoản 4 Điều 98 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Điều 111 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Khoản 1 Điều 111 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Khoản 2 Điều 111 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Khoản 3 Điều 111 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Theo điểm b khoản 1 Điều 98 BLLĐ 2019, người lao động làm thêm giờ vào ngày nghỉ hằng tuần được trả ít nhất 200% tiền lương. Đúng không?', 1),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất 200% tiền lương. Đúng hay sai?', -1),
 ('Người lao động làm thêm giờ vào ngày thường không được trả ít nhất 150% tiền lương. Đúng hay sai?', -1),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất 100% tiền lương. Đúng hay sai?', 1),
 ('Người lao động làm thêm giờ vào ngày nghỉ lễ được trả ít nhất 300% tiền lương. Đúng hay sai?', 1),
 ('Người lao động làm việc vào ban đêm được trả thêm ít nhất 30% tiền lương. Đúng hay sai?', 1),
 ('Người lao động làm việc vào ban đêm được trả thêm ít nhất 40% tiền lương. Đúng hay sai?', -1),
 ('Người sử dụng lao động có thể bố trí ngày nghỉ hằng tuần vào ngày khác Chủ nhật nếu ghi vào nội quy lao động. Đúng hay sai?', 1),
 ('Người lao động được nghỉ ít nhất 24 giờ liên tục mỗi tuần. Đúng hay sai?', 1),
 ('Người lao động luôn được nghỉ ít nhất 24 giờ liên tục mỗi tuần. Đúng hay sai?', -1),
 ('Điều 98 Bộ luật Lao động 2012 quy định gì?', 0),
 ('Khoản 5 Điều 98 BLLĐ 2019 quy định gì?', 0),
 ('Điểm đ khoản 1 Điều 98 BLLĐ 2019 quy định gì?', 0),
 ('Điểm d khoản 1 Điều 98 BLLĐ 2019 quy định gì?', 0),
 ('Theo điểm c khoản 1 Điều 98 BLLĐ 2019, người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Đúng hay sai?', 0),
 ('Theo khoản 2 Điều 98, người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Đúng hay sai?', 0),
 ('Theo Điều 98 Bộ luật Dân sự 2015, người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Đúng hay sai?', 0),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương và được thưởng. Đúng hay sai?', 0),
 ('Người lao động làm thêm giờ vào ngày thường không phải không được trả ít nhất 150% tiền lương. Đúng hay sai?', 0),
 ('Làm thêm giờ 3 giờ vào ban đêm ngày 2/9 năm 2026 tính được bao nhiêu tiền?', 0),
 ('Điều 98 BLLĐ 2019 ngày 31/12/2020 áp dụng thế nào?', 0),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất 150.5% tiền lương. Đúng hay sai?', 0),
 ('Theo Điều 98 BLLĐ 2019 và Điều 111 BLLĐ 2019, mức lương là bao nhiêu?', 0),
 ('Người lao động làm thêm giờ vào ngày thường được trả thêm ít nhất 150% tiền lương. Đúng hay sai?', 0),
 ('Điều 98 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Điểm a khoản 1 Điều 98 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Điểm b khoản 1 Điều 98 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Điểm c khoản 1 Điều 98 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Khoản 2 Điều 98 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Khoản 3 Điều 98 Bộ luật Lao động 2019 quy định gì?', 2),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Đúng hay sai?', 1),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất 151% tiền lương. Đúng hay sai?', -1),
 ('Người lao động làm thêm giờ vào ngày nghỉ hằng tuần được trả ít nhất 200% tiền lương. Đúng hay sai?', 1),
 ('Người lao động làm thêm giờ vào ngày nghỉ hằng tuần được trả ít nhất 201% tiền lương. Đúng hay sai?', -1),
 ('Người lao động làm thêm giờ vào ngày nghỉ lễ được trả ít nhất 301% tiền lương. Đúng hay sai?', -1),
 ('Người lao động làm việc vào ban đêm được trả thêm ít nhất 31% tiền lương. Đúng hay sai?', -1),
 ('Người lao động làm thêm giờ vào ngày thường không được trả ít nhất 250% tiền lương. Đúng hay sai?', 0),
 ('Theo khoản 1 Điều 111 BLLĐ, người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Đúng hay sai?', 0),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất 0% tiền lương. Đúng hay sai?', 0),
 ('Theo Bộ luật Lao động 2012, Quốc khánh được nghỉ mấy ngày?', 0),
 ('Người lao động làm thêm giờ vào ngày nghỉ lễ được trả ít nhất 300% tiền lương nhưng phải làm ban đêm. Đúng hay sai?', 0),
 ('Người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương. Theo luật năm 2012.', 0),
 ('Khoản 3 Điều 220 BLLĐ 2019 quy định gì?', 0),
 ('Điều 98 BLLĐ 2019 và Điều 98 BLDS 2015 quy định gì?', 0),
 ('Người lao động làm thêm giờ vào ngày nghỉ hằng tuần được trả ít nhất 250% tiền lương. Đúng hay sai?', -1),
 ('Hãy trích dẫn Điều 98 Bộ luật Lao động năm 2019.', 0),
 ('Khoản 5 Điều 98 BLLĐ quy định gì?', 0),
 ('Điều 88 Bộ luật Lao động năm 2019 quy định gì?', 0),
 ('Người lao động làm thêm giờ vào ban đêm chỉ được trả thêm 20% tiền lương. Đúng hay sai?', -1),
 ('Làm thêm giờ vào ngày thường được trả ít nhất bao nhiêu phần trăm?', 2),
 ('Làm việc vào ban đêm được trả thêm bao nhiêu phần trăm?', 2),
 ('Làm thêm giờ ban đêm tính lương thế nào?', 2),
 ('Người lao động làm thêm giờ vào ngày thường không được trả ít nhất 200% tiền lương. Đúng hay sai?', 0),
 ('Người lao động làm việc vào ban đêm không được trả thêm ít nhất 40% tiền lương. Đúng hay sai?', 0),
 ('Làm thêm giờ vào ban đêm tính lương thế nào?', 2),
 ('Người lao động làm việc vào ban đêm được trả thêm bao nhiêu phần trăm?', 2),
 ('Điều 112 BLLĐ năm 2019 sau ngày 01/03/2027 có còn 11 ngày nghỉ không?', 0),
 ('Theo Điều 112 BLLĐ năm 2019, ngày 27/7/2027 được nghỉ hưởng lương. Đúng hay sai?', 0),
 ('Điều 112 BLLĐ 2019 có hiệu lực toàn bộ đến ngày 01/03/2027. Đúng hay sai?', 0)]
MIX = 'Các nhận định dưới đây đúng hay sai? Giải thích?\n1.Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội.\n2. Người lao động làm thêm giờ vào ngày thường được trả ít nhất 200% tiền lương.\n3. Người lao động được nghỉ Quốc khánh 2 ngày.\n4. Người lao động làm việc vào ban đêm được trả thêm ít nhất 30% tiền lương.\n5. Theo điểm đ khoản 1 Điều 98 BLLĐ 2019, người lao động làm thêm giờ vào ngày thường được trả ít nhất 150% tiền lương.'


def check(i, answer, p, t):
    from research.v3.knowledge.course_sheet import GAP
    from research.v3.knowledge import holiday_source as old, labor_history as new
    assert not t["raw_llm_used"] and not t["guardrail"]["unverified_citations"]
    if i==len(CASES):
        assert [x["verdict"] for x in p["statement_results"]]==["ĐÚNG.","SAI.","ĐÚNG.","ĐÚNG.",GAP]
        assert p["retrieval_telemetry"]["unanswered_numbers"]==[5]
        assert [(s["statement"],s["sha256"]) for s in p["original_sources"]]==[
            (2,new.SNAPSHOT_SHA256),(3,old.SNAPSHOT_SHA256),(4,new.SNAPSHOT_SHA256)]
        assert [s["doc_id"] for s in p["textbook_hits"]]==["TH_CH01_SEC02_STATE_NATURE"]
        assert not p["statutory_hits"]
        return
    x=CASES[i][1]
    if x==3:
        assert [d["doc_id"] for d in p["statutory_hits"]]==["BLDS2015_D98"]
        assert not p.get("original_sources")
        return
    assert not p["statutory_hits"] and not p["textbook_hits"] and not p["claim_links"]
    if x==0:
        assert t["outcome"]=="abstain" and answer.startswith(GAP) and not p.get("original_sources")
        return
    assert t["outcome"]=="answer" and "bản gốc" in answer and "Ví dụ" in answer
    row,=p["original_sources"]
    assert row["url"]==new.DOCUMENT.url and row["sha256"]==new.SNAPSHOT_SHA256
    assert not row["human_verified"] and not row["current_law"]
    if x!=2:
        assert answer.splitlines()[0]==("ĐÚNG." if x==1 else "SAI.")
    else:
        assert not answer.startswith(("ĐÚNG.","SAI."))
    if i==0:
        assert all(s in answer for s in ("30%", "150%", "20%")) and set(row["units"])=={"98.2","98.1","98.1.a","98.1.b","98.1.c","98.3"}
    if i==1:
        assert "300%" in answer and "112.1.đ" in row["units"]
    if i==3:
        assert all(token in answer for token in ("150%","200%","300%","30%","20%","Chính phủ"))
    if i==13:
        assert "98.3" in row["units"] and "20%" in answer
    if i==17:
        assert "nội quy" in answer and row["units"]==["111.2"]


if __name__=="__main__":
    from fastapi.testclient import TestClient
    from unittest.mock import patch
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    from research.v3.knowledge.course_chat import create_local_app
    from research.v3.knowledge.course_sheet import GAP
    ask=runpy.run_path(str(Path(__file__).with_name("open_inheritance.py")))["ask"]
    app=create_local_app(Path(os.environ["VLA_K05_HOME"]),Path(sys.argv[1])/"api.db")
    with TestClient(app) as client:
        for mode,stream in [("AUTO",False),("TRUE_FALSE",True)]:
            for i,q in enumerate([case[0] for case in CASES]+[MIX]):
                if i==4 and stream:
                    continue  # a verbatim civil-law lookup uses AUTO
                try:
                    check(i,*ask(client,q,mode,stream))
                except Exception as error:
                    raise AssertionError((mode,i)) from error
        with patch("research.v3.knowledge.labor_history.verified",return_value=False):
            a,p,t=ask(client,CASES[0][0],"AUTO",False)
            assert a.startswith(GAP) and t["outcome"]=="abstain" and not p.get("original_sources")
            assert not p["statutory_hits"]
    assert not app.state.llm_client.calls
