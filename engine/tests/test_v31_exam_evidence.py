"""Do not endorse every passage just because an exam retrieved it."""
from engine.tests.test_v3_chat import body, db, server, GOOD_DRAFT, QUESTION
from engine.tests.test_v31_integrated_parts import candidate, submit


def test_mixed_exam_reports_only_verified_evidence_and_differentiates_model_work(server):
    client, worker = server
    worker.drafts = [GOOD_DRAFT, "Sai. Điều 9999", "Sai. Điều 9999"]
    query = f"Câu 1. {QUESTION}\nCâu 2. A 13 tuổi thực hiện tội giết người. A có phải chịu TNHS không?"
    reply = client.post("/api/v1/chat", json=body(query)).json()
    prov = reply["provenance"]
    assert prov["exam"]["parts"][0]["status"] == "answer"
    expected = {key for row in prov["exam"]["parts"] if row["status"] == "answer"
                for key in row["verified_parts"].get("source_ids", [])}
    assert expected and set(prov["verified_parts"]["source_ids"]) == expected
    assert prov["verified_parts"]["symbolic_calculation"] != "complete"
    assert prov["exam"]["model_authored_labels"] == ["Câu 1"]
    assert not prov["model_authored"]


def test_two_date_exam_binds_verified_rows_to_their_sources(candidate):
    reply, parts = submit(candidate, "age-two-dates")
    prov = reply["provenance"]
    assert set(prov["verified_parts"]["source_ids"]) >= {"BLHS2015_D9", "BLHS2015_D12", "BLHS2015_D134"}
    for row in parts:
        assert sorted(row["source_ids"]) == sorted(row["verified_parts"]["source_ids"])


def test_not_every_procedural_step_resolves_the_unknown_penalty(candidate):
    reply, parts = submit(candidate, "age-unknown-clause")
    assert [p["status"] for p in parts] == ["answer", "clarification", "answer"]
    assert "?" in reply["answer"].split("## Ý 2")[1].split("## Ý 3")[0]


def test_missing_penalty_appendix_differs_from_a_request_to_list_gaps(candidate):
    reply, parts = submit(candidate, "rule-borrowed-penalty")
    assert [p["status"] for p in parts] == ["answer", "answer", "clarification"]
    assert "Giả định về chủ thể — “việc thông báo" not in reply["answer"]
    assert "Phụ lục B" in reply["answer"].split("## Ý c")[1]
    assert not reply["provenance"]["exam"]["complete"]
    assert submit(candidate, "rule-hidden-regulation")[1][-1]["status"] == "answer"
