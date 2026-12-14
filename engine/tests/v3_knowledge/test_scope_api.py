"""Exercise question scope through JSON and streamed answers with a temporary chat store."""
import os
from pathlib import Path
import runpy
import subprocess
import sys


def test_local_requests(tmp_path):
    exe = ["py", "-3.11"] if sys.platform == "win32" else [sys.executable]
    subprocess.run([*exe, "-B", __file__, str(tmp_path)], check=True, timeout=100)


def check(client, case, ask, mode, streaming):
    from research.v3.knowledge.course_claims import NATURE, FUNCTIONS
    from research.v3.knowledge.course_sheet import GAP
    from research.v3.knowledge import labor_history
    question, expected = case
    a, p, t = ask(client, question, mode, streaming)
    assert not t["raw_llm_used"] and not t["guardrail"]["unverified_citations"]
    books = [d["doc_id"] for d in p["textbook_hits"]]
    laws = [d["doc_id"] for d in p["statutory_hits"]]
    originals = p.get("original_sources", [])
    if expected == "?":
        assert t["outcome"] == "abstain" and not (books or laws or originals)
        return
    assert t["outcome"] == "answer"
    if expected == "MIX":
        assert books == [NATURE] and laws == ["BLDS2015_D653"]
        assert [r["verdict"] for r in p["statement_results"]] == [
            "ĐÚNG.", "SAI.", "ĐÚNG.", GAP, "SAI.", "SAI."]
        assert [r["statement"] for r in originals] == [5, 6]
        assert p["retrieval_telemetry"]["unanswered_numbers"] == [4]
        return
    label = {"+": "ĐÚNG.", "-": "SAI.", "=": ""}[expected[-1]]
    if label:
        assert a.splitlines()[0] == label
    assert "Giải thích" in a and "Ví dụ" in a
    unit = expected[:-1]
    if unit in ("N", "F"):
        assert books == [NATURE if unit == "N" else FUNCTIONS]
        assert "Chương 1" in a and "Điều " not in a and not (laws or originals)
    elif unit.startswith("6"):
        assert laws == ["BLDS2015_D" + unit] and "Điều " + unit in a and not (books or originals)
    else:
        assert not (laws or books)
        source, = originals
        if unit in ("sun", "rate"):
            assert source["sha256"] == labor_history.SNAPSHOT_SHA256
            assert ("111.2" if unit == "sun" else "98.3") in source["units"]
        else:
            assert unit in source["units"]


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from research.v3.knowledge.course_chat import create_local_app
    from research.v3.knowledge.course_inheritance import checked, recognize
    from research.v3.knowledge.citation_lookup import source_index

    home = Path(os.environ["VLA_K05_HOME"])
    service = create_local_app(home, Path(sys.argv[1]) / "api.db")
    group = runpy.run_path(str(Path(__file__).with_name("open_scope.py")))
    ask = runpy.run_path(str(Path(__file__).with_name("open_inheritance.py")))["ask"]
    with TestClient(service) as client:
        for case in group["CASES"] + [(group["MIX"], "MIX")]:
            for mode, stream in (("AUTO", False), ("TRUE_FALSE", True)):
                check(client, case, ask, mode, stream)
        proof = recognize(group["CASES"][29][0])
        index = source_index(home)
        doc = service.state.corpus_store.get_doc_by_id("BLDS2015_D653", "article")
        assert checked(proof, doc, index) and not checked(proof, doc, {})
        assert not checked(proof, doc.model_copy(update={"content": doc.content + " "}), index)
        assert not service.state.llm_client.calls
