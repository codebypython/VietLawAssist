"""Live ASGI regression using only open prompts and a temporary local session."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from .chat_check import PROMPT
from .course_chat import create_local_app
from .course_claims import NATURE
from .course_sheet import auto_sheet, GAP

CIVIL = "Mọi cá nhân đều có năng lực pháp luật dân sự như nhau."
AUTHORITY = "Nộp thuế theo quy định là sử dụng pháp luật."
IMPLEMENT = "TH_CH05_SEC01_LAW_IMPLEMENTATION"
SAMPLES = (
    (PROMPT,"ĐÚNG.",NATURE),
    ("Nhà nước luôn mang tính giai cấp, đúng hay sai?", "ĐÚNG.", NATURE),
    ("Nhà nước là hiện tượng vĩnh cửu.", "SAI.", "TH_CH01_SEC01_STATE_ORIGIN"),
    ("Sử dụng pháp luật là một hình thức thực hiện pháp luật.", "ĐÚNG.", IMPLEMENT),
    (AUTHORITY, "SAI.", IMPLEMENT),
    (CIVIL, "ĐÚNG.", "BLDS2015_D16"),
    ("Người 17 tuổi là người thành niên.", "SAI.", "BLDS2015_D20"),
    ("Người 18 tuổi là người chưa thành niên.", "SAI.", "BLDS2015_D21"),
    ("Giao dịch dân sự có thể được thể hiện bằng lời nói.", "ĐÚNG.", "BLDS2015_D119"),
    ("Mọi điều luật đều có đủ cả 3 bộ phận.", "SAI.", "TH_CH04_SEC02_QPPL_EXPRESSION"),
    ("Mọi sự kiện pháp lý đều phụ thuộc vào ý chí của con người.", "SAI.", "TH_CH04_SEC04_LEGAL_EVENTS"),
    ("Mọi người thành niên đều có năng lực hành vi dân sự đầy đủ.", "SAI.", "BLDS2015_D20"),
)


def check(home, temp):
    from fastapi.testclient import TestClient
    assert not auto_sheet("1. Trình bày các hình thức thực hiện pháp luật.\n3. Cho ví dụ về áp dụng pháp luật.")
    assert auto_sheet("1. Lỗi có 4 dạng.\n2. Lỗi có 3 dạng.")
    app = create_local_app(home,temp/"test.db")
    failures = []
    with TestClient(app) as client:
        def send(q, stream=False):
            r = client.post("/api/v1/chat",json=dict(query=q,stream=stream,
                            archetype_mode="TRUE_FALSE" if stream else "AUTO"))
            assert r.status_code == 200, (q, r.status_code)
            if stream:
                assert r.text.strip().endswith("data: [DONE]")
                frames = [json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: {")]
                a = "".join(f["content"] for f in frames if f["type"] == "answer")
                t, = [f["data"] for f in frames if f["type"] == "telemetry"]
                return a, t["final_provenance"], t
            v = r.json()
            return v["answer"], v["provenance"], v["telemetry"]

        for i,(q, verdict, code) in enumerate(SAMPLES):
            for stream in (False,True):
                a,p,t = send(q,stream)
                hits = [d["doc_id"] for d in p["statutory_hits"]+p["textbook_hits"]]
                if not (a.startswith(verdict) and hits == [code] and "Giải thích" in a and "Ví dụ" in a
                        and t["outcome"] == "answer" and not t["raw_llm_used"]
                        and not t["guardrail"]["unverified_citations"]):
                    failures.append((i,stream,hits,a[:70],t["outcome"]))
        for q in ("Nhà nước là tính xã hội.", "Nhà nước là chức năng đối nội."):
            a,p,t = send(q,True)
            assert not a.startswith(("ĐÚNG.","SAI.")) and not p["statutory_hits"]
        body = PROMPT + "\n" + "\n".join(f"{i}. {r[0]}" for i,r in enumerate(SAMPLES[1:],2))
        body += "\n13. Nhà nước có tính xã hội theo Điều 404 BLDS."
        for stream in (False, True):
            a,p,t = send(body,stream)
            actual = [(r["verdict"],r["source_id"]) for r in p["statement_results"]]
            expected = [r[1:] for r in SAMPLES]+[(GAP,None)]
            if actual != expected:
                failures.append([(i,u,v) for i,(u,v) in enumerate(zip(actual, expected)) if u != v])
            assert "Điều 404" not in a
        a,p,t = send("1. Lỗi có 4 dạng.\n2. Lỗi có 3 dạng.")
        assert [r["verdict"] for r in p["statement_results"]] == ["ĐÚNG.", "SAI."]
        store = app.state.corpus_store
        fetch = store.get_doc_by_id
        for field, value in [("content","changed"),("law_code","other"),("article_number",17),
                             ("effective_date","2099-01-01"),("is_active",False),("source_doc","other"),
                             ("verification_status","curated_unverified")]:
            def drift(code, kind):
                doc = fetch(code, kind)
                return doc.model_copy(update={field:value}) if code == "BLDS2015_D16" else doc
            with patch.object(store,"get_doc_by_id",side_effect=drift):
                a,p,t = send(PROMPT + "\n2. "+CIVIL,True)
                assert [r["source_id"] for r in p["statement_results"]] == [NATURE,None]
                assert "Điều 16" not in a and not p["statutory_hits"]
        for q in ("Sử dụng pháp luật là một hình thức thực hiện pháp luật, theo Điều 404 BLDS.",
                  "Theo Điều 94 BLDS, Nhà nước có tính giai cấp và tính xã hội.",
                  "Mọi cá nhân đều có năng lực pháp luật dân sự như nhau theo Điều 20 BLDS.",
                  "Theo khoản 1 Điều 16 BLDS 2015, mọi cá nhân đều có năng lực pháp luật dân sự như nhau."):
            for stream in (False, True):
                a,p,t = send(q,stream)
                assert t["outcome"] == "abstain" and not p["statutory_hits"] and not p["textbook_hits"]
                assert "Điều " not in a and not t["raw_llm_used"]
        a,p,t = send("Theo khoản 2 Điều 16 BLDS 2015, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.", True)
        assert a.startswith("ĐÚNG.") and "Khoản 2 Điều 16" in a
        assert [d["doc_id"] for d in p["statutory_hits"]] == ["BLDS2015_D16"]
        assert not failures, failures
        assert not app.state.llm_client.calls
    print("Passed JSON and SSE, source isolation, scope, age boundaries and seven source mutations.")


if __name__ == "__main__":
    check(Path(sys.argv[1]),Path(sys.argv[2]))
