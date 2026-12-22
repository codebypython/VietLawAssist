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


@pytest.mark.parametrize(
    ("failure", "expected_source", "status"),
    [
        ("rejected", "evidence_rule", 200),
        ("repair-timeout", "evidence_rule", 200),
        ("partial-timeout", "evidence_rule", 200),
        ("repair-unreachable", "evidence_only", 200),
        ("draft-timeout", "unavailable", 503),
        ("draft-unreachable", "unavailable", 503),
        ("repair-incomplete", "evidence_only", 200),
    ],
)
def test_signal_statutes_and_lesson_survive_both_writer_attempts(tmp_path, failure, expected_source, status):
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
            phase = "draft" if len(contexts) == 1 else "repair"
            if failure == f"{phase}-timeout":
                raise TimeoutError("Synthetic model timeout")
            if failure == f"{phase}-unreachable":
                raise ConnectionError("Synthetic network error")
            if phase == "repair" and failure in {"partial-timeout", "repair-incomplete"}:
                yield {"type": "delta", "content": "Chữ thử CHƯA_KIỂM từ luồng bị cắt. "}
                if failure == "partial-timeout":
                    raise TimeoutError("Synthetic model timeout after a partial delta")
                return
            yield {"type": "delta", "content": "Theo Điều 9999 BLDS, đèn đỏ cho phép đi."}
            yield {"type": "finish", "done": True, "finish_reason": "stop"}

    query = (
        "Đề xác định đèn đỏ đang có hiệu lệnh cấm đi. Người lái xe thành niên thấy đèn đỏ "
        "trên đường công cộng nhưng chủ động đi tiếp vì sợ muộn. Không có hiệu lệnh ưu tiên "
        "và không xảy ra tai nạn. Phân tích cấu thành và loại vi phạm."
    )
    with TestClient(create_app(settings=cfg, llm_client=Worker())) as client:
        request = {
            "request_id": str(uuid4()), "query": query, "as_of": "2026-12-14",
            "archetype_mode": "VPPL_ELEMENTS", "stream": False,
        }
        res = client.post("/api/v1/chat", json=request)
        assert res.status_code == status
        result = res.json()
        if status == 200:
            replay = client.post("/api/v1/chat", json={**request, "stream": True})
            assert replay.status_code == 200
            events = [json.loads(line[6:]) for line in replay.text.splitlines() if line.startswith("data: {")]
            assert [e["content"] for e in events if e["type"] == "answer"] == [result["answer"]]
            assert not [e for e in events if e["type"] == "error"]
            turns = client.app.state.session_store.get_session_turns(result["session_id"])
            assert [t["content"] for t in turns if t["role"] == "assistant"] == [result["answer"]]
    proof = result["provenance"]
    coverage = proof["evidence_coverage"]
    assert len(contexts) == (1 if failure.startswith("draft-") else 2)
    assert all(context == contexts[0] for context in contexts)
    assert 0 < coverage["evidence_tokens"] <= 3072
    assert coverage["prompt_tokens"] + coverage["reserve_tokens"] <= 8192
    lesson = "F-LEARNING:section:2.4.1.2"
    assert {"TTATGTDB2024_D11", "XLVPHC2012_D2", lesson} <= set(coverage["kept_ids"])
    for snippet in ("Tín hiệu đèn màu đỏ là cấm đi", "Vi phạm hành chính là hành vi có lỗi", lesson):
        assert snippet in contexts[0]
    assert proof["answer_source"] == expected_source
    telemetry = result["telemetry"]
    assert telemetry["model_attempted"] and not telemetry["model_authored"]
    assert not telemetry["self_repair_succeeded"]
    stages = [audit["stage"] for audit in telemetry.get("rejected_draft_audits", [])]
    if failure.startswith("draft-"):
        code = "LLM_TIMEOUT" if failure.endswith("timeout") else "LLM_UNREACHABLE"
        assert result["error"]["code"] == code
        assert not telemetry["self_repair_attempted"] and not stages
    else:
        assert telemetry["self_repair_attempted"]
        assert stages == (["draft", "repair"] if failure == "rejected" else ["draft"])
    if expected_source == "evidence_rule":
        assert set(proof["verified_parts"]["source_ids"]) == {"TTATGTDB2024_D11", "XLVPHC2012_D2"}
        assert lesson in proof["verified_parts"]["textbook_ids"]
        assert telemetry["guardrail"]["audit_target"] == "final_answer"
        assert telemetry["guardrail"]["candidate_stage"] == "rule"
        assert telemetry["model_fallback"]
        assert telemetry["model_fallback_reason"] == ("rejected" if failure == "rejected" else "timeout")
        for snippet in ("điểm c khoản 4 Điều 11", "khoản 1 Điều 2", "Lý trí", "Ý chí", f"[{lesson}]"):
            assert snippet in result["answer"]
    else:
        assert not proof["verified_parts"]["source_ids"]
        if failure == "repair-unreachable":
            assert telemetry["fallback_reason"] == "unavailable"
        elif failure == "repair-incomplete":
            assert telemetry["fallback_reason"] == "incomplete"
    assert "9999" not in result["answer"] and "CHƯA_KIỂM" not in result["answer"]
