
import asyncio
import json
from hashlib import sha256
from uuid import uuid4

import pytest

from research.v3.unified import dev_collect, dev_matrix, dev_trace
from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM

CASE = {
    "id": "d80-synthetic", "family_id": "family", "question": "Nêu quy tắc.",
    "as_of": "2026-12-14", "mode": "GENERAL_THEORY",
}
PROMPT = [
    {"role":"system","content":"instructions"},
    {"role":"user","content":'{"cau_hoi":"X","can_cu_truy_xuat":"Y","ket_qua_bo_giai":null,"du_kien_doi_chieu":null}'},
]
H = "1" * 64

def trace(client, output, telemetry):
    worker = dev_trace.TraceWorker(client, ThinkStreamFSM, 2048)
    rid = str(uuid4())
    worker.begin(rid)
    async def generate():
        for _ in output:
            async for _ in worker.stream_chat(messages=PROMPT, temperature=0):
                pass
    asyncio.run(generate())
    return dev_trace.observation(CASE, rid, 200, {"telemetry": telemetry, "answer": "Lời giải cuối."},
                                 worker.attempts, worker.context, worker.solver_result)


@pytest.mark.parametrize(("raw", "state"), [
    ("", "raw_empty"),
    (" \r\n", "markup_or_whitespace"),
    ("</think>", "markup_or_whitespace"),
    ("<think>mật văn</think>  ", "hidden_thought_only"),
    ("<{think>mật văn", "hidden_thought_only"),
    ("<think>mật văn</think>\ntrả lời", "visible"),
])
def test_empty_and_hidden_streams_remain_distinguishable(raw, state):
    row = trace(lambda *_: (raw, "stop"), [raw], {"answer_source": "llm" if state == "visible" else "symbolic"})
    cap = row["attempt_diagnostics"][0]
    assert cap["state"] == state
    assert cap["raw_sha256"] == sha256(raw.encode()).hexdigest()
    assert cap["raw_bytes"] == len(raw.encode())
    assert cap["decision"] == ("accepted" if state == "visible" else state)
    assert row["draft"] == ("trả lời" if state == "visible" else None)
    assert "mật văn" not in json.dumps(row, ensure_ascii=False)


@pytest.mark.parametrize(("finish", "decision"), [("length", "truncated"), (None, "incomplete")])
def test_partial_text_remains_available_without_being_accepted(finish, decision):
    row = trace(lambda *_: ("Bản nháp dang dở", finish), [finish], {"answer_source":"evidence_only"})
    assert row["draft"] == "Bản nháp dang dở"
    assert row["attempt_diagnostics"][0]["decision"] == decision


def test_both_rejected_attempts_persist_to_results_with_verified_hashes(tmp_path):
    content = ("<think>mật văn</think> Bản nháp (a\u0301).", "Bản sửa vẫn sai.")
    identity = {key: (None if key == "observed_adapter_sha256" else H) for key in (
        "worker_container_id","observed_revision","observed_adapter_sha256","observed_adapter_config_sha256"
    )}
    session = dev_collect.Session(identity, 3407, lambda rid, nth, messages, cap, seed: {
        **identity, "request_id":rid, "attempt":nth, "seed":seed, "prompt_tokens":140,
        "generated_tokens":11, "finish_reason":"stop", "text":content[nth-1],
    })
    row = trace(session.generate, content, {
        "answer_source":"evidence_only", "self_repair_attempted":True,
        "rejected_draft_audits": [
            {"stage":"draft", "total_citations":4, "verified_count":3},
            {"stage":"repair", "claim_entailment":"CONTRADICTED", "grounding_issue":"thiếu luận cứ"},
        ],
    })
    report = dev_collect.write_results(tmp_path, {"origin":"modal_l4","arm":"C2"}, [CASE], [row], session)
    state = json.loads((tmp_path / "observations.jsonl").read_bytes())
    assert report["attempt_capture"] == state["attempt_capture"] == dev_trace.ATTEMPT_CAPTURE
    assert report["stages"] == {"draft":1,"repair":1,"final":1}
    for i, stage in enumerate(("draft","repair")):
        pred = json.loads((tmp_path / (stage + ".predictions.jsonl")).read_bytes())
        capture = state["attempts"][i]["capture"]
        assert capture["decision"] == "verification_rejected"
        assert capture["raw_sha256"] == sha256(content[i].encode()).hexdigest()
        assert capture["visible_sha256"] == sha256(pred["answer"].encode()).hexdigest()
        assert "mật văn" not in pred["answer"] and "mật văn" not in json.dumps(state,ensure_ascii=False)
    assert state["attempts"][0]["capture"]["audit_issues"] == ["unverified_citations"]
    assert state["attempts"][1]["capture"]["audit_issues"] == ["contradicted_claim","grounding_issue"]
    assert dev_matrix._attempt_receipts_match(state["attempts"],2)
    state["attempts"][1]["capture"]["raw_sha256"] = "2"*64
    assert not dev_matrix._attempt_receipts_match(state["attempts"],2)


def test_nonempty_thought_only_repair_counts_once_without_a_prediction(tmp_path):
    raw = "Bản nháp sai.", "<think>mật văn</think>"
    session = dev_collect.Session.offline("C2",3407)
    def simulated(rid, nth, messages, cap):
        text = raw[nth-1]
        session.calls.setdefault(rid, []).append({
            "prompt_sha256":dev_collect.digest(dev_collect.worker.canonical(messages)),
            "text_sha256":sha256(text.encode()).hexdigest(), "finish_reason":"stop",
        })
        return text, "stop"
    row = trace(simulated, raw, {"answer_source":"symbolic", "self_repair_attempted":True})
    report = dev_collect.write_results(tmp_path, {"origin":"offline","arm":"C2"},[CASE],[row],session)
    assert report["attempts"] == 2 and report["stages"]["repair"] == 0
    assert not (tmp_path/"repair.predictions.jsonl").exists()
    state = json.loads((tmp_path/"observations.jsonl").read_bytes())
    assert state["attempts"][-1]["capture"]["decision"] == "hidden_thought_only"
    assert b"think" not in (tmp_path/"draft.predictions.jsonl").read_bytes()
