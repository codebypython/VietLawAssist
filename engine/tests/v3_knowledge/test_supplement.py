"""Review bridge tests on synthetic blocks and pinned public metadata."""
import copy
import os
from pathlib import Path

import pytest

from research.v3.knowledge import supplement as s
from research.v3.knowledge.checkpoint_audit import previous_006, receipt_epoch
from research.v3.knowledge.official import evidence_hash


def test_split_label_and_utf8():
    lines = ["1. Nhà nước", "đặt quy tắc.", "2.", "Đây là ví dụ.", "3. Kết thúc"]
    stamp = s.clause(lines, "2")
    assert stamp["blocks"] == [3, 4]
    assert stamp["sha256"] == evidence_hash("2. Đây là ví dụ.")
    assert " ".join(lines)[stamp["start_cp"]:stamp["end_cp"]] == "2. Đây là ví dụ."
    assert stamp["article_sha256"] == evidence_hash(" ".join(lines))
    assert stamp["detached_label"]


@pytest.mark.parametrize("lines", [
    [], ["1. nhớ", "3. sau"], ["1. một", "2."], ["1. một", "2.", "3. ba"],
    ["1. một", "2. hai", "2. ba"], ["1. một", "2. hai  "], ["1. một", "2.   hai"],
    ["1. một", "2.", " "], ["1. một", "2. hai", "4. ba"],
])
def test_bad_blocks(lines):
    with pytest.raises(ValueError):
        s.clause(lines, "2")


def test_segment_pins_all_three_pages():
    pages = {10: "Nội dung. Điều 179. Thứ nhất", 11: "Thứ hai.", 12: "Thứ ba. Hết."}
    a = s.section(pages, "Điều 179.", "Hết.")
    assert a["start_page"] == 10 and a["end_page"] == 12
    assert a["sha256"] == evidence_hash("Điều 179. Thứ nhất Thứ hai. Thứ ba.")
    assert len(a["pages"]) == 3
    for bad in ({10: pages[10], 12: pages[12]}, {**pages, 11:"Điều 179."},
                {**pages, 12:""}, {**pages, 12:"Thứ ba."}, {**pages, 12:"Hết. Hết."}):
        with pytest.raises(ValueError):
            s.section(bad, "Điều 179.", "Hết.")


def test_receipt_epochs_are_not_attempt_numbers():
    assert receipt_epoch("K07", "004") == "005"
    assert receipt_epoch("K06", "004") == "005"
    assert receipt_epoch("K02", "004") == "004"
    with pytest.raises(ValueError):
        receipt_epoch("K06", "../outside")


def test_frozen_history_and_inputs():
    owner = Path(os.environ["VLA_K05_HOME"])
    assert previous_006(owner.parent) == 128
    sources = s.inputs(owner)
    assert len(s.additional(sources["routes"])) == 28
    for corrupt in ("extra", "missing", "duplicate", "release"):
        data = copy.deepcopy(sources["routes"])
        values = data["academic_to_k06"][0]["candidates"]
        if corrupt == "duplicate":
            values.append(copy.deepcopy(values[-1]))
        elif corrupt == "missing":
            values.pop()
        elif corrupt == "extra":
            values[-1]["target"] = "ZZ:77"
        else:
            values[-1]["citation_allowed"] = True
        with pytest.raises(ValueError):
            s.additional(data)
