"""Exercise Modal's budget guard with no SDK calls."""
from datetime import datetime, timezone
from decimal import Decimal as D
from types import SimpleNamespace
import unittest

from research.v3.unified.modal_t4.budget import check, dollars, rate

APP = "ap-icYlw7GbGvPCoi8yEbkZQ0"
START = datetime(2026, 12, 1, tzinfo=timezone.utc)
END = datetime(2027, 1, 1, tzinfo=timezone.utc)
NOW = int(datetime(2026, 12, 14, 13, 34, tzinfo=timezone.utc).timestamp())
LIMIT = dict(workspace="vietlawassist-research", checked="2026-12-14T16:17:50+07:00",
             credits_remaining_usd="30", verified_total_usage_limit_usd="21.01",
             stop_new_research_at_usd="16.808")
STOPPED = dict(app_id=APP, description="vietlaw-train-t4-pilot", state="stopped", tasks="0")


class BudgetTest(unittest.TestCase):
    def setUp(self):
        self.args = dict(limit=LIMIT, workspace=LIMIT["workspace"],
                         records=[STOPPED], now=NOW, phase="before", purpose="probe",
                         seconds=2700, cpu=D("2"), memory_mib=12288, reserved=D("0"),
                         starting=None, app_id=None, app_name=None)
        self.summary = SimpleNamespace(start=START, end=END, metered_cost=D("2.01919768"),
                                       billed_cost=D("0"), adjustments={"Credits": D("-2.01")})

    def run_check(self, **overrides):
        return check(summary=self.summary, **(self.args | overrides))

    def test_rate_uses_current_unit_prices_and_allocation(self):
        self.assertEqual(rate(D("2"), 12288), D("1.111968"))
        self.assertEqual(rate(D("4"), 16384), D("1.491840"))

    def test_before_reserves_d80_and_margin(self):
        result = self.run_check()
        self.assertEqual(result["status"], "admitted")
        self.assertEqual(result["budget"]["max_job_usd"], "1.083976")
        self.assertEqual(result["budget"]["next_d80_usd"], "2.45")
        self.assertEqual(result["budget"]["conservative_credit_left_usd"], "27.98080232")

    def test_rejects_research_scope_mismatch(self):
        with self.assertRaisesRegex(ValueError, "dedicated research account"):
            self.run_check(workspace="main")

    def test_rejects_overlap_and_malformed_inventory(self):
        with self.assertRaisesRegex(ValueError, "still active"):
            self.run_check(records=[STOPPED | {"tasks": 1}])
        with self.assertRaisesRegex(ValueError, "research app inventory"):
            self.run_check(records=[STOPPED, STOPPED])

    def test_rejects_stale_wallet_credit_shape_and_limit_drift(self):
        with self.assertRaisesRegex(ValueError, "billing period"):
            self.run_check(limit=LIMIT | {"checked": "2026-11-14T16:17:50+07:00"})
        with self.assertRaisesRegex(ValueError, "wallet recorded"):
            self.run_check(limit=LIMIT | {"credits_remaining_usd": "31"})
        self.summary.adjustments = {"Credits": D("0.01")}
        with self.assertRaisesRegex(ValueError, "credit adjustment"):
            self.run_check()

    def test_rejects_pending_invoice_and_new_start_brake(self):
        self.summary.billed_cost = D("0.01")
        with self.assertRaisesRegex(ValueError, "billed amount"):
            self.run_check()
        self.summary.billed_cost = D("0")
        self.summary.metered_cost = D("16.808")
        with self.assertRaisesRegex(ValueError, "stop threshold"):
            self.run_check()

    def test_unmetered_reservation_can_trigger_stop(self):
        self.summary.metered_cost = D("16.80")
        with self.assertRaisesRegex(ValueError, "stop threshold"):
            self.run_check(reserved=D("0.008"))

    def test_rejects_crossing_cap_with_d80_held_back(self):
        self.summary.metered_cost = D("16.00")
        with self.assertRaisesRegex(ValueError, "budget"):
            self.run_check(purpose="train", seconds=9000)

    def test_credit_remaining_uses_larger_of_meter_and_credit_application(self):
        self.summary.adjustments = {"Credits": D("-3.01")}
        result = self.run_check()
        self.assertEqual(result["budget"]["conservative_credit_left_usd"], "26.99")

    def test_require_confirmed_close_and_expected_description(self):
        args = dict(phase="after", seconds=78, app_id=APP, app_name=STOPPED["description"],
                    starting=self.run_check())
        with self.assertRaisesRegex(ValueError, "Expected app"):
            self.run_check(**args, records=[])
        with self.assertRaisesRegex(ValueError, "Expected app"):
            self.run_check(**(args | {"app_name": "wrong"}))
        closed = self.run_check(**args)
        self.assertEqual(closed["status"], "closed")
        self.assertEqual(closed["app"]["tasks"], 0)
        self.assertEqual(closed["app"]["app_id"], APP)

    def test_after_reconciles_meter_lag_and_decline(self):
        before = self.run_check()
        self.summary.metered_cost += D("0.01")
        args = dict(phase="after", seconds=400, app_id=APP, starting=before)
        closed = self.run_check(**args)
        self.assertEqual(closed["status"], "closed")
        self.assertGreater(D(closed["budget"]["unmetered_reserve_usd"]), 0)
        self.summary.metered_cost = D("0.08")
        self.assertEqual(self.run_check(**args)["status"], "review_required")
        self.summary.metered_cost = D("2.03")
        self.summary.billed_cost = D("0.08")
        self.assertEqual(self.run_check(**args)["status"], "review_required")

    def test_does_not_accept_bad_units(self):
        for value in (True, "NaN", "Infinity", "-0.01"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    dollars(value)
        for params in ({"seconds": 0}, {"memory_mib": 127},
                       {"purpose": "probe", "seconds": 2701}, {"cpu": D("0.1")}):
            with self.subTest(params=params):
                with self.assertRaises(ValueError):
                    self.run_check(**params)


if __name__ == "__main__":
    unittest.main()
