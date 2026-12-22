"""The next Modal research job needs both completed offline intake and a closed wallet."""

from decimal import Decimal

import pytest

from research.v3.unified import dev_modal_pair as pair


@pytest.fixture()
def closure():
    app = dict(app_id="ap-0123456789ABCDEF", description="vla-train-" + "a"*32, state="stopped", tasks=0)
    budget = dict(billed_cost_usd="0E-8", metered_cost_usd="3.62149999",
                  applied_credits_usd="3.62", outstanding_reservation_usd="0.9234219500000000468986627311",
                  unmetered_reserve_usd="0.27111007", effective_spend_usd="4.816032010000000046898662731",
                  new_start_brake_usd="16.8080", hard_cap_usd="21.01", next_d80_usd="2.45")
    proof = dict(workspace="vietlawassist-research", environment="vla-v3-research", arm="C3",
                 app_id=app["app_id"], owner_tag="a"*32, job_sha256="1"*64, task_id="ta-0123456789ABCDEF",
                 stopped_unix=421, metered_start_usd="2.7", metered_end_usd=budget["metered_cost_usd"],
                 provider_state="stopped", tasks=0, run_receipt_sha256="4"*64)
    after = dict(phase="after", purpose="train", schema="vietlaw-modal-t4-funding/1", status="closed",
                 workspace=proof["workspace"], environment=proof["environment"], observed_unix=421,
                 active_apps=0, review=[], app=app, budget=budget)
    rpc = dict(success=True, exit_code=0, app_id=proof["app_id"], task_id=proof["task_id"],
               owner_tag=proof["owner_tag"], job_sha256=proof["job_sha256"], files={"run-receipt.json": "4"*64})
    return dict(after=after, readback=proof, rpc=rpc, expected_app=app["app_id"])


def test_carry_uses_exact_decimal_and_rounds_up(closure):
    assert pair.closed_reserve(**closure) == Decimal("1.194533")


@pytest.mark.parametrize("part,key,bad", [
    ("after","review",["manual"]), ("after","purpose","probe"), ("after","active_apps",1),
    ("after","status","review_required"), ("after","workspace","public"), ("after","environment","main"),
    ("after","observed_unix",422), ("app","tasks",1), ("app","state","stopping"),
    ("app","description","foreign"), ("app","app_id","ap-foreign"),
    ("rpc","success",False), ("rpc","task_id","ta-unknown"), ("rpc","job_sha256","e"*64),
    ("rpc","files",{}), ("rpc","exit_code",1), ("budget","metered_cost_usd","4.00"),
    ("budget","billed_cost_usd","0.01"), ("budget","unmetered_reserve_usd",None),
    ("budget","outstanding_reservation_usd","-1"), ("budget","next_d80_usd","0"),
    ("budget","hard_cap_usd","30"), ("budget","new_start_brake_usd","21.01"),
    ("budget","unmetered_reserve_usd","NaN"), ("budget","effective_spend_usd","3.62"),
])
def test_ambiguous_or_charged_receipt_cannot_authorize_successor(closure,part,key,bad):
    target = closure["after"][part] if part in ("app", "budget") else closure[part]
    target[key] = bad
    with pytest.raises(ValueError):
        pair.closed_reserve(**closure)


def test_rejects_crossing_even_with_small_metered_balance(closure):
    closure["after"]["budget"].update(outstanding_reservation_usd="14", effective_spend_usd="17.89261006")
    with pytest.raises(ValueError):
        pair.closed_reserve(**closure)


def test_parse_controller_receipts():
    job, readback, result = ("1"*64, "2"*64, "3"*64)
    text = f"Lease 100 200 {job}\nnoise\nReadback {readback} artifact {result}\n"
    assert pair.pins(text) == (job,readback,result)
    for altered in (text + text, text.replace(job,"xx"), text.split("Readback")[0], text.replace(result,"")):
        with pytest.raises(ValueError):
            pair.pins(altered)


def test_require_fresh_pair():
    common = dict(run_id="vla-modal-20261214205641", bundle_sha256="a"*64, source_sha256="b"*64,
                  lock_sha256="c"*64, seed=3407, phase="train", workspace="vietlawassist-research",
                  environment="vla-v3-research")
    a = dict(common,arm="C3",owner_tag="d"*32,issued_unix=100)
    b = dict(common,arm="C4",owner_tag="e"*32,issued_unix=800)
    pair.check_sequence(a,b,stopped_unix=500)
    for key,value in [("arm","C3"),("owner_tag",a["owner_tag"]),("issued_unix",499),("phase","probe"),
                      ("run_id","vla-modal-20261214205642"),("seed",1234),("source_sha256","d"*64)]:
        with pytest.raises(ValueError):
            pair.check_sequence(a,dict(b,**{key:value}),stopped_unix=500)
