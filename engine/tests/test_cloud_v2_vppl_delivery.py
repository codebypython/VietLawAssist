"""Verify that a civil VPPL answer follows the whole delivery path."""
import json

import pytest

from engine.tests.test_cloud_v2_issue_context import TORT, engine, search
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.vppl_analysis import inspect_vppl


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("bad", [
    "Đây là vi phạm hình sự. Chủ thể có lỗi cố ý trực tiếp.",
    "Theo Điều 584 BLDS 2015, phải bồi thường.",
])
def test_inconsistent_or_partial_draft_and_repair_use_verified_analysis(engine, tmp_path, stream, bad):
    expected = inspect_vppl(TORT, search(engine, TORT).evidence)
    assert expected.answer and expected.reason == "civil_property_damage"
    visible, stored, calls = exchange(engine[1], tmp_path / "sessions.db", query=TORT, mode="AUTO",
                                       stream=stream, replies=(bad,))
    assert calls == 2
    assert visible["answer"] == expected.answer
    info = visible["telemetry"]
    assert info["raw_llm_used"] and info["self_repair_attempted"] and not info["self_repair_succeeded"]
    assert info["answer_source"] == visible["provenance"]["answer_source"] == "evidence_rule"
    assert json.loads(stored["provenance_json"]) == visible["provenance"]
    assert [r["stage"] for r in info["rejected_draft_audits"]] == ["draft", "repair"]
    assert info["guardrail"]["audit_target"] == "final_answer"
    assert info["guardrail"]["verified_count"] == info["guardrail"]["total_citations"] >= 3
    assert not info.get("expanded_evidence")


def test_valid_repair_retains_llm_label(engine, tmp_path):
    assessed = inspect_vppl(TORT, search(engine, TORT).evidence)
    valid = assessed.answer + "\nThiệt hại cần được chứng minh."
    visible, stored, calls = exchange(engine[1], tmp_path / "sessions.db", query=TORT, mode="AUTO",
                                       stream=True, replies=("Đây là vi phạm hành chính.", valid))
    assert calls == 2 and visible["answer"] == valid
    assert visible["provenance"]["answer_source"] == "llm_repaired"
    assert visible["telemetry"]["guardrail"]["audit_target"] == "final_answer"
    assert visible["telemetry"]["self_repair_succeeded"]
    assert json.loads(stored["provenance_json"]) == visible["provenance"]
