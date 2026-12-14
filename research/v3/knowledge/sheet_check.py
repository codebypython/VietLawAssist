"""Exercise the isolated V2 session store and chat protocol on open practice items."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from .chat_check import PROMPT
from .course_chat import create_local_app
from .course_claims import NATURE
from .course_sheet import GAP

LAW = "BLDS2015_D119"
NEGATIVE = "Nhà nước chỉ có tính giai cấp."
CIVIL = "Mọi giao dịch dân sự đều phải lập thành văn bản."
BATCH = PROMPT+"\n2. "+NEGATIVE+"\n3. "+CIVIL
UNKNOWN = "4. Trong nhà nước này, tính xã hội nổi trội hơn."


def check(home, scratch):
    from fastapi.testclient import TestClient
    local = create_local_app(home, scratch/"mixed.db")
    with TestClient(local) as client:
        def send(q, mode="TRUE_FALSE", stream=False, session=None):
            r = client.post("/api/v1/chat", json=dict(
                query=q, archetype_mode=mode, stream=stream, session_id=session))
            assert r.status_code == 200, (r.status_code, r.text[:150])
            if stream:
                assert r.text.strip().endswith("data: [DONE]")
                frames = [json.loads(i[6:]) for i in r.text.splitlines() if i.startswith("data: {")]
                assert [f["type"] for f in frames] == ["provenance","answer","telemetry"]
                a, p, t = frames[1]["content"], frames[0]["data"], frames[2]["data"]
            else:
                data = r.json()
                a, p, t = data["answer"], data["provenance"], data["telemetry"]
            assert t["final_provenance"] == p and p["session_id"] and p["assistant_turn_id"] == t["turn_id"]
            assert t["raw_llm_used"] is False and t["guardrail"]["audit_target"] == "final_answer"
            assert not t["guardrail"]["unverified_citations"] and p["warnings"] == t["warnings"]
            assert not any(s in a for s in ("Điều 94","Điều 404","Điều 648","Điều 546"))
            assert len(p["statement_results"]) == a.count("### Câu ")
            return a,p,t

        baseline, prov, tele = send(BATCH, "AUTO")
        assert [r["verdict"] for r in prov["statement_results"]] == ["ĐÚNG.","SAI.","SAI."]
        assert prov["verified_parts"]["textbook_ids"] == [NATURE]
        assert prov["verified_parts"]["source_ids"] == [LAW]
        assert [r["source_id"] for r in prov["statement_results"]] == [NATURE,NATURE,LAW]
        assert "Điều 119" not in baseline.split("### Câu 3")[0]
        assert baseline.count("Điều 119") == tele["guardrail"]["verified_count"] == 1
        assert len(prov["statutory_hits"]) == len(prov["textbook_hits"]) == 1
        assert tele["outcome"] == "answer" and not prov["warnings"]
        session = prov["session_id"]
        answer, p, t = send(BATCH, stream=True, session=session)
        assert answer == baseline and p["statement_results"] == prov["statement_results"]
        assert p["verified_parts"] == prov["verified_parts"]
        assert p["session_id"] == session
        tail = list(reversed(local.state.session_store.get_recent_turns(session, limit=8)))
        assert [m["role"] for m in tail] == ["user","assistant"]*2
        assert [m["content"] for m in tail] == [BATCH,baseline]*2
        assert json.loads(tail[-1]["provenance_json"])["statement_results"] == p["statement_results"]
        answer, p, t = send(BATCH+"\n"+UNKNOWN,stream=True)
        assert answer.startswith(baseline) and GAP in answer and p["warnings"]
        assert p["statement_results"][-1]["source_id"] is None
        assert p["retrieval_telemetry"]["unanswered_numbers"] == [4]
        answer, p, t = send("1. Chủ thể đó vi phạm.\n2. Có lỗi không?")
        assert t["outcome"] == "abstain" and answer.count(GAP) == 2
        assert not p["textbook_hits"] and not p["statutory_hits"]
        store = local.state.corpus_store
        getdoc = store.get_doc_by_id
        for code in (NATURE, LAW):
            def changed(name, kind):
                doc = getdoc(name, kind)
                return doc.model_copy(update={"content":doc.content+"!"}) if doc and name == code else doc
            with patch.object(store,"get_doc_by_id",side_effect=changed):
                answer, p, t = send(BATCH, stream=True)
                assert [r["source_id"] for r in p["statement_results"]] == [
                    None if id_ == code else id_ for id_ in [NATURE,NATURE,LAW]]
                assert GAP in answer and p["warnings"]
                assert not any(d["doc_id"]==code for d in p["textbook_hits"]+p["statutory_hits"])
        assert client.post("/api/v1/chat",json=dict(query="1. "+NEGATIVE+"\n3. "+CIVIL,
                           archetype_mode="TRUE_FALSE")).status_code == 422
        assert local.state.llm_client.calls == 0
        print("OK JSON AUTO, SSE TRUE_FALSE, history, partial, empty, source drift x2, numbering, 0 model calls")


if __name__ == "__main__":
    check(Path(sys.argv[1]),Path(sys.argv[2]))
