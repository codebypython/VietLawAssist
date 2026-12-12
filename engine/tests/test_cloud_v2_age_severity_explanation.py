"""Show how the statutory maximum falls within an Article 9 bracket."""
import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    path = tmp_path_factory.mktemp("penalty") / "law.db"
    build_vietlaw_db(path)
    return path


@pytest.mark.parametrize("clause,maximum,point,threshold", [
    (1, 3, "a", "đến 3 năm"),
    (2, 7, "b", "trên 3 năm đến 7 năm"),
    (3, 15, "c", "trên 7 năm đến 15 năm"),
    (4, 20, "d", "trên 15 năm đến 20 năm"),
])
def test_article_9_matches_the_upper_end_of_the_penalty(law, clause, maximum, point, threshold):
    q = f"Người 15 tuổi phạm tội trộm cắp tài sản theo khoản {clause} Điều 173 BLHS. Hãy xét tuổi chịu TNHS."
    reply = resolve_symbolic_reply(ArchetypeMode.CRIMINAL_AGE, q, db_path=law)
    assert reply.source == "symbolic"
    assert f"{maximum} năm tù" in reply.answer
    assert f"điểm {point} khoản 1 Điều 9" in reply.answer
    assert threshold in reply.answer
    assert reply.anchor["age_requirement_met"] is (clause > 2)


def test_multi_bracket_answer_does_not_mix_point_and_year(law):
    q = "Người 15 tuổi phạm tội trộm cắp tài sản, xét khoản 2 và 3 Điều 173 BLHS. Xét tuổi chịu TNHS."
    reply = resolve_symbolic_reply(ArchetypeMode.CRIMINAL_AGE, q, db_path=law)
    assert reply.answer.index("điểm b khoản 1 Điều 9") < reply.answer.index("điểm c khoản 1 Điều 9")
    assert reply.anchor["age_requirement_met"] is None
