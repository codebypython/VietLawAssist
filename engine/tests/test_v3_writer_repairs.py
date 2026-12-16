"""Ground the writer and its one repair in the supplied source and solver facts."""

import json

from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend.composition import writer_guidance


def test_repair_receives_exact_scope_instructions_and_untrusted_draft(server):
    client, worker = server
    draft = worker.drafts[0]

    # An explicit example request follows the evidence-only restart path below.
    reply = client.post("/api/v1/chat", json=body("Cầm cố và thế chấp khác nhau thế nào về việc giao tài sản?"))

    assert reply.status_code == 200
    assert reply.json()["telemetry"]["answer_source"] == "llm_repaired"
    assert len(worker.calls) == 2
    repair = worker.calls[1]
    assert [message["role"] for message in repair] == ["system", "user", "user"]
    system = repair[0]["content"].lower()
    assert "đúng điểm, khoản, điều và tên luật" in system
    assert "chỉ dùng ngoặc kép khi khớp nguyên văn" in system
    assert "chỉ nêu kết luận có căn cứ" in system
    assert "sửa hết các lỗi" in system
    data = json.loads(repair[-1]["content"])
    assert data["ban_nhap_can_sua"] == draft
    assert "9999" in data["yeu_cau_doi_chieu"]


def test_example_request_restarts_without_the_rejected_derivation(server):
    client, worker = server
    draft, good = worker.drafts
    reply = client.post("/api/v1/chat", json=body()).json()
    assert len(worker.calls) == 2 and worker.calls[1][:-1] == worker.calls[0]
    retry = json.loads(worker.calls[1][-1]["content"])
    assert retry["ban_nhap_can_sua"] == ""
    assert draft not in str(retry) and "9999" not in str(retry)
    assert "ví dụ" in retry["yeu_cau_doi_chieu"]
    assert reply["answer"] == good and reply["telemetry"]["answer_source"] == "llm_repaired"


def test_writer_preserves_verified_age_penalty_bracket_and_conclusion():
    guidance = writer_guidance("CRIMINAL_AGE")
    assert "ket_qua_bo_giai" in guidance and "du_kien_doi_chieu" in guidance
    assert "giữ đúng số năm, tháng và ngày" in guidance
    assert "chỉ dùng khung của đúng khoản đang xét" in guidance
    assert "danh mục không quyết định mức độ" in guidance
    assert "đáp ứng điều kiện tuổi" in guidance


def test_writer_keeps_intestate_portion_separate_from_valid_will():
    guidance = writer_guidance("CIVIL_INHERIT")
    assert "giữ nguyên phạm vi từng phần di sản" in guidance
    assert "giữ riêng phần di chúc còn hiệu lực" in guidance.lower()
    assert "phần mất hiệu lực hoặc chưa được định đoạt chia theo luật" in guidance.lower()
    assert "assumptions" in guidance and "representation_steps" in guidance
    assert "giữ nguyên mọi dòng" in guidance
