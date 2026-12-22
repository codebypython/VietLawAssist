"""Regressions for separate stems using different verified solvers in a single request."""
from engine.tests.test_v31_integrated_parts import body, candidate, dev


def post(candidate, question):
    request = body(question)
    response = candidate.post("/api/v1/chat", json=request)
    assert response.status_code == 200
    payload = response.json()
    assert candidate.post("/api/v1/chat", json=request).json() == payload
    assert "Điều 9999" not in payload["answer"]
    return payload, payload["provenance"]["exam"]["parts"]


def test_partial_share_question_does_not_prevent_independent_35_percent_calculation(candidate):
    payload, rows = post(candidate, dev("estate-unknown-ownership"))
    assert [row["status"] for row in rows] == ["answer", "clarification", "answer"]
    first, uncertain, scenario = rows
    assert first["source"] == scenario["source"] == "symbolic"
    assert uncertain["facts"]["per_heir_formula_exact_vnd"]["coefficient"] == "600000000"
    assert "allocations_exact_vnd" not in uncertain["facts"]
    assert scenario["facts"]["net_estate_exact_vnd"] == "560000000"
    assert list(scenario["facts"]["allocations_exact_vnd"].values()) == ["280000000"] * 2
    assert scenario["as_of_until"] == "2025-12-31"
    assert "BLDS2015_D651" in scenario["source_dates"]["2025-01-01"]
    assert not payload["provenance"]["exam"]["complete"]
    assert payload["provenance"]["verified_parts"]["symbolic_calculation"] != "complete"


def test_mixed_exam_preserves_two_openings_and_two_age_dates(candidate):
    text = "Câu 1. " + dev("estate-two-successions") + "\n\nCâu 2. " + dev("age-two-dates")
    payload, rows = post(candidate, text)
    assert len(rows) == 6
    assert [row["label"] for row in rows] == ["Câu 1.1", "Câu 1.2", "Câu 1.3", "Câu 2a", "Câu 2b", "Câu 2c"]
    assert [row["mode"] for row in rows] == ["CIVIL_INHERIT"] * 3 + ["CRIMINAL_AGE"] * 3
    assert all(row["status"] == "answer" and row["source"] == "symbolic" for row in rows)
    assert rows[2]["facts"]["totals_exact_vnd"] == {"Hạ": "1012500000", "Khoa": "1012500000"}
    assert set(rows[-1]["source_dates"]) == {"2026-02-25", "2026-02-26"}
    for row in rows:
        assert not any(key.startswith("BLHS" if row["mode"] == "CIVIL_INHERIT" else "BLDS")
                       for key in row["source_ids"])
    assert payload["provenance"]["exam"]["complete"]
    assert payload["answer"].count("Bước 5") == 2


def test_partial_will_contingency_keeps_uncertain_funding_out_of_the_final_allocations(candidate):
    payload, rows = post(candidate, dev("estate-partial-gift"))
    assert [row["status"] for row in rows] == ["answer"] * 3
    assert rows[0]["facts"]["lapsed_legacy_exact_vnd"] == "150000000"
    assert rows[1]["facts"]["actual_intestate_mass_exact_vnd"] == "902000000"
    alt = rows[2]["facts"]
    assert alt["actual_intestate_mass_exact_vnd"] == "752000000"
    assert alt["sources_of_supplement"]["status"] == "underdetermined"
    assert alt["allocations_exact_vnd"] is None
    assert set(alt["supplement_exact_vnd"].values()) == {"448000000/9"}
    assert "minh họa" in payload["answer"]
    assert "điểm c khoản 2 Điều 650" in payload["answer"].split("## Ý b")[0]
    assert all(row["as_of"] == "2025-08-20" for row in rows)
    assert "điểm c khoản 2 Điều 650" not in payload["answer"].split("## Ý c")[1]
    assert "điểm a và c khoản 2 Điều 650" not in payload["answer"].split("## Ý c")[1]
