"""Verify a supplied checkpoint SHA against a live, pre-release owner-03 worktree."""
import argparse
import json
from pathlib import Path
from .recovery import (BASE, PLAN, checked_path, check_files, digest,
                       load_json, require, verify, no_links)

FIRST = "280eb89b6bc2a79ba3fe1aa1383074eae1dde02e821ace4ce6aa10aaf62fafad"


def check_snapshot(base, snap, pin, head):
    no_links(snap)
    require(digest(snap) == pin, "wrong checkpoint pin")
    obj = load_json(snap)
    require(obj["owner"] == "03" and obj["foundation"] == BASE and obj["plan"] == PLAN
            and obj["head"] == head and obj["branch"] == "codex/vla-v3-knowledge"
            and obj["files"] and obj["no_cloud"] is True and obj["pre_release"] is True
            and obj["release_events"] == 0, "checkpoint mismatch")
    check_files(base, obj["files"])
    require(digest(snap) == pin, "changed checkpoint")
    return len(obj["files"])


def history(base):
    older = base / "03-knowledge/evidence/history/001"
    first = checked_path(older, "checkpoint.json")
    require(digest(first) == FIRST == digest(checked_path(
        base, "03-knowledge/evidence/checkpoint-001.json")), "checkpoint 001 mismatch")
    original = load_json(first)["files"]
    require(all(r["path"].startswith("03-knowledge/") for r in original), "history path")
    check_files(older, [dict(r, path=r["path"].split("/", 1)[1]) for r in original])
    return len(original)


SECOND = "4fe152bcd9bc02fccc23b1c8adf79e60152c898adca4de1614bf39be9bd9e7cc"


THIRD = "eb4d5c865e3b7e0b241c9fb70b91a7dad915e82520e5bb350e3eb6883beb54f0"


FOURTH = "1e7bb0a1ba6e106122075e556a0e7f55b04c685885f778d09a432df68fa5d232"


FIFTH = "25281bc862f5d69bb30b06111d61f00892b5ab05e6948f201b2ef87d92e50ef8"


SIXTH = "2041f44d40f745e7541bee564851cf37c213a6bdeeb35d17caf3e835e7bb4d30"


SEVENTH = "4893f56c6cd198600d60dbd344e63cec66131caf6eedb2202c177c618a117051"


EIGHTH = "878f47775caa80269561208380a73f282480552681351cf7b30b80407a8798e5"


NINTH = "1268bc469d729be3c1953523d6d1153847d16c74ddb68e23828519c114fa63d9"


TENTH = "fdafecc2119fac65e0d2208f563eab6d2344ae627709af8a3c2f5b9b777daec6"


ELEVENTH = "3f85509d50eaf7aed6d0ad50587817026d8534fcae8f705aeb620a8d5a4c7522"


TWELFTH = "553c1565639c79e2563d04585dee4a0f04ee23afbc8ef7bbc06b907cbe2273f0"


THIRTEENTH = "34ce5018e53cd1dd5acfec237b163bed84adf4f99d6134872f5e00918097163d"


FOURTEENTH = "8b8f894d6a462b1adccc762340903ef91aaeae261692c3f2aa01a2d743af00b5"


FIFTEENTH = "6c1af48f986892ee8d4c6d72e97dc6980c23704172c579686b090480e83c500c"


SIXTEENTH = "5c9f799865b61109a8a381faa00f8d331d3691bd0092e26e9202b99b4b5d5d38"


SEVENTEENTH = "8d4b20aa8ff99a7dae23e79bdd6f14c74b37680492e0a610d0bbad86d7c1f4db"


EIGHTEENTH = "7377a21ab89ae8161793a54d550ad24f0ff3e7470c778d54680fd25b81bc0571"


NINETEENTH = "fb23b915dcd583b14167464956fb5fe32bb76bdfc9bb3551cffabf1971815aab"


TWENTIETH = "1271c4c5e3db47c2292dda326f8c5c1702061ef81e51401647fef592dd8ad9f5"


TWENTY_FIRST = "5329522996fe970b8c03e77b87df7cdee239340eeffca5550cdc7304640b2e0d"


TWENTY_SECOND = "1c8a4f03f373e0304fb3b427c47d40214c575569ca46e6e27751ba44b43c0880"


TWENTY_THIRD = "66cf751039b2ecf69b9609c278e7659a343ccc0d6cc9f2149110e80f922b853a"


TWENTY_FOURTH = "c8ff0009a9d4824a56ba0b989bc965bac37504084fc9526a04b9463bcc8a1f9c"


TWENTY_FIFTH = "9831bf82e12e83db8f1ea7cf82b19e0db92ee2a490dbfb93fa18eda2d3451050"


TWENTY_SIXTH = "afe3932ec81ec9d7f19266ede0edd75ba8cb744e9d2dd4664061f82c3e5a147d"


TWENTY_SEVENTH = "c08dc738f086aa1130c273ac5660743604b1564419eb438b5f162262253da127"


TWENTY_EIGHTH = "0d883e5614a7d8727b07268791c23097d5cf0db6f5d676955968fd572bccde12"


TWENTY_NINTH = "df1335427e76aa667338883c84f2fcc820fa06da60ca0c7a1e4745c8477c765c"


def previous_029(base):
    return _previous(base, "029", TWENTY_NINTH)


def check_scope(base, packet, state):
    from . import open_exposure, scope_web, course_inheritance
    owner = base / "03-knowledge"
    app = state["local_app"]
    prefix = "03-knowledge/evidence/scope-030/"
    names = dict(live="live.json", exposed="exposed.json", registry="registry-final.json",
                 guide="NOTES.md", baseline="baseline.json", source="article-653.json",
                 frontend="web/frontend.json", queue="queue.json", a="A.json", b="B.json")
    for key, filename in names.items():
        name = ("03-knowledge/drafts/scope-030/" if key in ("queue", "a", "b") else prefix) + filename
        ref = packet[key]
        require(ref == state["check_030"][key] and ref in packet["files"] and ref["path"] == name
                and digest(checked_path(base, name)) == ref["sha256"], "030 reference mismatch")
    def read(key):
        return load_json(checked_path(base, packet[key]["path"]))
    source = read("source")
    require(source["body_sha256"] == course_inheritance.PINS[653] and source["pdf_page"] == 69
            and not source["human_verified"] and not source["ocr_use"], "030 source")
    ui = read("frontend")
    require(scope_web.runtime(owner) == owner / "runtime-030/dist"
            and ui["fingerprint"] == scope_web.DIST_PIN, "030 client")
    check_files(base, ui["files"])
    reg = read("registry")
    require(reg == open_exposure.diagnostic(version=8) and reg["copies_caught"] == 495
            and not reg["approved_rows"], "030 diagnostic")
    live, run = read("live"), read("exposed")
    require(all(live[k] == v for k, v in run.items()) and len(run["prior"]) == 438
            and len(run["checks"]) == 57 and read("baseline")["checks"] == run["before"]
            and not any(run[k] for k in ("llm", "human_verified", "release_eligible", "train", "official_metric"))
            and live["head"] == packet["head"] == app["head"] and app["frontend"] == packet["frontend"]
            and app["ui"] == packet["live"] and len(live["edge"]) >= 6
            and all(s["persisted"] and s["screen"] in packet["files"] for s in live["edge"]), "030 live")
    prior = load_json(checked_path(owner, "evidence/labor-history-029/exposed.json"))
    require([i for i, (x, y) in enumerate(zip(prior["prior"] + prior["checks"], run["prior"], strict=True))
             if x["answer_sha256"] != y["answer_sha256"]] == run["prior_changes"] == [27,338,359],
            "030 regression delta")
    require(all(r["status"] == 200 and not r["llm"] for r in run["prior"] + run["checks"])
            and run["checks"][0]["refs"] == ["TH_CH01_SEC02_STATE_NATURE"]
            and run["checks"][29]["refs"] == ["BLDS2015_D653"], "030 citation checks")
    queue = read("queue")
    require(queue["received"] == 0 and not queue["human_verified"] and len(queue["items"]) == 57,
            "030 review scope")
    for slot in ("a", "b"):
        sheet = read(slot)
        require(sheet["slot"] == slot.upper() and sheet["queue_sha256"] == packet["queue"]["sha256"]
                and sheet["reviewer"] is None and len(sheet["items"]) == len(queue["items"])
                and all(r["id"] == q["id"] and all(v is None for k,v in r.items() if k != "id")
                        for r,q in zip(sheet["items"],queue["items"])), "030 blank review")


def previous_028(base):
    return _previous(base, "028", TWENTY_EIGHTH)


def check_labor_history(base, packet, state):
    from . import labor_amendment as la, labor_web, labor_history as lh, open_exposure
    owner=base/"03-knowledge"
    app=state["local_app"]
    prefix="03-knowledge/evidence/labor-history-029/"
    folder="03-knowledge/drafts/labor-history-029/"
    paths=dict(live="live.json",source="original.json",changes="changes.json",first="fetch-laws-1.json",
               second="fetch-laws-2.json",matrix="matrix.json",fetches="fetches.json",baseline="baseline.json",
               registry="registry.json",guide="NOTES.md",exposed="exposed.json",frontend="web/frontend.json")
    files={k:prefix+v for k,v in paths.items()}
    files.update({k:folder+v for k,v in dict(queue="queue.json",a="A.json",b="B.json",
                                              review="REVIEW.html").items()})
    for name,rel in files.items():
        row=packet[name]
        require(row==state["check_029"][name] and row in packet["files"] and row["path"]==rel
                and digest(checked_path(base,rel))==row["sha256"],"029 changed "+name)
    def read29(key):
        return load_json(checked_path(base,files[key]))
    amendment=la.check(owner)
    require(lh.verified(owner) and lh.matrix()==read29("matrix") and amendment==read29("changes")
            and labor_web.runtime(owner)==owner/"runtime-029/dist","029 source scope")
    check_files(base,read29("frontend")["files"])
    official=read29("source")
    captures=read29("fetches")
    require(len(official["articles"])==21 and len(official["units"])==142 and len(captures)==2
            and all(r["metadata_sha256"]==lh.SNAPSHOT_SHA256 and
                    r["fragment_sha256"]==official["fragment_sha256"] for r in captures)
            and read29("first")["pin"]==read29("second")["pin"]==la.PIN
            and read29("first")["end"]<=read29("second")["start"],"029 replay")
    queue=read29("queue")
    require(not any(queue["permissions"].values()) and queue["received"]==0 and len(queue["items"])==142
            and [r["key"] for r in queue["items"]]==[r["key"] for r in official["units"]]
            and queue["source"]==lh.SNAPSHOT_SHA256 and queue["amendment"]==la.PIN,"029 queue")
    for k in ("a","b"):
        sheet=read29(k)
        require(sheet["reviewer"] is None and sheet["slot"]==k.upper()
                and sheet["queue_sha256"]==packet["queue"]["sha256"]
                and len(sheet["items"])==142 and all(
                    x["key"]==unit["key"] and x["sha256"]==unit["sha256"] and len(x)==14
                    and all(v is None for f,v in x.items() if f not in ("key","sha256"))
                    for x,unit in zip(sheet["items"],official["units"])),"029 blank review forms")
    reg=read29("registry")
    require(reg==open_exposure.diagnostic(version=7) and reg["application_replays"]==reg["copies_caught"]==438
            and not reg["approved_rows"],"029 exclusions")
    live=read29("live")
    first=read29("exposed")
    earlier=load_json(owner/"evidence/holidays-028/live.json")
    baseline=read29("baseline")["checks"]
    require(live["head"]==packet["head"]==app["head"] and packet["live"]==app["ui"]
            and packet["frontend"]==live["frontend"]==app["frontend"]
            and live["runtime"]==app["runtime"] and not any(live[k] for k in
             ("human_verified","llm","official_metric","train","release_eligible"))
            and live["before"]==first["before"]==baseline and sum(r["status"]==503 for r in baseline)==20,
            "029 application revision")
    keys=("input_sha256","answer_sha256","refs","labels","outcome","originals")
    for section,n in (("prior",359),("checks",79)):
        require(len(live[section])==len(first[section])==n and all(
            r["status"]==200 and not r["llm"] and all(r[k]==s[k] for k in (*keys,"source_hashes"))
            for r,s in zip(live[section],first[section])),"029 replay")
    require(all(all(r[k]==s[k] for k in keys) for r,s in zip(live["prior"],earlier["prior"]+earlier["checks"]))
            and len(live["edge"])>=6 and {390,1350}<={r["width"] for r in live["edge"]}
            and all(r["persisted"] and not r["llm"] and r["screen"] in packet["files"]
                    for r in live["edge"]),"029 browser evidence")
    check_files(base,[r["screen"] for r in live["edge"]])


def previous_027(base):
    return _previous(base, "027", TWENTY_SEVENTH)


def previous_026(base):
    return _previous(base, "026", TWENTY_SIXTH)


def previous_025(base):
    return _previous(base, "025", TWENTY_FIFTH)


def previous_024(base):
    return _previous(base, "024", TWENTY_FOURTH)


def previous_023(base):
    return _previous(base, "023", TWENTY_THIRD)


def previous_022(base):
    return _previous(base, "022", TWENTY_SECOND)


def previous_021(base):
    return _previous(base, "021", TWENTY_FIRST)


def previous_020(base):
    return _previous(base, "020", TWENTIETH)


def previous_019(base):
    return _previous(base, "019", NINETEENTH)


def previous_018(base):
    return _previous(base, "018", EIGHTEENTH)


def previous_017(base):
    return _previous(base, "017", SEVENTEENTH)


def previous_016(base):
    return _previous(base, "016", SIXTEENTH)


def previous_015(base):
    return _previous(base, "015", FIFTEENTH)


def previous_014(base):
    return _previous(base, "014", FOURTEENTH)


def previous_013(base):
    return _previous(base, "013", THIRTEENTH)


def previous_012(base):
    return _previous(base, "012", TWELFTH)


def command_result(path, expected):
    """Parse one process stdout record, hashing original bytes including the OS terminator."""
    from hashlib import sha256
    from .recovery import finite, no_links, unique

    no_links(path)
    raw=path.read_bytes()
    require(sha256(raw).hexdigest()==expected,"command output digest")
    line=raw.removesuffix(b"\r\n") if raw.endswith(b"\r\n") else raw.removesuffix(b"\n")
    require(b"\n" not in line and b"\r" not in line,"not a single command record")
    result=json.loads(line.decode("utf8"),object_pairs_hook=unique,parse_float=finite,
                      parse_constant=lambda _: require(False,"nonfinite number"))
    require(type(result) is dict,"command output must be an object")
    return result


def previous_011(base):
    return _previous(base, "011", ELEVENTH)


def previous_010(base):
    return _previous(base, "010", TENTH)


def previous_009(base):
    return _previous(base, "009", NINTH)


def previous_008(base):
    return _previous(base, "008", EIGHTH)


def previous_007(base):
    return _previous(base, "007", SEVENTH)


def previous_006(base):
    return _previous(base, "006", SIXTH)


def receipt_epoch(task, attempt):
    if task=="K06" and attempt=="007":
        return "017"
    if task == "K06" and attempt == "006":
        return "010"
    # K06/004 and K07/004 were first sealed in checkpoint 005.
    require(attempt in {"001", "002", "003", "004", "005"}, "unregistered historical attempt")
    if task in {"K06", "K07"} and attempt == "004":
        return "005"
    if task in {"K06", "K07"} and attempt == "005":
        return "007"
    return attempt


def previous_005(base):
    return _previous(base, "005", FIFTH)


def previous_004(base):
    return _previous(base, "004", FOURTH)


def previous_002(base):
    return _previous(base, "002", SECOND)


def previous_003(base):
    return _previous(base, "003", THIRD)


def _previous(base, number, expected):
    older = base / "03-knowledge/evidence/history" / number
    pin = checked_path(older, "checkpoint.json")
    require(digest(pin) == expected == digest(checked_path(
        base, f"03-knowledge/evidence/checkpoint-{number}.json")), "history checkpoint changed")
    plan = load_json(checked_path(base, "02-planning/OWNERSHIP.json"))
    mutable = {"03-knowledge/" + f for f in [
        *plan["owners"]["03"]["progress"], "REPORT.html", "evidence/current-suite.json"]}
    entries = load_json(pin)["files"]
    require(mutable.issubset({row["path"] for row in entries}), "missing mutable record")
    check_files(base, [row for row in entries if row["path"] not in mutable])
    check_files(older, [dict(row, path=row["path"].split("/",1)[1]) for row in entries
                        if row["path"] in mutable])
    return len(entries)


def check_receipts(base, state):
    files = list((base / "coordination/03").glob("*/*/receipt.json"))
    required = {(key,item["attempt"]) for key,item in state["tasks"].items()
                if item.get("receipt_sha256")}
    require(required <= {(p.parent.parent.name,p.parent.name) for p in files}, "receipt inventory")
    entries = []
    for path in files:
        r = load_json(path)
        require(path.parent.name == r["attempt"] and path.parent.parent.name == r["id"]
                and r["owner"] == "03" and r["plan_manifest_sha256"] == PLAN, "receipt mismatch")
        item = state["tasks"][r["id"]]
        if r["attempt"] == item.get("attempt"):
            require(item["receipt_sha256"] == digest(path), "latest receipt changed")
        else:
            epoch = receipt_epoch(r["id"], r["attempt"])
            old = load_json(checked_path(base,
                f"03-knowledge/evidence/history/{epoch}/STATE.json"))
            require(old["tasks"][r["id"]]["attempt"] == r["attempt"]
                    and old["tasks"][r["id"]]["receipt_sha256"] == digest(path), "unknown receipt")
        for part in ("inputs", "outputs"):
            check_files(base, [f for f in r[part] if not f["path"].startswith("git/")])
        for cmd in r["commands"]:
            require(digest(checked_path(base, cmd["log"])) == cmd["log_sha256"], "log changed")
        entries.append(path)
    return entries


def read_console_object(path,pin):
    """Only a pinned one-line CLI log may end in Windows CRLF. Hash the original bytes."""
    from hashlib import sha256
    from .recovery import unique, finite
    no_links(path)
    require(path.suffix==".log" and path.stat().st_size<=65536,"expected a short console log")
    raw=path.read_bytes()
    require(sha256(raw).hexdigest()==pin,"console digest mismatch")
    require(raw.endswith(b"\n"),"incomplete console row")
    line=raw.removesuffix(b"\n").removesuffix(b"\r")
    require(b"\r" not in line and b"\n" not in line,"multiline console row")
    row=json.loads(line.decode("utf8"),object_pairs_hook=unique,parse_float=finite,
                   parse_constant=lambda _:require(False,"nonfinite value"))
    require(type(row) is dict,"expected a command result object")
    return row


def checked_transition_fetch(base,packet,name):
    require(name in ("online","refetch-final"),"unexpected transition command")
    stem="03-knowledge/evidence/transition-026/"+name
    def pinned(ext):
        matches=[f for f in packet["files"] if f["path"]==stem+ext]
        require(len(matches)==1,"transition record missing or duplicated")
        check_files(base,matches)
        return matches[0]

    cmd=load_json(checked_path(base,pinned(".json")["path"]))
    log=pinned(".log")
    require(cmd["exit"]==0 and cmd["log"]==log["path"] and cmd["log_sha256"]==log["sha256"]
            and cmd["command"].endswith(" -B -m research.v3.knowledge.civil_transition --refetch"),
            "unexpected command result")
    return read_console_object(checked_path(base,log["path"]),log["sha256"])


def check_holidays(base, packet, state):
    from . import holiday_source, open_exposure, holiday_web
    owner=base/"03-knowledge"
    app=state["local_app"]
    key="03-knowledge/evidence/holidays-028/"
    forms="03-knowledge/drafts/holidays-028/"
    paths=dict(chat=key+"live.json", baseline=key+"before.json", exposed=key+"exposed.json",
               registry=key+"registry-web.json", guide=key+"NOTES.md", original=key+"source/original.json",
               fetches=key+"source/fetches.json", form_check=key+"forms/validation.json",
               queue=forms+"queue.json", a=forms+"A.json", b=forms+"B.json", review=forms+"REVIEW.html",
               frontend=key+"web/frontend.json")
    for name,relative in paths.items():
        row=packet[name]
        require(row==state["check_028"][name] and row in packet["files"] and row["path"]==relative
                and digest(checked_path(base,relative))==row["sha256"],"028 changed "+name)
    def read28(name):
        return load_json(checked_path(base,paths[name]))
    require(holiday_source.verified(owner) and holiday_web.runtime(owner)==owner/"runtime-028/dist",
            "028 missing pinned assets or source")
    captures=read28("fetches")["captures"]
    require(len(captures)==2 and all(row["snapshot_sha256"]==holiday_source.SNAPSHOT_SHA256
            and row["fragment_sha256"]==read28("original")["fragment_sha256"]
            and row["edition"]==holiday_source.DOCUMENT.number and row["url"]==holiday_source.DOCUMENT.url
            for row in captures),"028 source captures")
    forms_check=read28("form_check")
    check_files(base,forms_check["files"])
    queue=read28("queue")
    require(len(queue["items"])==forms_check["items"]==24 and queue["review_count"]==0
            and not any(queue[x] for x in ("rights_recorded","train","evaluation",
                                            "human_verified","release_eligible")),"028 unapproved queue")
    for slot in ("a","b"):
        sheet=read28(slot)
        require(sheet["slot"]==slot.upper() and sheet["queue_sha256"]==packet["queue"]["sha256"]
                and sheet["reviewer"] is None and len(sheet["items"])==24 and all(
                    x["id"]==y["id"] and x["digest"]==y["digest"] and len(x)==16
                    and all(v is None for k,v in x.items() if k not in ("id","digest"))
                    for x,y in zip(sheet["items"],queue["items"])),"028 review contents")
    registry=read28("registry")
    require(registry==open_exposure.diagnostic(version=6) and registry["copies_caught"]==359
            and registry["registrations"]==272 and not registry["approved_rows"],"028 application exclusions")
    run=read28("chat")
    expected=read28("exposed")
    require(run["head"]==packet["head"]==app["head"] and packet["chat"]==app["ui"]
            and packet["frontend"]==run["frontend"]==app["frontend"]
            and run["runtime"]==app["runtime"] and not any(run[k] for k in
             ("human_verified","llm","official_metric","train","release_eligible"))
            and expected["before"]==read28("baseline")["checks"]
            and run["changed"]==expected["changed"]==[107,108,109,122,126],"028 application revision")
    keys=("input_sha256","answer_sha256","refs","labels","outcome","originals")
    for name,count in (("prior",322),("checks",37)):
        require(len(run[name])==len(expected[name])==count and all(
            r["status"]==200 and not r["llm"] and all(r[k]==s[k] for k in keys)
            for r,s in zip(run[name],expected[name])),"028 replay mismatch")
    require(len(run["edge"])>=5 and {390,1350}<={r["width"] for r in run["edge"]} and all(
        r["persisted"] and not r["llm"] and r["screen"] in packet["files"] for r in run["edge"]),
        "028 browser evidence")
    check_files(base,[row["screen"] for row in run["edge"]])


def audit(workspace, base, sha256):
    live = verify(workspace, base)
    require(not live["dirty"], "uncommitted checkout")
    owner = base / "03-knowledge"
    state = load_json(owner / "STATE.json")
    current = state["current_checkpoint"]
    require(current in ("evidence/checkpoint-002.json", "evidence/checkpoint-003.json",
                        "evidence/checkpoint-004.json", "evidence/checkpoint-005.json",
                        "evidence/checkpoint-006.json", "evidence/checkpoint-007.json", "evidence/checkpoint-008.json",
                        "evidence/checkpoint-009.json", "evidence/checkpoint-010.json", "evidence/checkpoint-011.json",
                        "evidence/checkpoint-012.json", "evidence/checkpoint-013.json", "evidence/checkpoint-014.json", "evidence/checkpoint-015.json", "evidence/checkpoint-016.json", "evidence/checkpoint-017.json", "evidence/checkpoint-018.json", "evidence/checkpoint-019.json", "evidence/checkpoint-020.json", "evidence/checkpoint-021.json", "evidence/checkpoint-022.json", "evidence/checkpoint-023.json", "evidence/checkpoint-024.json", "evidence/checkpoint-025.json", "evidence/checkpoint-026.json", "evidence/checkpoint-027.json", "evidence/checkpoint-028.json", "evidence/checkpoint-029.json", "evidence/checkpoint-030.json"),
            "unknown checkpoint")
    n = check_snapshot(base, owner / current, sha256, live["head"])
    previous = history(base)
    if current != "evidence/checkpoint-002.json":
        previous += previous_002(base)
    if current in ("evidence/checkpoint-004.json", "evidence/checkpoint-005.json",
                   "evidence/checkpoint-006.json", "evidence/checkpoint-007.json", "evidence/checkpoint-008.json",
                        "evidence/checkpoint-009.json", "evidence/checkpoint-010.json", "evidence/checkpoint-011.json",
                        "evidence/checkpoint-012.json", "evidence/checkpoint-013.json", "evidence/checkpoint-014.json", "evidence/checkpoint-015.json", "evidence/checkpoint-016.json", "evidence/checkpoint-017.json", "evidence/checkpoint-018.json", "evidence/checkpoint-019.json", "evidence/checkpoint-020.json", "evidence/checkpoint-021.json", "evidence/checkpoint-022.json", "evidence/checkpoint-023.json", "evidence/checkpoint-024.json", "evidence/checkpoint-025.json", "evidence/checkpoint-026.json", "evidence/checkpoint-027.json", "evidence/checkpoint-028.json", "evidence/checkpoint-029.json", "evidence/checkpoint-030.json"):
        from .semantic_queue import assemble, verify_bundle
        previous += previous_003(base)
        predecessor = THIRD
        if current.endswith(("-005.json","-006.json","-007.json","-008.json", "-009.json", "-010.json", "-011.json", "-012.json", "-013.json", "-014.json", "-015.json", "-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from .technical_review import verify_record
            previous += previous_004(base)
            predecessor = FOURTH
            verify_record(owner)
        if current.endswith(("-006.json", "-007.json", "-008.json", "-009.json", "-010.json", "-011.json", "-012.json", "-013.json", "-014.json", "-015.json", "-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from .alternatives import verify_files
            previous += previous_005(base)
            predecessor = FIFTH
            verify_files(owner)
            from .revision import verify_review
            verify_review(owner)
        if current.endswith(("-007.json", "-008.json", "-009.json", "-010.json", "-011.json", "-012.json", "-013.json", "-014.json", "-015.json", "-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            previous += previous_006(base)
            predecessor = SIXTH
            from .review_links import verify_packet
            verify_packet(owner)
            check_files(base, load_json(checked_path(owner,
                "evidence/true-false-007/runtime-manifest.json"))["files"])
        if current.endswith(("-008.json", "-009.json", "-010.json", "-011.json", "-012.json", "-013.json", "-014.json", "-015.json", "-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            previous += previous_007(base)
            predecessor = SEVENTH
            proof = load_json(checked_path(owner,"evidence/mixed-008/edge.json"))
            require(len(proof["records"]) == 2 and all(
                x["status"] == 200 and not x["llm"] and x["persisted"] for x in proof["records"]
            ), "missing chat evidence")
            check_files(base, [x["capture"] for x in proof["records"]])
            matrix = load_json(checked_path(owner,"evidence/mixed-008/pairs.json"))
            require(digest(checked_path(owner,"evidence/mixed-008/matrix.log")) == matrix["raw_sha256"]
                    == load_json(checked_path(owner,"evidence/mixed-008/matrix.json"))["log_sha256"],
                    "original log mismatch")
            require(matrix["checked"] == len(matrix["rows"]) == 196
                    and matrix["model_calls"] == 0 and not matrix["official_metric"], "open matrix drift")
        if current.endswith(("-009.json", "-010.json", "-011.json", "-012.json", "-013.json", "-014.json", "-015.json", "-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            previous += previous_008(base)
            predecessor = EIGHTH
            proof = load_json(checked_path(owner, "evidence/reasoning-009/live.json"))
            app_head = live["head"] if current.endswith("-009.json") else load_json(
                checked_path(owner, "evidence/history/009/STATE.json"))["head"]
            require(proof["head"] == app_head and proof["llm"] is False
                    and proof["persisted"] and proof["cases"] >= 6 and proof["wrong_sources"] == 0,
                    "check local app results")
            check_files(base, proof["screens"])
        if current.endswith(("-010.json", "-011.json", "-012.json", "-013.json", "-014.json", "-015.json", "-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from .correction_audit import verify_pack
            previous += previous_009(base)
            predecessor = NINTH
            verify_pack(owner)
        if current.endswith(("-011.json", "-012.json", "-013.json", "-014.json", "-015.json", "-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            previous += previous_010(base)
            predecessor = TENTH
            run=load_json(checked_path(owner,"evidence/citation-011/live.json"))
            before=load_json(checked_path(owner,"evidence/citation-011/baseline.json"))
            app_head = live["head"] if current.endswith("-011.json") else load_json(
                checked_path(owner,"evidence/history/011/STATE.json"))["head"]
            require(run["head"]==app_head and not run["llm"] and run["persisted"]
                    and len(run["checks"])==len(before["checks"])==18 and len(run["screens"])>=2
                    and all(x["input_sha256"]==y["input_sha256"] and y["status"]==200 and not y["llm"]
                            for x,y in zip(before["checks"],run["checks"],strict=True)),
                    "local chat reference probes changed")
            check_files(base, run["screens"])
        if current.endswith(("-012.json", "-013.json", "-014.json", "-015.json", "-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from .academic_trace import verify_packet as verify_academic
            previous += previous_011(base)
            predecessor = ELEVENTH
            counts=verify_academic(owner,workspace,owner/"drafts/academic-012")
            flow=load_json(checked_path(owner,"evidence/academic-012/live.json"))
            initial=load_json(checked_path(owner,"evidence/academic-012/before.json"))
            command=load_json(checked_path(owner,"evidence/academic-012/protocol-final.json"))
            log="evidence/academic-012/protocol-final.log"
            require(command["exit"]==0 and command["log"]=="03-knowledge/"+log,"protocol command")
            isolated=command_result(checked_path(owner,log),command["log_sha256"])
            app_head=live["head"] if current.endswith("-012.json") else load_json(
                checked_path(owner,"evidence/history/012/STATE.json"))["head"]
            require(counts==flow["inventory"] and flow["head"]==app_head
                    and flow["checks"]==isolated["checks"] and not isolated["model_calls"]
                    and isolated["counts"]["pairs"]==144 and len(flow["checks"])==27
                    and len(flow["screens"])>=3 and flow["persisted"] and not flow["llm"]
                    and all(x["input_sha256"]==y["input_sha256"] and y["status"]==200 and not y["llm"]
                            for x,y in zip(initial["checks"],flow["checks"],strict=True)),
                    "academic checks changed")
            check_files(base,flow["screens"])
        if current.endswith(("-013.json","-014.json","-015.json","-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            previous += previous_012(base)
            predecessor = TWELFTH
            state13=state if current.endswith("-013.json") else load_json(
                checked_path(owner,"evidence/history/013/STATE.json"))
            require(state13["local_app"]["head"]==app_head and state13["local_app"]["ui"]["sha256"]
                    ==digest(checked_path(owner,"evidence/academic-012/live.json")),"local app revision")
        if current.endswith(("-014.json","-015.json","-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            count13=previous_013(base)
            require(count13==62,"historical checkpoint 013")
            previous += count13
            predecessor=THIRTEENTH
            scope=owner/"evidence/inheritance-014"
            before=load_json(scope/"before.json")["checks"]
            run=load_json(scope/"live.json")
            cmd=load_json(scope/"focused.json")
            require(cmd["exit"]==0 and digest(scope/"focused.log")==cmd["log_sha256"],"open tests")
            app14=state if current.endswith("-014.json") else load_json(
                checked_path(owner,"evidence/history/014/STATE.json"))
            require(app14["local_app"]["head"]==run["head"]==app14["head"] and
                    app14["local_app"]["ui"]["sha256"]==digest(scope/"live.json") and
                    not run["llm"] and run["persisted"] and not run["release_eligible"] and
                    len(before)==31 and len(run["checks"])==43 and sum(i["status"]==503 for i in before)==19
                    and all(a["input_sha256"]==z["input_sha256"] for a,z in zip(before,run["checks"]))
                    and all(z["status"]==200 and not z["llm"] for z in run["checks"]+run["edge"])
                    and all(z["persisted"] and z["head"]==run["head"] for z in run["edge"])
                    and len(run["screens"])==len(run["edge"])>=5,"local inheritance route")
            check_files(base,run["screens"])
            from .inheritance_consistency import assemble as recheck_inheritance
            require(recheck_inheritance(owner)==load_json(scope/"qa/audit-v2.json"),"K02 source drift")
            require(digest(scope/"qa/audit-v2.json")==
                    "8eac25e7c85473a61bafab7ffb7518182b39ea37038b64c766bb59efc09e68d3","K02 adjunct")
        if current.endswith(("-015.json","-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from .admission import inspect as inspect_admission
            count14=previous_014(base)
            require(count14==99,"historical checkpoint 014")
            previous += count14
            predecessor=FOURTEENTH
            scope=owner/"evidence/admission-015"
            cmd=load_json(scope/"focused.json")
            audit_cmd=load_json(scope/"inspect.json")
            evidence=load_json(scope/"audit.json")
            require(cmd["exit"]==0 and digest(scope/"focused.log")==cmd["log_sha256"],"admission tests")
            require(audit_cmd["exit"]==0 and command_result(scope/"inspect.log",audit_cmd["log_sha256"])
                    ==evidence==inspect_admission(owner),"admission replay")
            run15=load_json(scope/"live.json")
            app15=state if current.endswith("-015.json") else load_json(
                checked_path(owner,"evidence/history/015/STATE.json"))
            require(run15["head"]==app15["local_app"]["head"]==app15["head"]
                    and app15["local_app"]["ui"]["sha256"]==digest(scope/"live.json")
                    and not run15["llm"] and not run15["release_eligible"]
                    and len(run15["edge"])==len(run15["screens"])==9 and
                    len(run15["checks"])==len(run["checks"])==43 and all(
                        r["input_sha256"]==s["input_sha256"] and r["answer_sha256"]==s["answer_sha256"]
                        and r["refs"]==s["refs"] and r["status"]==200 and not r["llm"]
                        for r,s in zip(run15["checks"],run["checks"]))
                    and all(z["head"]==app15["head"] and z["persisted"] and not z["llm"]
                            for z in run15["edge"]),"chat regression after admission")
            check_files(base,run15["screens"])
            require(evidence["counts"]["admitted"]==0 and not evidence["release_eligible"]
                    and evidence["counts"]["denied_without_evidence"]==6426,"release isolation")
        if current.endswith(("-016.json", "-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from .authority import assemble as authority
            count15=previous_015(base)
            require(count15==107,"historical checkpoint 015")
            previous+=count15
            predecessor=FIFTEENTH
            scope=owner/"evidence/authority-016"
            evidence=load_json(scope/"audit.json")
            require(evidence==authority(owner,workspace) and not evidence["release_eligible"]
                    and len(evidence["order"])==17 and evidence["civil"]["changed"]==13
                    and evidence["civil"]["controls"]==21,"priority replay")
            cmd=load_json(scope/"focused.json")
            require(cmd["exit"]==0 and digest(scope/"focused.log")==cmd["log_sha256"],"priority tests")
            run16=load_json(scope/"live.json")
            app16=state if current.endswith("-016.json") else load_json(
                checked_path(owner,"evidence/history/016/STATE.json"))
            require(run16["head"]==app16["local_app"]["head"]==app16["head"]
                    and app16["local_app"]["ui"]["sha256"]==digest(scope/"live.json")
                    and not run16["llm"] and not run16["release_eligible"]
                    and len(run16["checks"])==len(run15["checks"])==43
                    and all((r["input_sha256"],r["answer_sha256"],r["refs"])==
                            (z["input_sha256"],z["answer_sha256"],z["refs"])
                            for r,z in zip(run16["checks"],run15["checks"]))
                    and len(run16["edge"])==len(run16["screens"])>=12
                    and all(z["persisted"] and z["head"]==app16["head"] for z in run16["edge"]),
                    "live regression")
            baseline=load_json(scope/"before.json")
            require(digest(scope/"before.json")=="d6a917360dbdef3af7692b7ee52c014e3fb1e0a33007b49b102dd2def9ce3a38"
                    and len(run16["additional"])==len(baseline["checks"])==42
                    and all(a["input_sha256"]==b["input_sha256"]
                            for a,b in zip(run16["additional"],baseline["checks"]))
                    and all(r["status"]==200 and not r["llm"] and bool(r["refs"])==(r["outcome"]=="answer")
                            for r in run16["checks"]+run16["additional"]+run16["edge"]),"HTTP checks")
            check_files(base,run16["screens"])
        if current.endswith(("-017.json", "-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from . import labor_spans, penal_spans, publication
            count16=previous_016(base)
            require(count16 == 125, "history 016")
            previous+=count16
            predecessor=SIXTEENTH
            scope=owner/"evidence/sources-017"
            packet=load_json(owner/"evidence/checkpoint-017.json")
            app17 = state if current.endswith("-017.json") else load_json(
                checked_path(owner,"evidence/history/017/STATE.json"))
            links={"authority":"audit.json","chat":"live.json","review":"review.json"}
            for field, filename in links.items():
                entry=packet[field]
                require(entry in packet["files"] and entry["path"]=="03-knowledge/evidence/sources-017/"+filename
                        and digest(scope/filename)==entry["sha256"],"stale checkpoint link")
            payload=load_json(scope/"audit.json")
            require(publication.verify(owner)==payload["transition"] and
                    penal_spans.verify(owner,workspace)==payload["penal"]==load_json(scope/"penal/audit.json") and
                    labor_spans.verify(owner,workspace)==payload["labor"]==load_json(scope/"labor/audit.json") and
                    all(not v["human_verified"] and not v["release_eligible"] and not v["citation_allowed"]
                        for v in payload.values()),"017 source replay")
            run17=load_json(scope/"live.json")
            earlier=run16["checks"]+run16["additional"]+run16["variants"]
            baseline=load_json(scope/"before.json")
            require(digest(scope/"before.json")=="07668190f15a8272ebac22fce2e1532d686a342909964933637149bf11bd011c"
                    and len(earlier)==len(run17["prior"])==107 and
                    all((x["input_sha256"],x["answer_sha256"],x["refs"])==
                        (y["input_sha256"],y["answer_sha256"],y["refs"])
                        for x,y in zip(earlier,run17["prior"]))
                    and len(run17["checks"])==len(baseline["checks"])==20 and
                    all(r["input_sha256"]==old["input_sha256"] for r,old in
                        zip(run17["checks"],baseline["checks"])),"017 prior answers")
            require(run17["head"]==app17["local_app"]["head"]==app17["head"]
                    and app17["local_app"]["ui"]==packet["chat"] and not run17["llm"]
                    and not run17["release_eligible"] and len(run17["screens"])==len(run17["edge"])>=6
                    and all(r["status"]==200 and not r["llm"]
                            for r in run17["prior"]+run17["checks"]+run17["edge"])
                    and all(r["head"]==app17["head"] and r["persisted"] for r in run17["edge"]),
                    "017 application")
            check_files(base,run17["screens"])
        if current.endswith(("-018.json", "-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from . import academic_impact, inheritance_sensitivity, evidence_web
            count17=previous_017(base)
            require(count17==111, "history 017")
            previous+=count17
            predecessor=SEVENTEENTH
            scope=owner/"evidence/evidence-018"
            packet=load_json(owner/"evidence/checkpoint-018.json")
            app18=state if current.endswith("-018.json") else load_json(
                checked_path(owner,"evidence/history/018/STATE.json"))
            links={"authority":"audit.json","chat":"live.json","review":"review.json",
                   "frontend":"frontend.json","academic":"academic/audit.json","civil":"civil/audit.json"}
            for key,name in links.items():
                entry=packet[key]
                require(entry in packet["files"] and entry["path"]=="03-knowledge/evidence/evidence-018/"+name
                        and digest(scope/name)==entry["sha256"],"018 artifact mismatch")
            bindings=load_json(scope/"audit.json")
            review=load_json(scope/"review.json")
            require(review["audit"]==packet["authority"] and review["pending"]==98
                    and review["received"]==0 and not review["human_verified"],"018 review")
            check_files(base,review["files"])
            ac=academic_impact.verify(owner,workspace)
            ci=inheritance_sensitivity.verify(owner,workspace)
            require(ac==load_json(scope/"academic/audit.json") and not any(ac["gates"].values())
                    and ac["counts"]["admitted"]==0 and ci==load_json(scope/"civil/audit.json")
                    and not ci["human_signatures"] and not ci["release_eligible"]
                    and all(z["baseline"]["final"] is None for z in ci["cases"])
                    and all(packet[k]==bindings[k] for k in ("academic","civil","frontend")),"018 replay")
            manifest=load_json(scope/"frontend.json")
            check_files(base,manifest["files"])
            require(manifest["fingerprint"]==evidence_web.DIST_PIN
                    and evidence_web.verify_dist(evidence_web.runtime(owner),manifest["dist"])==152
                    and (owner/"runtime-018/source/src/context/publication.ts").read_text("utf8")
                    ==evidence_web._catalog(owner),"018 client")
            run18=load_json(scope/"live.json")
            earlier=run17["prior"]+run17["checks"]
            current_rows=run18["prior"]+run18["checks"]
            require(len(earlier)==len(current_rows)==127 and all(
                all(x[k]==y[k] for k in ("refs","answer_sha256","input_sha256","outcome","labels"))
                for x,y in zip(earlier,current_rows)), "018 answer drift")
            edge=run18["edge"]
            require(run18["head"]==app18["local_app"]["head"]==app18["head"]
                    and app18["local_app"]["ui"]==packet["chat"]
                    and app18["local_app"]["frontend"]==run18["frontend"]==packet["frontend"]
                    and not any(run18[k] for k in ("llm","train","official_metric","human_verified","release_eligible"))
                    and len(edge)>=10 and [r["screen"] for r in edge]==run18["screens"]
                    and all(r["status"]==200 and not r["llm"] for r in current_rows+edge)
                    and all(r["persisted"] and r["head"]==app18["head"] for r in edge)
                    and any(r["width"]<=390 and r["publication_links"]==2 for r in edge)
                    and any(r["width"]>=1200 and r["publication_links"]==2 for r in edge),
                    "018 application")
            check_files(base,run18["screens"])
        if current.endswith(("-019.json", "-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            count18=previous_018(base)
            require(count18==132,"history 018")
            previous+=count18
            predecessor=EIGHTEENTH
            packet=load_json(owner/"evidence/checkpoint-019.json")
            app19=state if current.endswith("-019.json") else load_json(
                checked_path(owner,"evidence/history/019/STATE.json"))
            scope=owner/"evidence/questions-019"
            for k,name in [("chat","live.json"),("baseline","before.json"),("guide","NOTES.md")]:
                v=packet[k]
                require(v in packet["files"] and v["path"]=="03-knowledge/evidence/questions-019/"+name
                        and digest(scope/name)==v["sha256"],"019 reference drift")
            require(packet["frontend"]==run18["frontend"]==app19["local_app"]["frontend"]
                    and packet["review"]==app18["check_018"]["review"]
                    and packet["authority"]==app18["check_018"]["audit"],"019 inherited bindings")
            check_files(base,[packet[k] for k in ("frontend","review","authority")])
            before=load_json(scope/"before.json")
            run19=load_json(scope/"live.json")
            require(digest(scope/"before.json")=="2f156522cbc300cd1e73136f84cff70cf5a29fadd4ca321771a33a2a8b4f1ff5"
                    and before["head"]==run18["head"] and len(before["checks"])==len(run19["checks"])==36
                    and sum(x["status"]==503 for x in before["checks"])==4
                    and all(x["input_sha256"]==y["input_sha256"] and y["matched"]
                            for x,y in zip(before["checks"],run19["checks"])),"019 challenge replay")
            require(len(run19["prior"])==len(current_rows)==127 and all(
                all(x[k]==y[k] for k in ("refs","answer_sha256","input_sha256","outcome","labels"))
                for x,y in zip(current_rows,run19["prior"])), "019 regression")
            edge=run19["edge"]
            require(run19["head"]==app19["local_app"]["head"]==app19["head"]
                    and app19["local_app"]["ui"]==packet["chat"]
                    and run19["frontend"]==packet["frontend"] and len(edge)>=7
                    and not any(run19[k] for k in ("llm","train","official_metric","human_verified","release_eligible"))
                    and [r["screen"] for r in edge]==run19["screens"]
                    and all(r["status"]==200 and not r["llm"] for r in run19["prior"]+run19["checks"]+edge)
                    and all(r["persisted"] and r["head"]==app19["head"] for r in edge)
                    and any(r["width"]<=390 for r in edge)
                    and any(r["labels"]==["ĐÚNG.","ĐÚNG.","SAI.","SAI.","CHƯA ĐỦ CĂN CỨ."] for r in edge),
                    "019 application")
            check_files(base,run19["screens"])
        if current.endswith(("-020.json", "-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from . import academic_coverage,open_exposure,section_targets
            count19=previous_019(base)
            require(count19==95,"history 019")
            previous+=count19
            predecessor=NINETEENTH
            packet=load_json(owner/"evidence/checkpoint-020.json")
            app20=state if current.endswith("-020.json") else load_json(
                checked_path(owner,"evidence/history/020/STATE.json"))
            scope=owner/"evidence/readiness-020"
            for k,name in [("exposure","exposure.json"),("sections","sections.json"),
                           ("academic","academic/audit.json"),("civil","civil/audit.json"),
                           ("review","review.json"),("guide","NOTES.md")]:
                v=packet[k]
                require(v in packet["files"] and v["path"]=="03-knowledge/evidence/readiness-020/"+name
                        and digest(scope/name)==v["sha256"],"020 evidence mismatch")
            require(app20["local_app"]==app19["local_app"] and packet["chat"]==app19["local_app"]["ui"]
                    and packet["frontend"]==run19["frontend"] and app20["check_020"]["review"]==packet["review"]
                    and app20["check_020"]["exposure"]==packet["exposure"],"020 runtime provenance")
            check_files(base,[packet["chat"],packet["frontend"]])
            civil=load_json(scope/"civil/audit.json")
            require(packet["civil"]["sha256"]=="73a851d5acbd65a25c9e5b196cc3f145ce3d9186cc7792daf52e87828d5dd40a"
                    and civil["link_counts"]=={"MATCH":8} and not civil["citation_allowed"]
                    and not civil["release_eligible"], "020 civil snapshot")
            academic=academic_coverage.verify(owner,workspace)
            sections=section_targets.verify(owner,workspace)
            exposure=open_exposure.diagnostic(version=1)
            require(academic==load_json(scope/"academic/audit.json")
                    and sections==load_json(scope/"sections.json") and not sections["release_eligible"]
                    and exposure==load_json(scope/"exposure.json") and not exposure["release_eligible"]
                    and exposure["copies_caught"]==163 and exposure["registrations"]==272,"020 replay")
            review=load_json(scope/"review.json")
            require(review["items"]==74 and review["received"]==0 and not review["human_verified"]
                    and not review["release_eligible"] and len(review["edge"])==2
                    and all(review[k]==packet[k] for k in ("academic","civil","sections","exposure")),
                    "020 review inventory")
            check_files(base,review["files"])
        if current.endswith(("-021.json", "-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from .section_originals import verify_local
            count20=previous_020(base)
            require(count20==88,"history 020")
            previous+=count20
            predecessor=TWENTIETH
            packet=load_json(owner/"evidence/checkpoint-021.json")
            app21=state if current.endswith("-021.json") else load_json(
                checked_path(owner,"evidence/history/021/STATE.json"))
            scope=owner/"evidence/originals-021"
            for k,name in [("locations","locations.json"),("refetch","refetch.json"),
                           ("review","review.json"),("guide","NOTES.md")]:
                v=packet[k]
                require(v in packet["files"] and v["path"]=="03-knowledge/evidence/originals-021/"+name
                        and digest(scope/name)==v["sha256"],"021 evidence mismatch")
            require(app21["local_app"]==app20["local_app"] and packet["chat"]==app21["local_app"]["ui"]
                    and app21["check_021"]["locations"]==packet["locations"]
                    and app21["check_021"]["review"]==packet["review"],"021 runtime provenance")
            check_files(base,[packet["chat"]])
            counts=verify_local(owner,load_json(scope/"locations.json"))
            review=load_json(scope/"review.json")
            refetch=load_json(scope/"refetch.json")
            require(counts["distinct_articles"]==66 and counts["blocks"]==346 and not counts["approved"]
                    and refetch["exit"]==0 and digest(checked_path(base,refetch["log"]))==refetch["log_sha256"]
                    and command_result(base/refetch["log"],refetch["log_sha256"])==dict(counts,refetched=True)
                    and review["items"]==66 and review["received"]==0 and not review["human_verified"]
                    and not review["release_eligible"] and len(review["edge"])==2
                    and review["locations"]==packet["locations"], "021 replay")
            check_files(base,review["files"])
        if current.endswith(("-022.json", "-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            count21=previous_021(base)
            require(count21==77,"history 021")
            previous+=count21
            predecessor=TWENTY_FIRST
            packet=load_json(owner/"evidence/checkpoint-022.json")
            app22=state if current.endswith("-022.json") else load_json(
                checked_path(owner,"evidence/history/022/STATE.json"))
            scope=owner/"evidence/meaning-022"
            for k,name in (("registry","registry.json"),("baseline","before.json"),("chat","live.json"),
                           ("guide","NOTES.md"),("exposed","exposed.json")):
                v=packet[k]
                require(v in packet["files"] and v["path"]=="03-knowledge/evidence/meaning-022/"+name
                        and digest(scope/name)==v["sha256"],"022 evidence mismatch")
            reg=load_json(scope/"registry.json")
            require(reg==open_exposure.diagnostic(version=2) and reg["copies_caught"]==210
                    and reg["registrations"]==272 and not reg["actual_golden_rows"],"022 exclusions")
            run=load_json(scope/"live.json")
            expected=load_json(scope/"exposed.json")
            require(run["head"]==packet["head"]==app22["local_app"]["head"]
                    and packet["chat"]==app22["local_app"]["ui"]
                    and app22["check_022"]["registry"]==packet["registry"]
                    and run["frontend"]==run19["frontend"] and run["runtime"]==run19["runtime"]
                    and not any(run[x] for x in ("llm","official_metric","train","release_eligible","human_verified"))
                    and expected["before"]==load_json(scope/"before.json")["checks"]
                    and run["changed"]==expected["changed"]==[21,23,33,156,158,159,161],"022 application")
            for key,size in (("prior",163),("checks",47)):
                require(len(run[key])==len(expected[key])==size and
                        all(r["status"]==200 and not r["llm"] and
                            all(r[k]==s[k] for k in ("input_sha256","answer_sha256","outcome","refs","labels"))
                            for r,s in zip(run[key],expected[key])),"022 answer drift")
            require(len(run["edge"])==len(run["screens"])==8 and
                    all(e["persisted"] and e["screen"] in packet["files"] and not e["llm"] and
                        any(e["input_sha256"]==r["input_sha256"] and e["answer_sha256"]==r["answer_sha256"]
                            for r in run["prior"]+run["checks"]) for e in run["edge"]),
                    "022 browser evidence")
            check_files(base,run["screens"])
        if current.endswith(("-023.json", "-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from . import civil_scan
            count22=previous_022(base)
            require(count22==95,"history 022")
            previous+=count22
            predecessor=TWENTY_SECOND
            packet=load_json(owner/"evidence/checkpoint-023.json")
            app23=state if current.endswith("-023.json") else load_json(
                checked_path(owner,"evidence/history/023/STATE.json"))
            scope=owner/"evidence/statutes-023"
            for key,name in (("scan","scan.json"),("refetch","refetch.json"),
                             ("guide","NOTES.md"),("review","review.json")):
                v=packet[key]
                require(v in packet["files"] and v["path"]=="03-knowledge/evidence/statutes-023/"+name
                        and digest(scope/name)==v["sha256"],"023 evidence mismatch")
            require(app23["local_app"]==app22["local_app"] and packet["chat"]==app22["local_app"]["ui"]
                    and app23["check_023"]["scan"]==packet["scan"]
                    and app23["check_023"]["review"]==packet["review"],"023 provenance")
            scan=load_json(scope/"scan.json")
            counts=civil_scan.verify_local(owner,scan)
            evidence=load_json(scope/"refetch.json")
            require(evidence["exit"]==0 and command_result(checked_path(base,evidence["log"]),
                    evidence["log_sha256"])==dict(counts,refetched=True),"023 OCR replay")
            review=load_json(scope/"review.json")
            check_files(base,review["files"])
            folder=owner/"drafts/statutes-023"
            queue=civil_scan.review_queue(owner)
            require(queue==load_json(folder/"queue.json") and review["items"]==35
                    and not review["human_verified"] and not review["received"]
                    and len(review["edge"])==2 and not review["release_eligible"]
                    and civil_scan.index_rows(owner,scan)==load_json(folder/"index.json")
                    and all(civil_scan.review_form(queue,s)==load_json(folder/(s+".json")) for s in "AB")
                    and civil_scan.review_page(queue).encode()==(folder/"REVIEW.html").read_bytes(),
                    "023 review changed")
        if current.endswith(("-024.json", "-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            count23=previous_023(base)
            require(count23==85,"history 023")
            previous+=count23
            predecessor=TWENTY_THIRD
            packet=load_json(owner/"evidence/checkpoint-024.json")
            app24=state if current.endswith("-024.json") else load_json(
                checked_path(owner,"evidence/history/024/STATE.json"))
            scope=owner/"evidence/inheritance-024"
            for k,name in (("registry","registry-final.json"),("baseline","baseline-final.json"),("chat","live.json"),
                           ("guide","NOTES.md"),("exposed","bound.json")):
                v=packet[k]
                require(v in packet["files"] and v["path"]=="03-knowledge/evidence/inheritance-024/"+name
                        and digest(scope/name)==v["sha256"],"024 evidence mismatch")
            reg=load_json(scope/"registry-final.json")
            require(reg==open_exposure.diagnostic(version=4) and reg["copies_caught"]==285
                    and reg["registrations"]==272 and not reg["actual_golden_rows"],"024 exclusions")
            require(open_exposure.diagnostic(version=3)==load_json(scope/"registry.json"),
                    "024 prior exclusions")
            require(load_json(scope/"baseline-final.json")["checks"]==
                    load_json(scope/"baseline.json")["checks"]+load_json(scope/"locator-baseline.json")["checks"],
                    "024 baseline drift")
            run=load_json(scope/"live.json")
            expected=load_json(scope/"bound.json")
            require(run["head"]==packet["head"]==app24["local_app"]["head"]
                    and packet["chat"]==app24["local_app"]["ui"]
                    and app24["check_024"]["registry"]==packet["registry"]
                    and run["frontend"]==app22["local_app"]["frontend"] and run["runtime"]==app22["local_app"]["runtime"]
                    and not any(run[x] for x in ("llm","official_metric","train","release_eligible","human_verified"))
                    and expected["before"]==load_json(scope/"baseline-final.json")["checks"]
                    and run["changed"]==expected["changed"]==[],"024 application")
            for key,size in (("prior",210),("checks",75)):
                require(len(run[key])==len(expected[key])==size and
                        all(r["status"]==200 and not r["llm"] and
                            all(r[k]==s[k] for k in ("input_sha256","answer_sha256","outcome","refs","labels"))
                            for r,s in zip(run[key],expected[key])),"024 answer drift")
            require(len(run["edge"])==len(run["screens"])==10 and
                    [e["screen"] for e in run["edge"]]==run["screens"] and
                    len({e["input_sha256"] for e in run["edge"]})==10 and
                    all(e["persisted"] and e["screen"] in packet["files"] and not e["llm"] and
                        e["head"]==run["head"] and e["status"]==200 and
                        any(e["input_sha256"]==r["input_sha256"] and e["answer_sha256"]==r["answer_sha256"]
                            for r in run["prior"]+run["checks"]) for e in run["edge"]),
                    "024 browser evidence")
            check_files(base,run["screens"])
        if current.endswith(("-025.json", "-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            count24=previous_024(base)
            require(count24==133,"history 024")
            previous+=count24
            predecessor=TWENTY_FOURTH
            packet=load_json(owner/"evidence/checkpoint-025.json")
            app25=state if current.endswith("-025.json") else load_json(
                checked_path(owner,"evidence/history/025/STATE.json"))
            scope=owner/"evidence/theory-025"
            for k,name in (("registry","registry.json"),("baseline","before.json"),("chat","live.json"),
                           ("guide","NOTES.md"),("exposed","exposed.json"),("original","ly-luan.json")):
                v=packet[k]
                require(v in packet["files"] and v==app25["check_025"][k]
                        and v["path"]=="03-knowledge/evidence/theory-025/"+name
                        and digest(scope/name)==v["sha256"],"025 evidence mismatch")
            reg=load_json(scope/"registry.json")
            require(reg==open_exposure.diagnostic(version=5) and reg["copies_caught"]==322
                    and reg["registrations"]==272 and not reg["actual_golden_rows"],"025 exclusions")
            run=load_json(scope/"live.json")
            expected=load_json(scope/"exposed.json")
            original=load_json(scope/"ly-luan.json")
            require(run["head"]==packet["head"]==app25["local_app"]["head"]==original["head"]
                    and packet["chat"]==app25["local_app"]["ui"]
                    and run["frontend"]==app24["local_app"]["frontend"]
                    and run["runtime"]==app24["local_app"]["runtime"]
                    and not any(obj[x] for obj in (original,run) for x in
                                ("official_metric","train","release_eligible","human_verified"))
                    and not run["llm"] and expected["before"]==load_json(scope/"before.json")["checks"]
                    and run["changed"]==expected["changed"]==[],"025 application")
            keys=("input_sha256","answer_sha256","outcome","refs","labels")
            for key,size in (("prior",285),("checks",37)):
                require(len(run[key])==len(expected[key])==size and
                        all(r["status"]==200 and not r["llm"] and all(r[k]==s[k] for k in keys)
                            for r,s in zip(run[key],expected[key])),"025 answer drift")
            require(len(run["edge"])==len(run["screens"])==6 and
                    [e["screen"] for e in run["edge"]]==run["screens"] and
                    len({e["input_sha256"] for e in run["edge"]})==6 and
                    all(any(all(e[k]==r[k] for k in keys) for r in run["checks"]) for e in run["edge"]),
                    "025 browser evidence")
            prior_screen=load_json(owner/"evidence/inheritance-024/ly-luan.json")
            require(len(original["edge"])==2 and {r["width"] for r in original["edge"]}=={390,1350}
                    and all(all(e[k]==r[k] for k in keys) for e,r in zip(original["edge"],prior_screen["edge"])),
                    "025 original regression")
            for e in run["edge"]+original["edge"]:
                require(e["persisted"] and e["screen"] in packet["files"] and not e["llm"]
                        and e["head"]==run["head"] and e["status"]==200,"025 browser record")
            check_files(base,run["screens"]+[r["screen"] for r in original["edge"]])
        if current.endswith(("-026.json", "-027.json", "-028.json", "-029.json", "-030.json")):
            from . import civil_transition as ct
            count25=previous_025(base)
            require(count25==95,"history 025")
            previous+=count25
            predecessor=TWENTY_FIFTH
            packet=load_json(owner/"evidence/checkpoint-026.json")
            app26=state if current.endswith("-026.json") else load_json(
                checked_path(owner,"evidence/history/026/STATE.json"))
            require(packet["head"]==app26["head"] and app25["local_app"]==app26["local_app"]
                    and packet["checks"]["application_head"]==app25["local_app"]["head"]
                    and packet["predecessor_receipt"]==ct.PREVIOUS_PIN,"026 revision")
            for name,relative in (("queue","drafts/transition-026/queue.json"),
                                  ("review","drafts/transition-026/REVIEW.html"),
                                  ("a","drafts/transition-026/A.json"),("b","drafts/transition-026/B.json"),
                                  ("technical","evidence/transition-026/technical.json"),
                                  ("ui","evidence/transition-026/ui.json"),
                                  ("online","evidence/transition-026/online.log"),
                                  ("guide","evidence/transition-026/NOTES.md")):
                v=packet[name]
                require(v==app26["check_026"][name] and v in packet["files"] and
                        v["path"]=="03-knowledge/"+relative and digest(checked_path(owner,relative))==v["sha256"],
                        "026 file identity")
            def read026(key):
                return load_json(checked_path(base,packet[key]["path"]))
            queue26=read026("queue")
            require(ct.verify_output(owner,queue26,read026("technical"),read026("a"),read026("b")),
                    "026 review state")
            require(checked_path(base,packet["review"]["path"]).read_bytes()==ct.review_page(queue26).encode()
                    and len(queue26["items"])==43 and queue26["received"]==0,"026 independent review")
            source=queue26["sources"]
            remote=checked_transition_fetch(base,packet,"online")
            repeated=checked_transition_fetch(base,packet,"refetch-final")
            require(all(remote[k]==repeated[k] for k in ("source_sha256","fragment_sha256"))
                    and all(r[key] is False for key in ct.civil_scan.DENY for r in (remote,repeated))
                    and all(r["cloud"] is False and r["status"]=="PENDING_REVIEW" for r in (remote,repeated)),
                    "026 source replay mismatch")
            require(remote["source_sha256"]==ct.civil_scan.identity(source)
                    and remote["fragment_sha256"]==ct.official.BLDS_FRAGMENT_SHA
                    and not remote["release_eligible"] and not remote["human_verified"]
                    and len(source["anchors"])==9 and len(source["bindings"])==16,"026 official evidence")
            displays=read026("ui")["screens"]
            require(len(displays)==2 and {x["width"] for x in displays}=={390,1320} and
                    all(x["count"]==43 and x["html"]==packet["review"] and not x["remote_requests"]
                        and x["screen"] in packet["files"] for x in displays),"026 review screens")
            check_files(base,[x["screen"] for x in displays])
        if current.endswith(("-027.json","-028.json", "-029.json", "-030.json")):
            count26=previous_026(base)
            require(count26==89 and packet["previous_sha256"]==TWENTY_FIFTH,"history 026")
            previous+=count26
            predecessor=TWENTY_SIXTH
            current27=load_json(owner/"evidence/checkpoint-027.json")
            app27=state if current.endswith("-027.json") else load_json(
                checked_path(owner,"evidence/history/027/STATE.json"))
            require(current27["checks"]["application_head"]==app26["local_app"]["head"]
                    and app26["local_app"]==app27["local_app"],"027 unexpected application change")
            for key,part in (("guide","log-027/NOTES.md"),("failed","recovery/final-026.log"),
                             ("replay","log-027/replay.json")):
                row=current27[key]
                require(row in current27["files"] and row["path"]=="03-knowledge/evidence/"+part
                        and row==app27["check_027"][key],"027 log or note changed")
            require(digest(checked_path(base,current27["failed"]["path"]))==
                    "5423df48dc8429c20c5403086f8e2a332af1ab5010b2b286d61f05dec3ccbde3","026 error log")
            comparison=load_json(checked_path(base,current27["replay"]["path"]))
            require(comparison["previous"]==TWENTY_SIXTH and comparison["first"]==remote
                    and comparison["second"]==repeated and comparison["release_eligible"] is False,
                    "027 online log comparison")
        if current.endswith(("-028.json","-029.json", "-030.json")):
            count27=previous_027(base)
            require(count27==68 and current27["previous_sha256"]==TWENTY_SIXTH,"history 027")
            previous+=count27
            predecessor=TWENTY_SEVENTH
            current28=load_json(owner/"evidence/checkpoint-028.json")
            app28=state if current.endswith("-028.json") else load_json(
                checked_path(owner,"evidence/history/028/STATE.json"))
            check_holidays(base,current28,app28)
        if current.endswith(("-029.json", "-030.json")):
            count28=previous_028(base)
            require(count28==131 and current28["previous_sha256"]==TWENTY_SEVENTH,"history 028")
            previous+=count28
            predecessor=TWENTY_EIGHTH
            app29 = state if current.endswith("-029.json") else load_json(
                checked_path(owner,"evidence/history/029/STATE.json"))
            check_labor_history(base, load_json(owner/"evidence/checkpoint-029.json"), app29)
        if current.endswith("-030.json"):
            count29 = previous_029(base)
            require(count29 == 141 and load_json(owner/"evidence/checkpoint-029.json")["previous_sha256"]
                    == TWENTY_EIGHTH, "history 029")
            previous += count29
            predecessor = TWENTY_NINTH
            check_scope(base, load_json(owner/current), state)
        require(load_json(owner/current)["previous_sha256"] == predecessor, "wrong predecessor")
        verify_bundle(owner/"drafts/leakage-004",assemble(owner))
    check_files(base, [state["suite"]])
    suite = load_json(owner / "evidence/current-suite.json")
    require(suite["head"] == live["head"] and suite["exit"] == 0
            and digest(checked_path(base, suite["log"])) == suite["log_sha256"], "suite changed")
    receipts = check_receipts(base, state)
    queue = owner / "drafts/review-legal-002"
    batches = load_json(queue / "BATCHES.json")
    check_files(queue, batches["files"])
    require(set(p.relative_to(queue).as_posix() for p in queue.rglob("*") if p.is_file())
            == {"BATCHES.json"} | {r["path"] for r in batches["files"]}, "packet inventory")
    for src, sha in load_json(queue / "queue.json")["source_fingerprints"].items():
        require(digest(checked_path(owner, src)) == sha, "source evidence drift")
    for actor in ("03", "04"):
        events = base / "coordination" / actor / "events"
        require(not list(events.rglob("*.json")), "event requires reconciliation")
    idx = load_json(owner / "RELEASE-INDEX.json")
    require(not any(idx[k] for k in ["releases", "events", "incidents"]), "review release index")
    require(not list((owner / "releases").rglob("READY.json")), "review release markers")
    return dict(live, receipts_with_history=len(receipts), checkpoint_files=n,
                prior_files=previous, packet_files=len(batches["files"]), cpu_tests=suite["test_count"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(audit(Path.cwd(), Path.home() / ".codex/vietlaw-v3", args.sha256)))
