"""Guard the QPPL writing instructions."""

from VietLawAssist_Cloud_V2.backend.prompts import _MODE_RUBRICS
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


def test_prompt_maps_conditional_actor_choice_and_exception_to_the_right_sections():
    rubric = _MODE_RUBRICS[ArchetypeMode.QPPL_STRUCTURE]
    for part in ("chủ thể nắm quyền", "người thực hiện thay", "quyền đề nghị",
                 "điều kiện dẫn chiếu", "nghĩa vụ được miễn"):
        assert part in rubric
