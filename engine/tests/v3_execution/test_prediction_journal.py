"""CPU contract tests for the evaluator's metadata-only attempt journal."""
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from research.v3.execution.prediction_journal import Journal, stage, rehearsal


def pin(value):
    return sha256(str(value).encode()).hexdigest()


def make(tmp_path, **updates):
    options = dict(root=tmp_path / "journal", run_pin=pin("design"), ids=[pin("opaque")],
                   arms=("C0", "C1", "C2", "C3", "C4"))
    return Journal(**{**options, **updates})


def layers():
    return {name: stage("answer", pin(name)) for name in ("draft", "checked", "final")}


def test_timeout_and_solver_without_model_are_preserved(tmp_path):
    ledger = make(tmp_path)
    trial = ledger.claim("C3", pin("opaque"))
    trial.finish({name: stage("timeout") for name in layers()})
    make(tmp_path).claim("C4", pin("opaque")).finish({
        "draft": stage("not_generated"), "checked": stage("not_generated"),
        "final": stage("solver", pin("safe artifact"))})
    report = ledger.summary()
    assert report["planned"] == 5 and report["pending"] == 3
    assert report["terminal"] == 2
    assert report["by_arm"]["C3"]["final"] == {"timeout": 1}
    assert report["by_arm"]["C4"]["final"] == {"solver": 1}
    assert report["by_arm"]["C4"]["draft"] == {"not_generated": 1}
    with pytest.raises(ValueError, match="incomplete"):
        ledger.seal()
    with pytest.raises(ValueError, match="already"):
        make(tmp_path).claim("C3", pin("opaque"))
    with pytest.raises(ValueError, match="already"):
        trial.finish(layers())


def test_interruption_keeps_unknown_generation_out_of_automatic_resume(tmp_path):
    make(tmp_path).claim("C0", pin("opaque"))
    restarted = make(tmp_path)
    assert restarted.summary()["uncertain"] == 1
    assert restarted.summary()["pending"] == 4
    with pytest.raises(ValueError, match="already"):
        restarted.claim("C0", pin("opaque"))
    with pytest.raises(ValueError, match="design"):
        make(tmp_path, run_pin=pin("other"))
    with pytest.raises(ValueError, match="design"):
        make(tmp_path, ids=[pin("different")])
    with pytest.raises(ValueError, match="unknown"):
        restarted.claim("C5", pin("opaque"))


def test_concurrent_claim_is_exclusive(tmp_path):
    ledger = make(tmp_path)

    def one(_):
        try:
            ledger.claim("C2", pin("opaque"))
            return 1
        except ValueError as error:
            assert "already" in str(error)
            return 0

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(one, range(4))) == 1


def test_no_prompt_payload_repair_overflow_or_disappearing_layer(tmp_path):
    ledger = make(tmp_path)
    trial = ledger.claim("C0", pin("opaque"))
    with pytest.raises(ValueError):
        trial.finish({**layers(), "prompt": "private"})
    with pytest.raises(ValueError):
        trial.finish({"final": stage("answer", pin("value"))})
    with pytest.raises(ValueError):
        trial.finish({**layers(), "draft": {"status": "answer", "text": "private"}})
    with pytest.raises(ValueError):
        trial.finish(layers(), repairs=1)
    with pytest.raises(ValueError):
        ledger.claim("C2", pin("opaque")).finish(layers(), repairs=2)
    for status, value in [("answer", None), ("timeout", pin(1)), ("unknown", None), ("answer", "private")]:
        with pytest.raises(ValueError):
            stage(status, value)
    for path in (tmp_path / "journal").rglob("*"):
        if path.is_file():
            assert b"private" not in path.read_bytes()


def test_design_rejects_duplicates_and_cross_arm_omission(tmp_path):
    for options in ({"ids": []}, {"ids": [pin(1), pin(1)]}, {"ids": ["private"]},
                    {"arms": ("C0", "C1", "C2", "C4")}, {"arms": ("C0",) * 5}):
        with pytest.raises(ValueError):
            make(tmp_path, **options)


def test_seal_and_tamper_check(tmp_path):
    ledger = make(tmp_path)
    for arm in ("C0", "C1", "C2", "C3", "C4"):
        ledger.claim(arm, pin("opaque")).finish(layers())
    seal = ledger.seal()
    assert len(seal) == 64
    assert make(tmp_path).verify(seal)["terminal"] == 5
    with pytest.raises(ValueError):
        ledger.verify(pin("untrusted"))
    row = next((tmp_path / "journal").glob("*.result.json"))
    data = json.loads(row.read_bytes())
    data["stages"]["final"] = stage("refusal", pin("different"))
    row.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError):
        ledger.verify(seal)


def test_rehearsal_keeps_five_arms_and_two_cohorts_separate(tmp_path):
    report = rehearsal(tmp_path / "diagnostic", 8, 4)
    assert report["synthetic"] and report["model_calls"] == 0
    for cohort, size in (("primary", 8), ("safety", 4)):
        summary = report[cohort]["summary"]
        assert summary["terminal"] == summary["planned"] == 5 * size
        assert summary["uncertain"] == summary["pending"] == 0
        for phases in summary["by_arm"].values():
            for counts in phases.values():
                assert sum(counts.values()) == size
