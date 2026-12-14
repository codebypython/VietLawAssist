"""CPU regression over open statements. This measures routing consistency, never legal accuracy."""
from itertools import product
from pathlib import Path
import hashlib
import json
import os
import sys

from .course_chat import create_local_app
from .course_sheet import GAP
from .course_claims import NATURE, FUNCTIONS
from .sheet_check import CIVIL, LAW, NEGATIVE, PROMPT

CATEGORIES = (
    (PROMPT.split("\n1.")[-1], "ĐÚNG.", NATURE),
    (NEGATIVE, "SAI.", NATURE),
    ("Nhà nước chỉ thực hiện chức năng đối nội.", "SAI.", FUNCTIONS),
    ("Pháp luật không chỉ có tính giai cấp mà còn có tính xã hội.", "ĐÚNG.", "TH_CH03_SEC01_LAW_ORIGIN_NATURE"),
    ("Quan hệ pháp luật có 4 thành phần.", "SAI.", "TH_CH04_SEC03_QHPL_ELEMENTS"),
    ("Quy phạm pháp luật gồm giả định, quy định và chế tài.", "ĐÚNG.", "TH_CH04_SEC01_QPPL_STRUCTURE"),
    ("Có 4 hình thức thực hiện pháp luật.", "ĐÚNG.", "TH_CH05_SEC01_LAW_IMPLEMENTATION"),
    ("Cấu thành vi phạm pháp luật bao gồm bốn yếu tố.", "ĐÚNG.", "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS"),
    ("Mọi hành vi trái pháp luật đều là vi phạm pháp luật.", "SAI.", "TH_CH05_SEC02_VPPL_SIGNS"),
    ("Mọi quan hệ xã hội đều là quan hệ pháp luật.", "SAI.", "TH_CH04_SEC03_QHPL_ELEMENTS"),
    (CIVIL, "SAI.", LAW),
    ("Trong Nhà nước này, tính xã hội nổi trội hơn tính giai cấp.", GAP, None),
    ("Nhà nước chỉ có tính giai cấp theo Điều 94 BLDS.", GAP, None),
    ("Quy phạm pháp luật gồm giả định? Quy định? Chế tài?", GAP, None),
)


def run(home, temp):
    from fastapi.testclient import TestClient
    app = create_local_app(home, temp/"sheet.db")
    results = []
    with TestClient(app) as client:
        for i,j in product(range(len(CATEGORIES)), repeat=2):
            expected = (CATEGORIES[i], CATEGORIES[j])
            query = "Các nhận định dưới đây đúng hay sai? Giải thích?\n1."+expected[0][0]+"\n2. "+expected[1][0]
            resp = client.post("/api/v1/chat",json={"query":query,"stream":False,"archetype_mode":"AUTO"})
            assert resp.status_code == 200, (i,j,resp.status_code)
            payload = resp.json()
            prov = payload["provenance"]
            rows = prov["statement_results"]
            assert [(r["verdict"], r["source_id"]) for r in rows] == [
                (label, code) for _,label,code in expected], (i,j)
            refs = set(c for _,_,c in expected if c)
            hits = prov["statutory_hits"] + prov["textbook_hits"]
            assert len(hits) == len(refs) and {d["doc_id"] for d in hits} == refs
            verified = prov["verified_parts"]
            assert set(verified["source_ids"]) | set(verified["textbook_ids"]) == refs
            assert not payload["telemetry"]["raw_llm_used"]
            assert (payload["telemetry"]["outcome"] == "answer") == bool(refs)
            assert prov["retrieval_telemetry"]["unanswered_numbers"] == [
                k for k,item in enumerate(expected,1) if item[-1] is None]
            parts = payload["answer"].split("\n\n### Câu ")
            assert len(parts)==2
            for k,part in enumerate(parts):
                assert ("Điều 119" in part) == (expected[k][-1]==LAW)
                assert "Điều 94" not in part
            results.append(dict(pair=[i,j], digests=[r["answer_sha256"] for r in rows]))
        assert app.state.llm_client.calls == 0
    print(json.dumps(dict(scope="OPEN_REGRESSION_ONLY", official_metric=False, pilot_eligible=False,
                          input_count=len(CATEGORIES), checked=len(results), model_calls=0, rows=results)))


if __name__ == "__main__":
    run(Path(os.environ["VLA_K05_HOME"]),Path(sys.argv[1]))
