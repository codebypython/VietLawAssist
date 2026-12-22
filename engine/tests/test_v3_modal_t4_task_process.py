"""Preemption can replay one Modal input under a new task ID."""
import json
from pathlib import Path
import pytest
from research.v3.unified.modal_t4 import task_process as tp


def meta(number=1):
    return dict(app_id="ap-"+"1"*18, task_id="ta-"+str(number)*18, owner_tag="2"*32,
                job_sha256="3"*64,runner_sha256="4"*64,component_pins={"runner":"5"*64},
                started_unix=101+number)


def test_restart_preserves_origin(tmp_path):
    dest=tmp_path/"records"
    first=meta()
    assert tp.begin(dest,first,100)==(102,None)
    assert tp.begin(dest,meta(2),100)==(102,None)
    assert json.loads((dest/"start.json").read_bytes())==first
    assert len(list((dest/"attempts").glob("*.json")))==2
    with pytest.raises(ValueError):
        tp.begin(dest,meta(2),100)
    assert tp.begin(dest,meta(3),100)==(102,None)
    with pytest.raises(ValueError):
        tp.begin(dest,meta(4),100)


@pytest.mark.parametrize("field,bad", [("app_id","ap-foreign"),("owner_tag","1"*32),
    ("job_sha256","2"*64),("runner_sha256","3"*64),("component_pins",{}),
    ("task_id","../bad"),("started_unix",101)])
def test_foreign_or_invalid_replay(tmp_path,field,bad):
    dest=tmp_path/"retry"
    tp.begin(dest,meta(),100)
    new=meta(2)
    new[field]=bad
    with pytest.raises(ValueError):
        tp.begin(dest,new,100)
    assert len(list((dest/"attempts").glob("*.json")))==1


def test_start_window_only_applies_to_first_task(tmp_path):
    dest=tmp_path/"records"
    later={**meta(2),"started_unix":4000}
    with pytest.raises(ValueError):
        tp.begin(dest,later,100)
    tp.begin(dest,meta(),100)
    assert tp.begin(dest,later,100)==(102,None)


def test_finished_replay_returns_actual_completed_task(tmp_path):
    dest=tmp_path/"records"
    tp.begin(dest,meta(),100)
    result=dict(meta(),success=True,exit_code=0,files={"run-receipt.json":"7"*64},finished_unix=200)
    tp.write_record(dest/"finished.json",result)
    assert tp.begin(dest,{**meta(2),"started_unix":201},100)==(102,result)
    with pytest.raises(ValueError):
        tp.begin(dest,{**meta(3),"app_id":"ap-foreign"},100)


def test_unknown_directory_is_not_adopted(tmp_path):
    (tmp_path/"store").mkdir()
    with pytest.raises(ValueError):
        tp.begin(tmp_path,meta(),100)


def test_receipt_needs_same_replay_components_and_final_task():
    from research.v3.unified.modal_t4 import controller as ctl

    first, final = meta(), meta(2)
    output = dict(final, attempts=[first, final], output_task=final["task_id"], initial_start_unix=102,
                  finished_unix=300, success=True, exit_code=0)
    job = dict(issued_unix=100, deadline_unix=400)
    assert ctl.attempt_prefix(output,job,final["component_pins"]) == final["task_id"]+"/"
    for bad in [dict(output_task=".."),dict(attempts=[first,first]),dict(initial_start_unix=99),
                dict(attempts=[final,first]),dict(attempts=[]),dict(finished_unix=401),
                dict(component_pins={"wrong":"wrong"}),dict(exit_code=1)]:
        with pytest.raises(ValueError):
            ctl.attempt_prefix({**output,**bad},job,final["component_pins"])


def test_runner_output_reconciliation(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import sys
    from research.v3.unified.modal_t4 import checkpoint_mirror

    monkeypatch.setitem(sys.modules,"checkpoint_mirror",checkpoint_mirror)
    def recover(store, dst, job_sha):
        dst.mkdir()
        return 28
    def snapshot(src, store, job_sha, task_id):
        assert src.name=="C3-train" and task_id==meta(2)["task_id"]
        return 56
    monkeypatch.setitem(sys.modules,"restart_store",SimpleNamespace(recover=recover,snapshot=snapshot))
    monkeypatch.setattr(tp.time,"time",lambda:500)
    root=tmp_path/"scratch"
    root.mkdir()
    monkeypatch.setattr(tp.tempfile,"mkdtemp",lambda **kwargs:str(root))
    count=[]
    def launch(args,**kwargs):
        assert args[3].endswith("resume_train.py") and args[-1]=="102"
        assert kwargs["env"]["CUDA_VISIBLE_DEVICES"]=="0" and kwargs["env"]["WORLD_SIZE"]=="1"
        dst=Path(args[args.index("--output")+1])
        dst.mkdir()
        tp.write_record(dst/"run-receipt.json",dict(training=list(range(56))))
        import contextlib
        return contextlib.nullcontext(SimpleNamespace(returncode=0,poll=lambda:0))
    monkeypatch.setattr(tp.subprocess,"Popen",launch)
    volume=SimpleNamespace(commit=lambda:count.append(True))
    job=dict(issued_unix=100,deadline_unix=4000,phase="train",arm="C3",run_id="example")
    tp.begin(tmp_path/meta()["owner_tag"],meta(),100)
    result=tp.execute(job,b"{}",meta(2),volume,path=tmp_path,mount=tmp_path)
    assert result["initial_start_unix"]==102
    assert len(result["attempts"])==2 and len(count)==3
    assert result["files"].keys()=={"run-receipt.json"}


def test_rpc_always_fits_inline(tmp_path):
    from research.v3.unified.modal_t4 import controller as ctl

    response = dict(meta(), files={f"update-{n:06d}.json": "b"*64 for n in range(1,113)})
    response["files"]["run-receipt.json"] = "a"*64
    response.update(exit_code=0, success=True)
    raw = json.dumps(response, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    pointer = tp.pointer(response)
    assert len(raw) > 9000 and len(json.dumps(pointer)) < 1024
    volume = SimpleVolume(response["owner_tag"], raw)
    assert ctl.resolve_pointer(pointer, volume, dict(owner_tag=response["owner_tag"]), response["app_id"]) == response
    for field in ("owner_tag","app_id","task_id","job_sha256","artifact_sha256","finished_sha256"):
        with pytest.raises(ValueError):
            ctl.resolve_pointer(dict(pointer,**{field:"mismatch"}),volume,dict(owner_tag=response["owner_tag"]),response["app_id"])
    with pytest.raises(ValueError):
        ctl.resolve_pointer(pointer,SimpleVolume(response["owner_tag"],raw+b" "),dict(owner_tag=response["owner_tag"]),response["app_id"])


class SimpleVolume:
    def __init__(self,owner,data):
        self.owner,self.data=owner,data

    def read_file(self,name):
        assert name==self.owner+"/finished.json"
        return [self.data[:10],self.data[10:]]
