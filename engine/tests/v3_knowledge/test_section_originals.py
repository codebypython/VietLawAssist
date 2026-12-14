"""Unit checks independent of the government site."""
from pathlib import Path
import pytest

from research.v3.knowledge import section_originals as so


def test_digest_replay_normalizes_blocks_and_preserves_order():
    entry=so.map_article("HNGD2014",8,
                         {"lines":["1. Alpha","a) Beta","b) Gamma","2. Zeta"],
                          "location":{"heading_ordinal":4,"paragraph_ordinals":[5,6,7,8]}},
                         [("6.2.2","PENDING_REVIEW")])
    assert [(x["kind"],x["label"]) for x in entry["blocks"]]==[
        ("clause","1"),("point","a"),("point","b"),("clause","2")]
    assert entry["blocks"][-1]["end_cp"]==len("1. Alpha a) Beta b) Gamma 2. Zeta")
    assert not entry["citation_allowed"] and "Alpha" not in str(entry)
    assert not entry["release_eligible"]


@pytest.mark.parametrize("lines,idx",[
    ([],[]),([""],[2]),(["A","B"],[2]),(["A","B"],[3,2]),(["A","B"],[2,2]),
    (["A"],[1]),(["A"],[False]),(["  A"],[2])])
def test_fail_closed(lines,idx):
    with pytest.raises(ValueError):
        so.map_article("BLLD2019",18,dict(lines=lines,location=dict(heading_ordinal=1,
                       paragraph_ordinals=idx)),[("5.2.2","MISSING_VERSION")])


def test_scope_from_pinned_metadata_only():
    scope=so.inventory(Path.home()/".codex/vietlaw-v3/03-knowledge")
    assert len(scope)==66 and len({s for links in scope.values() for s,_ in links})==51
    assert scope["BLLD2019",112]==[("5.3.3","QUARANTINED")]
    assert len({k for k,v in scope.items() if v[0][1]=="MISSING_VERSION"})==35


def test_preserves_gaps_and_detects_overstated_authority():
    from copy import deepcopy
    from research.v3.knowledge.recovery import load_json
    home=Path.home()/".codex/vietlaw-v3/03-knowledge"
    packet=load_json(home/so.ARTIFACT)
    assert so.verify_local(home,packet)["distinct_articles"]==66
    for change in ["locator","order","sha","approval","missing","count","law","link","source"]:
        altered=deepcopy(packet)
        a=altered["articles"][0]
        if change=="locator": a["blocks"][0]["paragraph"]+=1
        elif change=="order": altered["articles"].reverse()
        elif change=="sha": a["body_sha256"]="0"*64
        elif change=="approval": a["citation_allowed"]=True
        elif change=="missing": altered["articles"].pop()
        elif change=="count": altered["counts"]["missing_in_snapshot"]=0
        elif change=="law": a["law"]="OTHER"
        elif change=="link": a["sections"]=[]
        elif change=="source": altered["sources"]["HNGD2014"]["url"]="invalid"
        with pytest.raises(ValueError):
            so.verify_local(home,altered)


def test_history():
    from research.v3.knowledge.checkpoint_audit import previous_020
    assert previous_020(Path.home()/".codex/vietlaw-v3")==88


def test_public_refetch_record_checks_original_command_bytes():
    from research.v3.knowledge.checkpoint_audit import command_result
    from research.v3.knowledge.recovery import load_json,checked_path
    base=Path.home()/".codex/vietlaw-v3"
    home=base/"03-knowledge"
    result=load_json(home/"evidence/originals-021/refetch.json")
    counts=load_json(home/so.ARTIFACT)["counts"]
    assert result["exit"]==0
    assert command_result(checked_path(base,result["log"]),result["log_sha256"])==dict(
        counts,refetched=True)
