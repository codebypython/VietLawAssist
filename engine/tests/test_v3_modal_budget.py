from decimal import Decimal
import pytest
from research.v3.unified.modal_p18 import allowance, validate_workspace


def test_forbids_web_workspace_and_default_environment():
    for pair in [("kien1152005", "vla-v3-research"), ("vietlawassist-research", "main")]:
        with pytest.raises(ValueError):
            validate_workspace(*pair)
    validate_workspace("vietlawassist-research", "vla-v3-research")


def test_model_budget_stops_before_spending_reserve_or_new_job_threshold():
    assert allowance("0", "1.00") <= 2400
    assert allowance("0.25", "0.75") < allowance("0", "1.00")
    for used, wallet in [("16.808","30"), ("-1","30"), ("0","0.18"), ("0.81", "0.19"), ("NaN", "1")]:
        with pytest.raises(ValueError):
            allowance(used, wallet)
    assert Decimal(allowance("16.80", "30")) * Decimal("0.92") / 3600 < Decimal("4.21")
