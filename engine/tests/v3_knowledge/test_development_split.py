"""Cross-release tests use artificial local dictionaries only."""
from pathlib import Path

import pytest

from research.v3.knowledge import verify_release as vr


def row(n):
    return dict(id=f"q{n}",family_id=f"fam{n}",source_group=f"src{n}",
                question="Mẫu minh họa thứ "+chr(0x4f00+n)+" trong phép kiểm",
                answer="Giải thích riêng "+chr(0x5f00+n))


def setup_dev(tmp_path,monkeypatch):
    base=tmp_path/"releases"
    parent=base/"dev/dev_001"
    parent.mkdir(parents=True)
    root=tmp_path/"drafts/staging/v1/v1_002"
    root.mkdir(parents=True)
    (root/"DEVELOPMENT-REF.json").write_text("{}",encoding="utf8")
    ref=dict(version="DEV",release_id="dev_001",manifest_sha256="a"*64,
             ready_sha256="b"*64,purpose="evaluate_dev")
    dev=vr.Envelope(dict(version="DEV",fixture_sha256="c"*64,release_id="dev_001"),{},
                    "a"*64,"b"*64)
    release=vr.Envelope(dict(version="V1",fixture_sha256="c"*64,dev_digest="a"*64),{},
                        "d"*64,"e"*64)
    original=vr.load_json
    monkeypatch.setattr(vr,"load_json",lambda path:ref if path==root/"DEVELOPMENT-REF.json" else original(path))
    monkeypatch.setattr(vr,"_development_folder",lambda rid:base/"dev"/rid)
    monkeypatch.setattr(vr,"inspect_envelope",lambda path:dev if path==parent else None)
    monkeypatch.setattr(vr,"verify",lambda path,verify_claim:dev if path==parent else None)
    monkeypatch.setattr(vr,"_read_payload",lambda path,env:[row(1)])
    return root,dev,ref,release


@pytest.mark.parametrize("update",[
    {"id":"Q1"},{"family_id":"FAM1"},{"source_group":"Src1"},
    {"question":row(1)["question"]},{"question":"   "+row(1)["question"].upper()+"?"},
    {"answer":row(1)["answer"]},
    {"prompt":row(1)["question"],"rejected":"loại","chosen":"chọn","question":None},
    {"prompt":"khác","rejected":row(1)["answer"],"chosen":"chọn","question":None},
])
def test_overlap_cannot_be_overridden(update):
    copy=dict(row(2),**update)
    if copy["question"] is None:
        del copy["question"],copy["answer"]
    with pytest.raises(ValueError,match="development overlap") as err:
        vr.check_development_split([copy],[row(1)],{},lambda *args:True)
    assert "minh họa" not in str(err.value)


def test_masked_and_multi_statement():
    dev=dict(row(1),question="Nhóm có 123 vật, còn lại 14 vật.")
    for q in ["Nhóm có 350 vật, còn lại 67 vật.","1. Nhóm có 123 vật, còn lại 14 vật.\n2. Xác định điểm chung."]:
        with pytest.raises(ValueError,match="development overlap"):
            vr.check_development_split([dict(row(2),question=q)],[dev],{},lambda *args:True)


def test_near_requires_bound_decision():
    dev=dict(row(1),question="tim xanh đỏ tím vàng cam chàm đen trắng nâu một hai ba bốn năm")
    q=dev["question"]+" sáu bảy tám chín"
    candidate=dict(row(2),question=q)
    calls=[]
    def resolver(action,meta):
        calls.append((action,meta))
        return True
    claim={"manifest_sha256":"a"*64,"dev_manifest_sha256":"b"*64}
    vr.check_development_split([candidate],[dev],claim,resolver)
    assert len(calls)==1 and calls[0][0]=="development_overlap_review"
    assert all(calls[0][1][k]==v for k,v in claim.items())
    assert q not in repr(calls) and len(calls[0][1]["pair_sha256"])==64
    for invalid in [None,1,[],False]:
        with pytest.raises(ValueError,match="development comparison"):
            vr.check_development_split([candidate],[dev],claim,lambda *a:invalid)


def test_ref_binding(tmp_path,monkeypatch):
    root,dev,ref,release=setup_dev(tmp_path,monkeypatch)
    binding=dict(release_id="v1_002",manifest_sha256="d"*64)
    result=vr.verify_development(root,release,[row(2)],binding,lambda *args:True)
    assert result==dev and binding["dev_manifest_sha256"]=="a"*64 and binding["dev_ready_sha256"]=="b"*64


@pytest.mark.parametrize("field",["ready_sha256","manifest_sha256","purpose","version","fixture"])
def test_wrong_dev_reference_fails(tmp_path,monkeypatch,field):
    root,dev,ref,release=setup_dev(tmp_path,monkeypatch)
    if field=="fixture":
        dev.manifest["fixture_sha256"]="f"*64
    else:
        ref[field]="0"*64
    with pytest.raises(ValueError):
        vr.verify_development(root,release,[row(2)],{},lambda *args:True)


def test_incomplete_or_changed_dev_fails(tmp_path,monkeypatch):
    root,dev,ref,release=setup_dev(tmp_path,monkeypatch)
    monkeypatch.setattr(vr,"inspect_envelope",lambda _:None)
    with pytest.raises(ValueError):
        vr.verify_development(root,release,[row(2)],{},lambda *args:True)


def test_staging_reference_always_resolves_to_canonical_dev():
    home=Path.home()/".codex/vietlaw-v3/03-knowledge"
    assert vr._development_folder("dev_003")==home/"releases/dev/dev_003"
    for attack in ["../dev_003","dev_003\n","dev_000","v1_003",r"dev_003\file"]:
        with pytest.raises(ValueError):
            vr._development_folder(attack)
