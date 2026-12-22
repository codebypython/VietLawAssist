from copy import deepcopy

import pytest

from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from engine.tests.test_v3_representation_branches import estate, heir, render


def _review(draft, reference, anchor):
    return review_draft(mode="CIVIL_INHERIT", question="Hãy chia di sản.", draft=draft,
                        reference=reference, anchor=anchor)


@pytest.fixture
def case():
    return render(estate(heir("Lam"), heir("Tú", (heir("Khuê"), heir("Linh")), dead=True)))


def _rephrase(reference, anchor):
    step = next(step for step in anchor["representation_steps"] if step.startswith("Khuê "))
    clause = "Khuê nhận theo thế vị phần của Tú là 180 đồng trong suất 360 đồng của nhánh."
    return reference.replace(step, clause), clause


def test_review_accepts_the_same_verified_branch_in_different_words(case):
    reference, anchor = case
    draft, _ = _rephrase(reference, anchor)
    assert draft != reference
    assert _review(draft, reference, anchor) is None


@pytest.mark.parametrize(("old", "new"), [
    ("Khuê", "Khuế"),
    ("Khuê", "Linh"),
    ("Tú", "Lam"),
    ("180 đồng", "360 đồng"),
    ("suất 360 đồng", "suất 720 đồng"),
    ("nhận theo thế vị", "không nhận theo thế vị"),
    ("của nhánh.", "của nhánh?"),
    ("của nhánh.", "của nhánh nếu có di chúc."),
])
def test_review_rejects_mutations_of_the_equivalent_branch(case, old, new):
    reference, anchor = case
    draft, clause = _rephrase(reference, anchor)
    assert _review(draft.replace(clause, clause.replace(old, new)), reference, anchor)


def test_review_rejects_an_additional_wrong_relationship(case):
    reference, anchor = case
    draft, _ = _rephrase(reference, anchor)
    assert _review(draft + "\nKhuê là con của Lam.", reference, anchor)


def test_review_requires_the_equivalent_clause_in_step_four(case):
    reference, anchor = case
    draft, clause = _rephrase(reference, anchor)
    assert _review(draft.replace(clause, "") + "\n" + clause, reference, anchor)


def test_review_requires_the_verified_branch_basis_for_a_rephrase(case):
    reference, anchor = case
    draft, _ = _rephrase(reference, anchor)
    incorrect = deepcopy(anchor)
    incorrect["representation_basis"]["represented"][0]["parent"] = "Lam"
    assert _review(draft, reference, incorrect)
