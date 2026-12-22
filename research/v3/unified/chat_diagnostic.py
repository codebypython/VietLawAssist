"""Offline measurement of actual /chat with the candidate DB, tokenizer and no generated answer."""
from __future__ import annotations
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings


class DiagnosticWorker:
    def __init__(self):
        self.calls = 0

    async def stream_chat(self, **kwargs):
        self.calls += 1
        yield {"type": "error", "code": "MODEL_UNAVAILABLE", "message": "Thí nghiệm ngoại tuyến."}


def summarize(rows):
    expected = [r for r in rows if r["action"] == "answer"]
    return {
        "acceptance_evidence": False, "worker": "offline unavailable", "cases": len(rows),
        "http": dict(Counter(r["status"] for r in rows)),
        "outcomes": dict(Counter(r.get("outcome") for r in rows)),
        "sources": dict(Counter(r.get("source") for r in rows)),
        "history_pairs": sum(r["history"] for r in rows),
        "mode_correct": sum(r["predicted"] == r["mode"] for r in rows),
        "expected_answers": len(expected),
        "attempted_answers": sum(r["attempted"] for r in expected),
        "missed_attempts": [r["id"] for r in expected if not r["attempted"]],
        "attempted_other": [r["id"] for r in rows if r["action"] != "answer" and r["attempted"]],
    }


def exercise(client, worker, case):
    request_id = str(uuid4())
    row = dict(id=case["id"], mode=case["mode"], action=case["oracle"]["action"], attempted=False,
               predicted=None, history=False, source="failed", outcome="failed", status=0)
    before = worker.calls
    try:
        response = client.post("/api/v1/chat", json={
            "request_id": request_id, "query": case["question"], "stream": False,
        })
        row["status"] = response.status_code
        data = response.json()
        telemetry = data["telemetry"]
        history = client.app.state.session_store.get_session_turns(data["session_id"])
        row.update(predicted=data["mode"], source=telemetry.get("answer_source"),
                   answer=data["answer"], outcome=telemetry.get("outcome"),
                   coverage=telemetry["evidence_coverage"], reason=telemetry.get("fallback_reason"),
                   as_of=telemetry["as_of"], history=len(history) == 2 and history[-1]["content"] == data["answer"],
                   symbolic=bool(data.get("symbolic_anchor")), attempted=worker.calls > before,
                   telemetry_matches=(worker.calls > before) == telemetry["model_attempted"])
    except Exception as exc:
        import traceback
        row["error"] = traceback.format_exception(exc)[-4:]
    return row


def run(root, legal, destination):
    academic = root / "unified/academic/academic.sqlite"
    dev = root / "unified/dev/d80.jsonl"
    cases = [json.loads(line) for line in dev.read_text(encoding="utf8").splitlines()]
    if len(cases) != 80 or any(row["split"] != "development" for row in cases):
        raise ValueError("D80 only")
    destination.mkdir(exist_ok=False, parents=True)
    with TemporaryDirectory() as state:
        worker = DiagnosticWorker()
        cfg = CloudV2Settings(v3_enabled=True, v3_legal_db=legal, v3_academic_db=academic,
                              v3_academic_sha256=sha256(academic.read_bytes()).hexdigest(),
                              v3_tokenizer_path=root / "03-knowledge/locks/tokenizer-cpu/assets",
                              sessions_db_path=Path(state) / "lab.db")
        rows = []
        with TestClient(create_app(settings=cfg, llm_client=worker)) as client:
            with (destination / "observations.jsonl").open("x", encoding="utf8") as stream:
                for case in cases:
                    row = exercise(client, worker, case)
                    rows.append(row)
                    print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
    result = summarize(rows)
    result["inputs"] = {file.name: sha256(file.read_bytes()).hexdigest() for file in [dev, legal, academic]}
    (destination / "report.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if all("error" not in row and row["telemetry_matches"] for row in rows) else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("legal", type=Path)
    p.add_argument("destination", type=Path)
    args = p.parse_args()
    raise SystemExit(run(args.root, args.legal, args.destination))
