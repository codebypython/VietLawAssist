"""CPU smoke test using real V2 routing, SQLite storage, JSON and SSE."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from .course_chat import create_local_app
from .course_claims import NATURE, FUNCTIONS

PROMPT = ("Các nhận định dưới đây đúng hay sai? Giải thích?\n"
          "1.Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội.")


def check(home, scratch):
    from fastapi.testclient import TestClient
    from VietLawAssist_Cloud_V2.backend import app as backend
    local = create_local_app(home, scratch / "test-chat.db")
    assert backend.course_proposition(PROMPT) is None
    with TestClient(local) as client:
        store = local.state.corpus_store
        cases = [
            (PROMPT, "ĐÚNG", NATURE),
            ("Có 4 hình thức thực hiện pháp luật.", "ĐÚNG", "TH_CH05_SEC01_LAW_IMPLEMENTATION"),
            ("Quan hệ pháp luật có 4 thành phần. Đúng hay sai?", "SAI", "TH_CH04_SEC03_QHPL_ELEMENTS"),
            ("Đúng/Sai: Pháp luật chỉ mang tính giai cấp.", "SAI", "TH_CH03_SEC01_LAW_ORIGIN_NATURE"),
            ("Quy phạm pháp luật chỉ gồm giả định và quy định.", "SAI", "TH_CH04_SEC01_QPPL_STRUCTURE"),
            ("Lỗi có 4 dạng.", "ĐÚNG", "TH_CH05_SEC04_ERROR_CLASSIFICATION"),
            ("Hình thức nhà nước có 3 yếu tố.", "ĐÚNG", "TH_CH01_SEC05_STATE_FORMS"),
            ("Cấu thành vi phạm pháp luật bao gồm bốn yếu tố.", "ĐÚNG", "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS"),
            ("Nhà nước chỉ có tính giai cấp. Đúng hay sai?", "SAI", NATURE),
            ("Nhà nước chỉ có tính xã hội.", "SAI", NATURE),
            ("Nhà nước vừa có tính xã hội vừa có tính giai cấp.", "ĐÚNG", NATURE),
            ("Nhà nước chỉ thực hiện chức năng đối nội.", "SAI", FUNCTIONS),
            ("Nhận định sau đúng hay sai? 1. Mọi quan hệ xã hội đều là quan hệ pháp luật.",
             "SAI", "TH_CH04_SEC03_QHPL_ELEMENTS"),
            ("Mọi vi phạm pháp luật đều là hành vi trái pháp luật. Đúng hay sai?",
             "ĐÚNG", "TH_CH05_SEC02_VPPL_SIGNS"),
        ]
        def send(query, mode, stream):
            resp = client.post("/api/v1/chat", json=dict(query=query, archetype_mode=mode, stream=stream))
            assert resp.status_code == 200, (resp.status_code, mode, stream)
            if not stream:
                body = resp.json()
                return body["answer"], body["provenance"], body["telemetry"]
            assert resp.text.strip().endswith("data: [DONE]")
            events = [json.loads(x[6:]) for x in resp.text.splitlines() if x.startswith("data: {")]
            assert not any(e["type"] == "error" for e in events)
            payload = {e["type"]: e for e in events}
            assert payload["provenance"]["data"]["statutory_hits"] == []
            tele = payload["telemetry"]["data"]
            return payload["answer"]["content"], tele["final_provenance"], tele

        for i, (q, verdict, expected) in enumerate(cases):
            for mode, stream in (("AUTO", False), ("TRUE_FALSE", True)):
                answer, prov, tele = send(q, mode, stream)
                assert answer.startswith(verdict+"."), (i, mode, answer[:80])
                assert prov["answer_source"] == "evidence_rule" and tele["outcome"] == "answer"
                assert not tele["raw_llm_used"] and not tele["guardrail"]["total_citations"]
                assert prov["verified_parts"]["textbook_ids"] == [expected]
                assert not prov["statutory_hits"] and not prov["verified_parts"]["source_ids"]
                assert [h["doc_id"] for h in prov["textbook_hits"]] == [expected]
                assert store.get_doc_by_id(expected, "textbook").content not in json.dumps(prov, ensure_ascii=False)
                if i == 0:
                    assert all(k in answer.lower() for k in ("tính giai cấp", "tính xã hội", "phòng dịch"))
                    assert "BLDS" not in answer and "Điều " not in answer
                    print(mode, verdict, expected, prov.get("warnings"))
        doc = store.get_doc_by_id(NATURE, "textbook")
        for bad in (None, doc.model_copy(update={"content": doc.content+"!"}),
                    doc.model_copy(update={"is_active": False}), doc.model_copy(update={"chapter_number": 3})):
            with patch.object(store, "get_doc_by_id", return_value=bad):
                answer, prov, tele = send(PROMPT, "AUTO", True)
                assert tele["outcome"] != "answer" and not prov["statutory_hits"] and not prov["textbook_hits"]
        answer, prov, tele = send(PROMPT+"\n2. Nhà nước chỉ có tính xã hội.", "TRUE_FALSE", False)
        assert tele["outcome"] == "answer" and not prov["statutory_hits"]
        assert [x["verdict"] for x in prov["statement_results"]] == ["ĐÚNG.", "SAI."]
        for question in ("Mọi giao dịch dân sự phải được lập thành văn bản. Đúng hay sai?",
                         "Hình thức giao dịch dân sự chỉ có thể là văn bản. Đúng hay sai?",
                         "Điều 119 Bộ luật Dân sự 2015 quy định gì?"):
            answer, prov, tele = send(question, "AUTO", False)
            assert tele["outcome"] == "answer" and not tele["raw_llm_used"]
            assert prov["verified_parts"]["source_ids"] == ["BLDS2015_D119"]
            assert [d["doc_id"] for d in prov["statutory_hits"]] == ["BLDS2015_D119"]
            assert not prov["textbook_hits"] and "Điều 119" in answer
            if "Đúng hay sai" in question:
                assert "SAI" in answer.splitlines()[0]
        assert local.state.llm_client.calls == 0
        print("OK", len(cases)*2, "course answers, 3 legal checks, 1 multi-statement, 4 unsupported, 0 model calls")


if __name__ == "__main__":
    check(Path(sys.argv[1]), Path(sys.argv[2]))
