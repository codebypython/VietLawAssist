import json
import pytest
from research.v3.knowledge.checkpoint_audit import check_snapshot, history
from research.v3.knowledge.recovery import digest, publish, BASE, PLAN


def test_immutable_checkpoint(tmp_path):
    file = tmp_path / "03-knowledge/proof.json"
    publish(file, {"draft": True})
    item = {"path":"03-knowledge/proof.json","bytes":file.stat().st_size,"sha256":digest(file)}
    snap = tmp_path / "03-knowledge/evidence/checkpoint-002.json"
    publish(snap,dict(owner="03", foundation=BASE, plan=PLAN, head="f"*40,
                      branch="codex/vla-v3-knowledge", files=[item], pre_release=True,
                      no_cloud=True, release_events=0))
    pin = digest(snap)
    assert check_snapshot(tmp_path, snap, pin, "f"*40) == 1
    for wrong in ("9"*64,""):
        with pytest.raises(ValueError):
            check_snapshot(tmp_path, snap, wrong, "f"*40)
    with pytest.raises(ValueError):
        check_snapshot(tmp_path,snap,pin,"e"*40)
    publish(file, {"draft": False},mutable=True)
    with pytest.raises(ValueError):
        check_snapshot(tmp_path,snap,pin,"f"*40)


def test_previous_inventory():
    from pathlib import Path
    assert history(Path.home() / ".codex/vietlaw-v3") > 8

def test_third_inventory():
    from pathlib import Path
    from research.v3.knowledge.checkpoint_audit import previous_003, previous_002
    base = Path.home()/".codex/vietlaw-v3"
    assert previous_002(base) == 206
    assert previous_003(base) == 132


def test_no_missing_receipt(tmp_path):
    from research.v3.knowledge.checkpoint_audit import check_receipts
    with pytest.raises(ValueError,match="receipt inventory"):
        check_receipts(tmp_path,{"tasks":{"K00":{"attempt":"001","receipt_sha256":"1"*64}}})


def test_progress_004():
    from pathlib import Path
    from research.v3.knowledge.audit_report import progress_004
    body=progress_004(Path.home()/".codex/vietlaw-v3/03-knowledge")
    assert "218" in body and "36.856" in body and "0/436" in body
    assert "drafts/leakage-004/REVIEW.html" in body and "20.480" in body
    assert "drafts/review-004/README.md" in body and "ngày sinh" in body
    assert "lookup-004/run.json" in body and "calibration-004/run.json" in body
