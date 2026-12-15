"""Exercise the real V3 renderer, tokenizer, citations and fallback in one request."""
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings


def test_signal_statutes_and_lesson_survive_both_writer_attempts(tmp_path):
    if not os.getenv("VLA_STAGE_PACKAGE"):
        pytest.skip("requires staged V3 databases and Qwen tokenizer")
    package = Path(os.environ["VLA_STAGE_PACKAGE"])
    manifest = (package / "manifest.json").read_bytes()
    assert sha256(manifest).hexdigest() == os.environ["VLA_STAGE_PACKAGE_SHA256"]
    env = json.loads(manifest)["runtime"]["env"]
    root = package / "webroot"
    cfg = CloudV2Settings(
        v3_enabled=True, sessions_db_path=tmp_path / "state.db", corpus_db_path=root / "civil.db",
        v3_legal_db=root / "civil.db", v3_legal_sha256=env["VIETLAW_V3_LEGAL_SHA256"],
        v3_academic_db=root / "academic.sqlite", v3_academic_sha256=env["VIETLAW_V3_ACADEMIC_SHA256"],
        v3_tokenizer_path=root / env["VIETLAW_V3_TOKENIZER_PATH"].removeprefix("/root/"),
    )
    contexts = []

    class Worker:
        async def stream_chat(self, **kwargs):
            contexts.append(json.loads(kwargs["messages"][1]["content"])["can_cu_truy_xuat"])
            yield {"type": "delta", "content": "Theo Điều 9999 BLDS, đèn đỏ cho phép đi."}
            yield {"type": "finish", "done": True, "finish_reason": "stop"}

    query = (
        "Người lái xe đã thành niên, thấy đèn đỏ nhưng vẫn cố ý đi tiếp qua ngã tư. "
        "Không có hiệu lệnh ưu tiên. Không xảy ra tai nạn. "
        "Phân tích bốn mặt cấu thành vi phạm pháp luật và loại vi phạm."
    )
    with TestClient(create_app(settings=cfg, llm_client=Worker())) as client:
        res = client.post("/api/v1/chat", json={
            "request_id": str(uuid4()), "query": query, "as_of": "2026-12-14",
            "archetype_mode": "VPPL_ELEMENTS", "stream": False,
        })
    assert res.status_code == 200
    result = res.json()
    proof = result["provenance"]
    coverage = proof["evidence_coverage"]
    assert len(contexts) == 2 and contexts[0] == contexts[1]
    assert 0 < coverage["evidence_tokens"] <= 3072
    assert coverage["prompt_tokens"] + coverage["reserve_tokens"] <= 8192
    lesson = "F-LEARNING:section:2.4.1.2"
    assert {"TTATGTDB2024_D11", "XLVPHC2012_D2", lesson} <= set(coverage["kept_ids"])
    for snippet in ("Tín hiệu đèn màu đỏ là cấm đi", "Vi phạm hành chính là hành vi có lỗi", lesson):
        assert snippet in contexts[0]
    assert proof["answer_source"] == "evidence_rule"
    assert lesson in proof["verified_parts"]["textbook_ids"]
    for snippet in ("điểm c khoản 4 Điều 11", "khoản 1 Điều 2", f"[{lesson}]"):
        assert snippet in result["answer"]
    assert "9999" not in result["answer"]
