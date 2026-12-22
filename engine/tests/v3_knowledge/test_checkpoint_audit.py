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

@pytest.mark.parametrize("ending",[b"",b"\n",b"\r\n"])
def test_single_line_command_record(tmp_path,ending):
    from research.v3.knowledge.checkpoint_audit import command_result
    from research.v3.knowledge.recovery import load_json
    raw=b'{"count":1}'+ending
    out=tmp_path/"run.log"
    out.write_bytes(raw)
    before=digest(out)
    assert command_result(out,before)=={"count":1} and out.read_bytes()==raw
    with pytest.raises(ValueError):
        command_result(out,"0"*64)
    if ending==b"\r\n":
        with pytest.raises(ValueError,match="non-LF"):
            load_json(out)


@pytest.mark.parametrize("body",[
    b'{"a":1}\r',b'{"a":1}\r\r\n',b'{"a":1}\n\n',b'{"a":1}\r\n{"b":2}',b'null',
    b'{"a":1,\r\n"b":2}',b'{"a":1,"a":2}',b'{"a":1e400}',b'{"a":NaN}',b'[]',b'{} garbage'])
def test_malformed_command_record(tmp_path,body):
    from research.v3.knowledge.checkpoint_audit import command_result
    out=tmp_path/"run.log"
    out.write_bytes(body)
    with pytest.raises(ValueError):
        command_result(out,digest(out))


def test_previous_command_integrity():
    from pathlib import Path
    from research.v3.knowledge.checkpoint_audit import command_result,previous_012
    base=Path.home()/".codex/vietlaw-v3"
    assert previous_012(base)==93
    folder=base/"03-knowledge/evidence/academic-012"
    cmd=json.loads((folder/"protocol-final.json").read_text("utf8"))
    result=command_result(folder/"protocol-final.log",cmd["log_sha256"])
    assert result["counts"]["pairs"]==144 and result["checks"]==json.loads(
        (folder/"live.json").read_text("utf8"))["checks"]


@pytest.mark.parametrize("ending",[b"\r\n",b"\n"])
def test_digest_before_console_decoding(tmp_path,ending):
    from research.v3.knowledge.checkpoint_audit import read_console_object
    from research.v3.knowledge.recovery import load_json
    target=tmp_path/"source.log"
    target.write_bytes('{"điều":688}'.encode()+ending)
    pin=digest(target)
    assert read_console_object(target,pin)=={"điều":688}
    if ending==b"\r\n":
        with pytest.raises(ValueError):
            load_json(target)
    target.write_bytes('{"điều":688}'.encode()+(b"\n" if ending==b"\r\n" else b"\r\n"))
    with pytest.raises(ValueError):
        read_console_object(target,pin)


@pytest.mark.parametrize("raw",[b"",b"{}",b"{}\r",b"{}\r\r\n",b"{}\n\n",b"{}\n{}\n",b"{\r}\r\n",
        b"[]\n",b"null\n",b"{}{}\n",b'{"a":1,"a":2}\n',b'{"a":NaN}\n',b'{"a":Infinity}\n',
        b'{"a":1e999}\n',b'{"a":"\xff"}\n'])
def test_console_single_strict_record(tmp_path,raw):
    from research.v3.knowledge.checkpoint_audit import read_console_object
    path=tmp_path/"record.log"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        read_console_object(path,digest(path))


def test_console_exception_does_not_cover_json(tmp_path):
    from research.v3.knowledge.checkpoint_audit import read_console_object
    path=tmp_path/"state.json"
    path.write_bytes(b"{}\r\n")
    with pytest.raises(ValueError):
        read_console_object(path,digest(path))


def test_026_both_fetches_bound():
    from pathlib import Path
    from research.v3.knowledge import checkpoint_audit as audit
    from research.v3.knowledge.recovery import load_json
    root=Path.home()/".codex/vietlaw-v3"
    assert audit.previous_026(root)==89
    packet=load_json(root/"03-knowledge/evidence/checkpoint-026.json")
    first=audit.checked_transition_fetch(root,packet,"online")
    second=audit.checked_transition_fetch(root,packet,"refetch-final")
    for k in ("source_sha256","fragment_sha256"):
        assert first[k]==second[k]
    import copy
    for broken in ("online.log","online.json"):
        altered=copy.deepcopy(packet)
        next(x for x in altered["files"] if x["path"].endswith("/"+broken))["sha256"]="0"*64
        with pytest.raises(ValueError):
            audit.checked_transition_fetch(root,altered,"online")
