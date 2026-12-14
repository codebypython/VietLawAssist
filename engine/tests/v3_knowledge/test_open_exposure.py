"""Only public development probes and synthetic claims. No evaluation material."""
import hashlib
from pathlib import Path
import runpy
import unicodedata

import pytest

from research.v3.knowledge.chat_check import PROMPT
from research.v3.knowledge.row_checks import validate_rows


fixture=runpy.run_path(str(Path(__file__).with_name("test_row_checks.py")))
trial,trust=fixture["trial"],fixture["trust"]


def check(rows,version="V1",resolver=trust):
    return validate_rows(rows,version,verify_claim=resolver,release=False)


def codes(report,index=0):
    return {issue.code for issue in report.issues if issue.index==index}


@pytest.mark.parametrize("split,version",[("development","DEV"),("train","V1"),
                                            ("validation","V2"),("train","V3")])
def test_open_question_rejected_even_with_stub_receipts(split,version):
    row=dict(trial(),question=PROMPT,split=split)
    result=check([row],version)
    assert "OPEN_PROBE_COPY" in codes(result)
    assert PROMPT not in repr(result) and not result.ok


@pytest.mark.parametrize("text",[
    "NHÀ NƯỚC CHỈ CÓ TÍNH GIAI CẤP!",
    "Nhà\u200b nước chỉ có tính giai cấp.",
    "1. Nhà nước chỉ có tính giai cấp.\n2. Mệnh đề riêng khác.",
    "Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội.",
    "Hãy cho biết nhận định sau đúng hay sai? Nhà nước chỉ có tính giai cấp.",
    "Chỉ cần có lỗi thì đã là vi phạm pháp luật. Đúng hay sai?",
])
def test_parts_and_wrappers_cannot_be_reused(text):
    assert "OPEN_PROBE_COPY" in codes(check([dict(trial(),question=text)]))


def test_preference_and_answers_are_checked():
    from research.v3.knowledge.open_exposure import load_registry
    ref=load_registry()
    std=trial()
    row=dict(id="pref1", family_id="family-1", prompt=PROMPT, chosen="Đúng",
             rejected="Sai", prompt_sha256=hashlib.sha256(PROMPT.encode()).hexdigest(), chosen_id="ca",
             rejected_id="cb", error_type="synthetic", rights=std["rights"], review=std["review"],
             split="train", task="TRUE_FALSE")
    assert "OPEN_PROBE_COPY" in codes(check([row],"DPO"))
    assert "OPEN_PROBE_COPY" in ref.flags(dict(std,answer=PROMPT))
    assert "OPEN_PROBE_COPY" in ref.flags(dict(row,prompt="Ví dụ khác",rejected=PROMPT))
    assert "OPEN_PROBE_COPY" in ref.flags(dict(std,facts=[PROMPT]))
    assert "OPEN_PROBE_COPY" in ref.flags(dict(std,question=unicodedata.normalize("NFD",PROMPT)))


def test_number_mask_review_binds_the_registry_and_question():
    from research.v3.knowledge.open_exposure import load_registry
    from research.v3.knowledge.intake import review_digest
    row=dict(trial(),question="Người đủ 28 tuổi luôn có năng lực hành vi dân sự đầy đủ. Đúng/sai? Giải thích.")
    got=[]
    def adapter(kind,claim):
        if kind=="open_probe_review":
            got.append(claim)
            return False
        return trust(kind,claim)
    r=check([row],resolver=adapter)
    assert "OPEN_PROBE_REVIEW" in codes(r)
    assert len(got)==1 and got[0]["row_sha256"]==review_digest(row)
    assert got[0]["registry_sha256"]==load_registry().identity
    assert row["question"] not in repr(got)
    assert not check([row]).issues


def test_suspect_component_is_held_but_not_unrelated_data():
    rows=[dict(trial(),question=PROMPT),dict(trial(2),family_id="FAMILY-1"),
          dict(trial(3),source_group="ORIGIN-2"),trial(4)]
    report=check(rows)
    assert "OPEN_PROBE_COPY" in codes(report)
    for i in [1,2]:
        assert "OPEN_PROBE_COMPONENT" in codes(report,i)
    assert "OPEN_PROBE_COMPONENT" not in codes(report,3)


def test_no_content_logged_or_promotion_on_incomplete_registry(monkeypatch):
    from research.v3.knowledge import open_exposure
    def missing():
        raise ValueError("must not be logged")
    monkeypatch.setattr(open_exposure,"load_registry",missing)
    r=check([trial()])
    assert "OPEN_PROBE_REGISTRY" in codes(r,None) and "must not" not in repr(r)


def test_registry_rejects_source_drift_and_data_is_inert(tmp_path):
    from research.v3.knowledge.open_exposure import read_pinned, literals
    file=tmp_path/"open_variants.py"
    file.write_bytes(b"QUESTIONS=['test']\n")
    digest=hashlib.sha256(file.read_bytes()).hexdigest()
    assert read_pinned(tmp_path,file.name,digest)==file.read_bytes()
    file.write_bytes(b"QUESTIONS=[open('sensitive')]\n")
    with pytest.raises(ValueError):
        read_pinned(tmp_path,file.name,digest)
    with pytest.raises(ValueError):
        literals(file.read_bytes(),"QUESTIONS")


def test_evidence_complete_and_no_release_claim():
    from research.v3.knowledge.open_exposure import load_registry, diagnostic
    registry=load_registry()
    report=diagnostic()
    historical=diagnostic(version=1)
    assert historical["application_replays"]==163 and historical["copies_caught"]==163
    assert historical["registry_sha256"]!=registry.identity
    old=diagnostic(version=2)
    assert old["application_replays"]==210 and old["copies_caught"]==210
    previous=diagnostic(version=3)
    assert previous["application_replays"]==279 and previous["copies_caught"]==279
    assert previous["registry_sha256"]!=registry.identity
    fourth=diagnostic(version=4)
    assert fourth["application_replays"]==285 and fourth["copies_caught"]==285
    fifth=diagnostic(version=5)
    assert fifth["application_replays"]==322 and fifth["copies_caught"]==322
    sixth=diagnostic(version=6)
    assert sixth["application_replays"]==359 and sixth["copies_caught"]==359
    seventh=diagnostic(version=7)
    assert seventh["application_replays"]==438 and seventh["copies_caught"]==438
    assert report["application_replays"]==495 and report["copies_caught"]==495
    assert report["registrations"]==272 and report["sealed_access"] is False
    assert report["registry_sha256"]==registry.identity and not report["release_eligible"]
    assert report["human_reviews"]==0 and report["approved_rows"]==0
    assert PROMPT not in repr(registry) and PROMPT not in repr(report)
    assert not registry.flags(trial())


def test_history():
    from research.v3.knowledge.checkpoint_audit import previous_019
    assert previous_019(Path.home()/".codex/vietlaw-v3")==95
