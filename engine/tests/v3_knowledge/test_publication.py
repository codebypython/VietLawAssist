"""Independent tests of the promulgation order, normalized pages and as-of routing."""
from datetime import date, timedelta
from pathlib import Path
import os
import pytest

from research.v3.knowledge import publication as pub


def test_separate_clocks():
    order="Hà Nội, ngày 02 tháng 12 năm 2024"
    law="NAY CÔNG BỐ: Luật Tư pháp người chưa thành niên Đã được Quốc hội"
    s=("Thời gian ký: 08.01.2025 CÔNG BÁO/Số 1537 + 1538/Ngày 30-12-2024 "
       "Số: 30/2024/L-CTN "+order+" LỆNH Về việc công bố Luật "+law+
       " khóa XV, kỳ họp thứ 8 thông qua ngày 30 tháng 11 năm 2024./.")
    issue=("Số: 1537 + 1538 Ngày 30 tháng 12 năm 2024 MỤC LỤC Văn bản quy phạm pháp luật Trang "
           "CHỦ TỊCH NƯỚC Lệnh số 30/2024/L-CTN về việc công bố Luật. 02-12-2024 2 "
           "Văn bản quy phạm pháp luật QUỐC HỘI Luật số 59/2024/QH15 luật Tư pháp người chưa thành niên. "
           "(Đăng từ Công báo số 1537 + 1538 đến số 1539 + 1540) 30-11-2024 3")
    result=pub.dates(s,issue)
    assert result["order_date"]=="2024-12-02"
    assert result["adopted"]=="2024-11-30"
    assert result["gazette_date"]=="2024-12-30"
    for old,new in [(order,order+" "+order),("02 tháng","30 tháng"),("59/2024","58/2024"),
                    ("30/2024","32/2024"),("chưa thành","thành"),("thông qua","sửa đổi"),
                    ("02-12-2024","30-12-2024"),("30-11-2024","30-12-2024")]:
        with pytest.raises(ValueError):
            pub.dates(s.replace(old,new),issue) if old in s else pub.dates(s,issue.replace(old,new))


@pytest.mark.parametrize("clause",[2,5,6])
@pytest.mark.parametrize("when,result",[("2024-11-30","BEFORE"),("2024-12-01","BEFORE"),
                                        ("2024-12-02","ON"),("2024-12-03","AFTER")])
def test_order_trigger(clause,when,result):
    r=pub.route(clause,when)
    assert r["relation"]==result and r["trigger"]=="2024-12-02"
    assert not any(r[x] for x in ("citation_allowed","human_verified","release_eligible","train"))
    assert "30/2024/L-CTN" in r["instruments"]
    assert "2028-01-01" not in r.values()


@pytest.mark.parametrize("clause,point,refs",[(1,"đ",[]),(5,"a",[]),(5,"b",[]),(5,"c",[9]),
                                               (6,"a",[9,10]),(6,"b",[9,10])])
def test_territorial_changes(clause,point,refs):
    for delta,relation in [(-1,"BEFORE"),(0,"ON"),(1,"AFTER")]:
        r=pub.route(clause,str(date(2025,7,1)+timedelta(days=delta)),point)
        assert r["amendment_checks"]==refs
        assert r["amendment_boundary"]==(relation if refs else None)
        assert r["review_exception"]==bool(refs)
        if refs:
            assert "85/2025/QH15" in r["instruments"] and "ARTICLE_6_EXCEPTION" in r["conditions"]
        assert not r["citation_allowed"]


def test_conditions_are_not_collapsed():
    assert pub.route(1,"2025-12-31")["relation"]=="BEFORE"
    assert pub.route(3,"2026-01-01")["relation"]=="ON"
    assert pub.route(4,"2026-01-02")["relation"]=="AFTER"
    assert pub.route(7,"2026-01-01")["trigger"] is None
    assert pub.route(7,"2026-01-01")["requires_clauses"]==[5,6]
    assert pub.route(5,"2024-12-02")["amendment_checks"]==[9]
    assert pub.route(6,"2025-08-01")["amendment_checks"]==[9,10]
    assert pub.route(2,"2025-08-01")["amendment_checks"]==[]


@pytest.mark.parametrize("args",[(0,"2026-01-01"),(True,"2026-01-01"),("1","2025-01-01"),
                                 (8,"2026-01-01"),(2,None),(3,"2026-02-30"),(1,"20260701"),
                                 (1,"2026-01-01","e"),(5,"2026-01-01","đ"),(2,"2026-01-01","a"),
                                 (5,"2026-01-01",""),(6,"2026-01-01","ab")])
def test_refuse_unbound_date_or_point(args):
    with pytest.raises(ValueError):
        pub.route(*args)


def test_split_and_pagination():
    paragraphs=["1. A a) First b) Next c) Next d) Next đ) Last", "2. A", "3. A", "4. A",
                "5. A a) First b) Next c) Last", "6. A a) First b) Last", "7. A"]
    pages={10:"Điều 179. Quy định chuyển tiếp "+paragraphs[0][:22],11:paragraphs[0][22:].strip()+" "+" ".join(paragraphs[1:5]),12:" ".join(paragraphs[5:])}
    rows=pub.partition(pages)
    assert len(rows)==17
    assert [s["page"] for s in rows["1"]["ranges"]]==[10,11]
    assert len(rows["1:đ"]["ranges"])==1
    assert rows["1:đ"]["ranges"][0]["page"]==11
    for old,new in [("đ)","e)"),("b)","a)"),("5.","6."),("3.",""),("Last","Last d)")]:
        with pytest.raises(ValueError):
            pub.partition({n:s.replace(old,new) for n,s in pages.items()})
    with pytest.raises(ValueError):
        pub.partition({10:pages[10],12:pages[12]})


def test_pinned_snapshot():
    home=Path(os.environ["VLA_K05_HOME"])
    packet=pub.verify(home)
    assert len(packet["units"])==17
    assert [x["page"] for x in packet["units"]["5"]["ranges"]]==[11,12]
    assert len(packet["probes"])==17*3+5*3
    assert {r["target"] for r in packet["probes"] if r["sampled_around"]=="2025-07-01"}=={
        "5","5:c","6","6:a","6:b"}
    assert not any(r["citation_allowed"] for r in packet["probes"])
    assert packet["units"]["1:đ"]["ranges"][0]["start_cp"]==43
    assert packet["units"]["7"]["ranges"][-1]["end_cp"]==2232
