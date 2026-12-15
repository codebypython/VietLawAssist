"""Release planning must distinguish official publication from legal effect."""
from hashlib import sha256
import json

import pytest

from research.v3.unified import legal_refresh

INDEX = "https://congbao.chinhphu.vn/"
DIGEST = "1" * 64
SOURCE = "https://datafiles.chinhphu.vn/cpp/files/vbpq/example.pdf"


def entry(*, instrument="1/SYNTHETIC", amended="sua_doi", **changes):
    return {
        "instrument": instrument,
        "issued_on": "2026-12-10",
        "url": SOURCE,
        "sha256": DIGEST,
        "changes": [{
            "article_id": "BLDS2015_D458",
            "clause": "1",
            "point": "đ",
            "action": amended,
            "effective_from": "2027-01-01",
            "effective_to": None,
            "locator": "Trang 3, Điều 1 khoản 2",
            **changes,
        }],
    }


def snap(day, *entries):
    return {"schema": 1, "index_url": INDEX, "observed_on": day, "entries": list(entries)}


def test_new_publication_splits_scope_by_coordinate_and_effective_date():
    before = snap("2026-12-14")
    after = snap("2026-12-15", entry(), entry(instrument="2/SYNTHETIC", amended="bai_bo",
                                            clause=None, point=None, effective_from="2026-12-14"))
    report = legal_refresh.compare(before, after)
    assert report["ok_to_apply"] is False
    assert report["checked_through_advanced"] is False
    assert [item["event"] for item in report["items"]] == ["new_publication", "new_publication"]
    assert report["items"][0]["changes"][0]["date_state"] == "future"
    assert report["items"][0]["changes"][0]["clause"] == "1"
    assert report["items"][0]["changes"][0]["point"] == "đ"
    assert report["items"][1]["changes"][0]["date_state"] == "effective_date_passed"
    assert report["items"][1]["changes"][0]["action"] == "bai_bo"
    assert all(item["source_sha256"] == DIGEST for item in report["items"])


def test_revised_and_removed_publications_always_need_review():
    first = entry()
    removed = entry(instrument="2/SYNTHETIC")
    retained = entry(instrument="3/SYNTHETIC")
    newer = {**first, "sha256": "2" * 64}
    report = legal_refresh.compare(snap("2026-12-14", first, removed, retained),
                                   snap("2026-12-15", newer, retained))
    assert [item["event"] for item in report["items"]] == ["changed_record", "missing_record"]
    revised, missing = report["items"]
    assert revised["previous_source_sha256"] == DIGEST
    assert revised["source_sha256"] == "2" * 64
    assert missing["source_sha256"] is None
    assert missing["changes"] == []


def test_due_scheduled_suspension_and_end_are_reported_once():
    suspension = entry(amended="dinh_chi", effective_from="2027-01-01", effective_to="2027-02-01")
    out = legal_refresh.compare(snap("2026-12-14", suspension), snap("2027-02-01", suspension))
    event, = out["items"]
    assert event["event"] == "known_boundary"
    assert event["changes"][0]["boundaries_crossed"] == ["2027-01-01", "2027-02-01"]
    assert not legal_refresh.compare(snap("2027-02-01", suspension),
                                     snap("2027-02-02", suspension))["items"]


def test_unmapped_publication_remains_visible_without_speculating_impact():
    new = {**entry(), "changes": []}
    item, = legal_refresh.compare(snap("2026-12-14"), snap("2026-12-15", new))["items"]
    assert item["event"] == "new_publication"
    assert item["mapping_needed"] is True


@pytest.mark.parametrize("invalid", [
    {"url": "https://congbao.chinhphu.vn.invalid/p.pdf"},
    {"url": "https://vbpl.vn@congbao.chinhphu.vn/p.pdf"},
    {"url": "http://vbpl.vn/p.pdf"},
    {"sha256": "other"},
    {"issued_on": "2027-01-01"},
])
def test_rejects_unofficial_or_unverifiable_input_metadata(invalid):
    with pytest.raises(ValueError):
        legal_refresh.compare(snap("2026-12-14"), snap("2026-12-15", {**entry(), **invalid}))


@pytest.mark.parametrize("changed", [
    {"point": "đ", "clause": None},
    {"effective_from": "01/01/2027"},
    {"effective_to": "2026-12-31"},
    {"locator": ""},
    {"action": "doi"},
])
def test_rejects_ambiguous_coordinate_and_dates(changed):
    with pytest.raises(ValueError):
        legal_refresh.compare(snap("2026-12-14"), snap("2026-12-15", entry(**changed)))


def test_compare_rejects_changed_scope_backwards_time_and_duplicates():
    before = snap("2026-12-14")
    for invalid in [
        {**snap("2026-12-15"), "index_url": "https://vbpl.vn/"},
        snap("2026-12-13"),
        snap("2026-12-15", entry(), entry()),
    ]:
        with pytest.raises(ValueError):
            legal_refresh.compare(before, invalid)


def test_cli_pins_inputs_and_refuses_existing_output(tmp_path):
    baseline = tmp_path / "a.json"
    observed = tmp_path / "b.json"
    output = tmp_path / "report.json"
    baseline.write_text(json.dumps(snap("2026-12-14")), encoding="utf-8")
    observed.write_text(json.dumps(snap("2026-12-15", entry())), encoding="utf-8")
    baseline_sha = sha256(baseline.read_bytes()).hexdigest()
    actual = sha256(observed.read_bytes()).hexdigest()
    args = ["--baseline", str(baseline), "--baseline-sha256", baseline_sha,
            "--observed", str(observed), "--output", str(output)]
    with pytest.raises(ValueError, match="SHA256"):
        legal_refresh.main([*args, "--observed-sha256", DIGEST])
    assert not output.exists()
    legal_refresh.main([*args, "--observed-sha256", actual])
    report = json.loads(output.read_bytes())
    assert report["inputs"] == {"baseline_sha256": baseline_sha, "observed_sha256": actual}
    with pytest.raises(FileExistsError):
        legal_refresh.main([*args, "--observed-sha256", actual])
    assert json.loads(output.read_bytes()) == report



def test_measures_retroactive_candidate_without_authorizing_application():
    older = entry(effective_from="2026-06-12")
    report = legal_refresh.compare(snap("2026-12-14"), snap("2026-12-15", older))
    assert report["items"][0]["changes"][0]["before_publication"] is True
    assert report["ok_to_apply"] is False
