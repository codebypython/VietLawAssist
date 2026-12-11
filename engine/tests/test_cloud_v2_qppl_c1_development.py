"""Frozen development cases, exact /api/v1/chat transport and visible output."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


ROOT = Path(__file__).resolve().parents[2]
DEV = ROOT / "docs/learning/demo-pbl6/qppl-c1"
VALID = (
    "**Giả định**\n\nNgười từ đủ sáu tuổi đến chưa đủ mười lăm tuổi xác lập giao dịch dân sự.\n\n"
    "**Quy định**\n\nPhải được người đại diện theo pháp luật đồng ý, trừ giao dịch dân sự phục vụ nhu cầu sinh hoạt hàng ngày.\n\n"
    "**Chế tài**\n\nKhoản này không nêu chế tài trực tiếp.\n\nCăn cứ khoản 3 Điều 21 BLDS 2015."
)


def load_cases():
    data = (DEV / "cases.json").read_bytes()
    declared = (DEV / "cases.sha256").read_text(encoding="ascii").split()[0]
    assert hashlib.sha256(data).hexdigest() == declared
    return json.loads(data)["items"]


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("qppl-c1") / "corpus.db"
    assert build_vietlaw_db(path)["corpus_sha256"] == "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"
    return path


def probe(client_db: Path, session_db: Path, case: dict) -> tuple[dict, list]:
    calls = []

    def provider(req):
        outgoing = json.loads(req.content)
        calls.append(outgoing)
        draft = {
            "bad_clause": "Căn cứ khoản 99 Điều 132 BLHS 2015, nội dung đã được phân tích.",
            "no_reference": "Bài này có giả định, quy định và chế tài như đã giải thích.",
            "valid": VALID,
        }.get(case["reply"])
        if draft is None:
            # Baseline can reach the LLM before a new source check is installed.
            draft = "Không xác minh được điều khoản."
        chunks = [
            {"choices": [{"delta": {"content": draft}, "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ]
        content = "".join("data: " + json.dumps(x, ensure_ascii=False) + "\n\n" for x in chunks)
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=content + "data: [DONE]\n\n")

    llm = CloudLLMClient("http://qppl-fixture.invalid/v1", "fixture", transport=httpx.MockTransport(provider))
    config = CloudV2Settings(corpus_db_path=client_db, sessions_db_path=session_db, load_neural_models=False)
    with TestClient(create_app(settings=config, llm_client=llm)) as cli:
        response = cli.post("/api/v1/chat", json={"query": case["query"], "stream": False,
                                                 "archetype_mode": "QPPL_STRUCTURE"})
    assert response.status_code == 200
    return response.json(), calls


def components(answer: str, case: dict) -> list[bool] | None:
    if case["parts"] is None:
        return None
    labels = (("**Giả định**", "**Quy định"), ("**Quy định", "**Chế tài"), ("**Chế tài", "**Căn cứ"))
    lower = answer.casefold()
    results = []
    for markers, words in zip(labels, case["parts"]):
        left, right = (m.casefold() for m in markers)
        start = lower.find(left)
        end = lower.find(right, start + len(left)) if start >= 0 else -1
        section = lower[start:end if end >= 0 else None] if start >= 0 else ""
        results.append(all(x.casefold() in section for x in words))
    return results


@pytest.mark.parametrize("case", load_cases(), ids=lambda case: case["id"])
def test_development_case(corpus, tmp_path, case):
    answer, calls = probe(corpus, tmp_path / "sessions.db", case)
    text = answer["answer"]
    telemetry = answer["telemetry"]
    assert telemetry["outcome"] == case["outcome"]
    assert telemetry["answer_source"] == case["source"]
    if case.get("ref"):
        assert case["ref"].casefold() in text.casefold()
    assert all(x.casefold() in text.casefold() for x in case.get("answer_contains", []))
    assert all(x.casefold() not in text.casefold() for x in case.get("forbidden", []))
    parts = components(text, case)
    assert parts is None or all(parts)
    if case["reply"] in {"bad_clause", "no_reference"}:
        assert len(calls) == 2
        assert telemetry["self_repair_attempted"]
        assert telemetry["self_repair_succeeded"] is False
    elif case["reply"] == "valid":
        assert len(calls) == 1
    else:
        assert not calls
