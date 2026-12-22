"""Regression tests for age-only conclusions and their dated offence provisions."""

from datetime import date
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import CriminalAgeInput
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age


def _input(article, clause, maximum):
    return CriminalAgeInput(
        subject_name="Linh",
        offense_name="được giả định",
        offense_article_blhs=article,
        offense_clause_blhs=clause,
        max_penalty_years=maximum,
        age_years=15,
    )


def _document(article, title, text, *, effective="2026-01-01", instrument="100/2015/QH13, 12/2017/QH14",
              **fields):
    return RetrievedDoc(
        doc_id=f"BLHS2015_D{article}", doc_type="article", title=f"Điều {article}. {title}",
        content=text, law_code="BLHS2015", article_number=article, effective_date=effective,
        source_doc=instrument, verification_status="verified_official",
        verification_source="https://datafiles.chinhphu.vn/checked.pdf",
    ).model_copy(update=fields)


def _dated_bracket(*args):
    from VietLawAssist_Cloud_V2.backend.age_penalty_classification import dated_offence_bracket

    return dated_offence_bracket(*args)


_ORIGINAL = _document(
    134, "Tội cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác",
    "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 02 năm đến 06 năm:",
    effective="2018-01-01",
)
_AMENDED = _ORIGINAL.model_copy(update={
    "effective_date": "2026-01-01",
    "source_doc": "100/2015/QH13, 12/2017/QH14, 59/2024/QH15",
})
_FRAUD = _document(
    174, "Tội lừa đảo chiếm đoạt tài sản",
    "4. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 12 năm đến 20 năm "
    "hoặc tù chung thân:",
)


def test_known_article_does_not_present_extracted_sentence_as_offence_name(tmp_path: Path):
    result = solve_criminal_age(_input(174, 4, 30), db_path=tmp_path / "absent.db")
    assert "được giả định" not in result.reasoning_summary
    assert "Điều 174" in result.reasoning_summary
    assert result.liable_for_criminal_responsibility is False


def test_title_and_life_maximum_are_grounded_in_the_checked_clause():
    bracket = _dated_bracket((_FRAUD,), date(2026, 1, 1), 174, 4)
    assert bracket.maximum_label == "tù chung thân"
    assert bracket.resolution.clause_number == 4
    result = solve_criminal_age(_input(174, 4, 30), db_penalty=bracket.resolution)
    assert "Tội lừa đảo chiếm đoạt tài sản" in result.reasoning_summary
    assert "khoản 4 Điều 174" in result.reasoning_summary
    assert "được giả định" not in result.reasoning_summary
    assert "59/2024/QH15" not in " ".join(result.applicable_articles)
    assert result.liable_for_criminal_responsibility is False


@pytest.mark.parametrize(("doc", "event", "has_amendment"), [
    (_ORIGINAL, date(2025, 12, 31), False),
    (_AMENDED, date(2026, 1, 1), True),
])
def test_citation_uses_version_instrument_and_keeps_same_ceiling(doc, event, has_amendment):
    bracket = _dated_bracket((doc,), event, 134, 2)
    assert bracket.maximum_label == "6 năm tù"
    result = solve_criminal_age(_input(134, 2, 6), db_penalty=bracket.resolution)
    offence_basis = next(cite for cite in result.applicable_articles if cite.startswith("Điều 134 "))
    assert ("59/2024/QH15" in offence_basis) is has_amendment
    assert "12/2017/QH14" in offence_basis
    assert result.in_art_12_clause_2_catalog is True
    assert result.liable_for_criminal_responsibility is False


@pytest.mark.parametrize(("docs", "day", "clause"), [
    ((_AMENDED,), date(2025, 12, 31), 2),
    ((_AMENDED,), date(2026, 1, 1), 3),
    ((_AMENDED.model_copy(update={"verification_status": "curated_unverified"}),), date(2026, 1, 1), 2),
    ((_ORIGINAL, _AMENDED), date(2026, 1, 1), 2),
])
def test_no_edition_bound_for_future_missing_unverified_or_conflicting_sources(docs, day, clause):
    assert _dated_bracket(docs, day, 134, clause) is None


@pytest.mark.parametrize(("day", "article", "clause", "evidence", "excerpt", "amendment"), [
    (date(2025, 12, 31), 134, 2, _ORIGINAL, "mức cao nhất của khung là 6 năm tù", False),
    (date(2026, 1, 1), 134, 2, _AMENDED, "mức cao nhất của khung là 6 năm tù", True),
    (date(2026, 4, 22), 174, 4, _FRAUD,
     "Theo khoản 4 Điều 174 BLHS 2015, mức cao nhất của khung là tù chung thân", False),
])
def test_normal_age_reply_uses_the_applicable_clause_and_title(
    tmp_path, day, article, clause, evidence, excerpt, amendment,
):
    from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode

    question = (
        f"An sinh ngày 20/02/2011, ngày {day:%d/%m/%Y} thực hiện hành vi được giả định "
        f"thuộc khoản {clause} Điều {article} BLHS 2015. Xác định điều kiện tuổi chịu trách nhiệm hình sự."
    )
    reply = resolve_symbolic_reply(
        ArchetypeMode.CRIMINAL_AGE, question, db_path=tmp_path / "absent.db",
        evidence=(evidence,), as_of=day,
    )
    assert reply.source == "symbolic"
    assert excerpt.casefold() in reply.answer.casefold()
    assert evidence.title.partition(". ")[2] in reply.answer
    assert ("59/2024/QH15" in reply.answer) is amendment
    assert "được giả định" not in reply.answer
    assert reply.anchor["age_requirement_met"] is False
    assert reply.anchor["criminal_liability_determined"] is False
