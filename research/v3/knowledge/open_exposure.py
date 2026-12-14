"""Owner-only exclusion of public development probes, independent of row IDs.

Only static question literals and hashes from named, pinned local test runs are
read. No session store, private vault, imports from fixture files, or remote I/O.
"""
import ast
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from types import MappingProxyType
import re
import unicodedata

from .course_claims import fold
from .leakage import words, exact_score, POLICY
from .recovery import checked_path, require, unique


FIXTURES = {
    "open_inheritance.py": "029b95c91973658254d1acbdd0eb14691dee8c0d63282dea7804a2525638e06b",
    "open_distinctions.py": "a23212fccbd6539aa502488a06396553986ae5a359aa5f0a02d5cb6d68625dfe",
    "open_gazette.py": "0469e4964421b21d77f778d8f46b203ad00f034c0f88364aa955ee5cd0c93d15",
    "open_variants.py": "9fe35c13d9d473bbf5212f4a9339c149800066d4827eba7a100092e8ce20abdd",
    "open_publication_cards.py": "f41216daf0286f30d220f242a1d3818d5fc7469cd487bf367d3bf1ae34464507",
    "chat_check.py": "69d9ddf73500348b3bd0e9b327dab92846850450d769d3cb32246e984e9081b5",
    "citation_check.py": "c8da4136cc267508c57b933d230063e0dd76acf8d3745befa10d36f8b3360361",
    "academic_probe.py": "9c3e180bb64682f95380d8ecf945de173c4cfb12a7b1a5944cacda8501e0aedb",
    "reasoning_check.py": "6c9d6b5e04fb1d956a92280ad3ad305ddc84ac94e20df55eb4e8bf808c084c0b",
    "sheet_probe.py": "84a5318abc0c270f7ed652158b8f4e918bf0cc5bcc3ceb36d25fb7003ae43cf4",
    "sheet_check.py": "1b928392684c717fee8fab152f5cbddccc86bb8655fab602a94750fa37caa8a8",
}
RUNS = {
    "questions-019": "554befde6810aa5975b9c5afcc78428ddb459c5beb98d8c64282ff16fd20c0c0",
    "evidence-018": "f1d0e5b79067a468b408c3fe7caddd8d359f12c010f7b49386f3edff0bc1bbd0",
    "academic-012": "7e3a3f92315233777b2c0e1018d9c7c6a1528e2a0bbdf9bf20c9fdd341f3fb09",
    "citation-011": "d65d413fc282f776decd129cdb07d31edcbd10aeef3b4c308369c87f3e8dc637",
    "reasoning-009": "cba4ff680482e53a16fd93ccdbc41264b43feb91f9b840029662cf3424d9f843",
}
# 022 changes one expectation, retaining the exact 020 input for historical audits.
CURRENT_FIXTURES = {
    **FIXTURES,
    "open_inheritance.py": "1a58e40c37e8995e25f3caeba163260d08ca9ddbda72bbbca4a222f7f53394eb",
    "open_meaning.py": "8270a542d8a90b7a48a12170381c9062490f8fa342d1a5ced4830df991fd16e4",
}
CURRENT_RUNS = {**RUNS, "meaning-022": "a0de5dd5cae2f4a099941ec7b6de0e1940228c2094563d15f67832fc3e9791fb"}
COPY = "OPEN_PROBE_COPY"
REVIEW = "OPEN_PROBE_REVIEW"


def _pins(version):
    if version==1:
        return FIXTURES,RUNS
    if version==2:
        return CURRENT_FIXTURES,CURRENT_RUNS
    if version==8:
        fixtures,runs=_pins(7)
        return ({**fixtures,"open_publication_cards.py":"0be930568fd158e2058e9ccb8cbbf85b3b17b6d53ba420f2ff803faedaa402d5",
                 "open_inheritance.py":"9aa4004f9a6183d9b879b8d496f9d18ff23710df1bc308588652e09405ef69ab",
                 "open_labor.py":"38191a96f9488bd9464b01dd93130be749b096643b3e6138ebac2925bb908b18",
                 "open_scope.py":"4bbc7d032f07953df874a9daaac7079b12a71d41c12ef8fc4b91e16d04859ed6"},
                {**runs,"scope-030":"6d2eaf4ec5f3f08273e633d7171ba110471f5710dbfd926b3e34533be794f29c"})
    if version==7:
        fixtures,runs=_pins(6)
        return ({**fixtures,"open_publication_cards.py":"33f382f55607499b8ed8298165d83ee8ff2ed1ddd496e5714bef7f5c9570545b",
                 "open_labor.py":"64aaa09620163ed28afd8cb624a667694eaa53cec5b0bfc2b538155e6d3d5838"},
                {**runs,"labor-history-029":"efbf8004961ef32b4c041985866d452790c39ecd730c267931fecb56fb31b42c"})
    if version==6:
        fixtures,runs=_pins(5)
        return ({**fixtures,"open_publication_cards.py":"7400cf61f17b7b13c2642021fe8bc3f22843c55cd4bef50c64c0f797ab2e4070",
                 "queue.json":"3284819a641c907caffbf5df51bc31879c5c0822f363dcb56f9b343e1f134bfa",
                 "open_gazette.py":"066fe43715a735c32dd04e4e8a388138a2be9dc9339f5ef9c2c7c6c447671a6a",
                 "open_holidays.py":"30c8517bbe016864e9407c63bcdd684d4a7e39c43434fa1dd0e62ef83527fd7a"},
                {**runs,"holidays-028":"32840808a9d1baaba757e1e5addf78a365467bbce8e8e4b9b76be6386bae374d"})
    if version==5:
        fixtures,runs=_pins(4)
        return ({**fixtures,"open_polarity.py":"3689d27913852a60fc08eafd74ee73534dee619fbf39c716338050a26a042f1d"},
                {**runs,"theory-025":"a8cba75a1027a7d1b0e73b6374477826400d63db80d2f908f5f2799ce00dbb33"})
    if version==4:
        fixtures,runs=_pins(3)
        return ({**fixtures,"open_locators.py":"8387d2bc6213bebd34d9ab683c470a830348a8763704d168a20f3592615bc5ed"},
                {**runs,"inheritance-024b":"af2aacd6f2cbdf113c8f5aa199e78d71b3d7a7846fc551a0caa0b2be2d0efd3c"})
    require(version==3,"unknown probe generation")
    return ({**CURRENT_FIXTURES, "open_conditions.py":"72a07767fe7ab7ec6c62dd899a1d2c720c155f66c0f36247b07011393922691d"},
            {**CURRENT_RUNS, "inheritance-024":"242459c01c597563e5ed8614dc8ed3569f5126f9a27725df77b77db66f65bfaf"})


def _hash(text):
    return sha256(text.encode("utf8")).hexdigest()


def read_pinned(folder, name, pin):
    raw=checked_path(folder,name).read_bytes()
    if name.endswith(".py"):
        raw=raw.replace(b"\r\n",b"\n")
    require(sha256(raw).hexdigest()==pin,"open fixture changed")
    return raw


def literals(raw, name, *, first=False):
    nodes=[s.value for s in ast.parse(raw).body if isinstance(s,ast.Assign)
           and len(s.targets)==1 and isinstance(s.targets[0],ast.Name) and s.targets[0].id==name]
    require(len(nodes)==1,"unexpected probe assignments")
    node=nodes[0]
    if first:
        require(isinstance(node,(ast.Tuple,ast.List)),"unexpected probe table")
        return [ast.literal_eval(x.elts[0]) for x in node.elts]
    return ast.literal_eval(node)


def _application(files):
    extra=files["open_variants.py"]
    variants=literals(extra,"QUESTIONS")+literals(extra,"EXTRA",first=True)
    mix="\n".join(f"{n}. {variants[i]}" for n,i in enumerate((2,5,6,7,13),1))
    return tuple(literals(files["open_inheritance.py"],"QUESTIONS")
                 +literals(files["open_distinctions.py"],"QUESTIONS")
                 +literals(files["open_distinctions.py"],"PARAPHRASES")
                 +literals(files["open_gazette.py"],"QUESTIONS")+variants+[mix])


def _other_probes(files):
    yield from literals(files["academic_probe.py"],"QUESTIONS")
    for name,keys in (("open_publication_cards.py",("DAY","MISSING","OTHER")),
                      ("citation_check.py",("GOOD","BAD","OTHER","LAWS","CIVIL")),
                      ("sheet_check.py",("NEGATIVE","CIVIL")),
                      ("reasoning_check.py",("AUTHORITY","CIVIL")),
                      ("chat_check.py",("PROMPT",))):
        for key in keys:
            yield literals(files[name],key)
    for name,key in (("chat_check.py","cases"),("reasoning_check.py","SAMPLES"),
                     ("sheet_probe.py","CATEGORIES")):
        for node in ast.walk(ast.parse(files[name])):
            if (isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name)
                    and node.targets[0].id==key and isinstance(node.value,(ast.List,ast.Tuple))):
                for el in node.value.elts:
                    if isinstance(el,(ast.Tuple,ast.List)) and isinstance(el.elts[0],ast.Constant):
                        yield el.elts[0].value


_MARK=re.compile(r"(?:^|(?<=[.!?;:])\s+)[ \t]*(?:(?:câu\s*)?\d{1,2}[.)]|\(\d{1,2}\)|[a-t]\)|[-•](?=\s))(?!\d)[ \t]*",re.M)
_ASK=r"(?:đúng (?:hay |hoặc )?sai|đ s|có đúng không|đúng không|vì sao)"
_REASON=r"(?:và )?(?:hãy )?giải thích(?: vì sao| tại sao)?"
_LEAD=re.compile(r"^(?:hãy )?(?:cho biết )?(?:(?:các )?(?:nhận định|mệnh đề|khẳng định|câu)"
                 r"(?: sau đây| sau| dưới đây| này)? )?"+_ASK+rf"(?: {_REASON})? ")
_TAIL=re.compile(rf" (?:{_ASK}(?: {_REASON})?|{_REASON})$")


def forms(text):
    """Keep negation and conditions. Strip presentation only on token boundaries."""
    require(isinstance(text,str) and len(text)<=100_000,"invalid probe input")
    text=unicodedata.normalize("NFC","".join(c for c in text.casefold()
                                            if unicodedata.category(c)!="Cf"))
    parts=_MARK.split(text)
    require(len(parts)<=513,"too many segments")
    result=set()
    for part in [text,*parts] if len(parts)>1 else [text]:
        token=" ".join(words(part))
        if not token:
            continue
        result.add(token)
        core=_TAIL.sub("",_LEAD.sub("",token))
        if core and core!=token and len(core.split())>=3:
            result.add(core)
    return result


def _masked(key):
    return " ".join(words(fold(key),[]))


def _grams(key):
    seq=key.split()
    return frozenset(tuple(seq[i:i+5]) for i in range(len(seq)-4))


@dataclass(frozen=True,repr=False)
class Registry:
    identity: str
    application: tuple
    exact: frozenset
    masked: frozenset
    raw_inputs: frozenset
    raw_answers: frozenset
    grams: tuple
    posting: dict

    def _suspect(self,key):
        masked=_masked(key)
        if masked in self.masked:
            return True
        for view in (key,masked):
            gs=_grams(view)
            # Posting lists avoid an approximate filter on the quarantine path.
            candidates={n for g in gs for n in self.posting.get(g,())}
            if any(exact_score(gs,self.grams[n])>=POLICY["manual_from"] for n in candidates):
                return True
        return False

    def flags(self,row):
        prompts=[row.get("question",row.get("prompt",""))]
        answers=[row[k] for k in ("answer","chosen","rejected") if k in row]
        for k in ("facts","assumptions","missing"):
            prompts.extend(row.get(k,()))
        uncertain=False
        for text in prompts+answers:
            if _hash(text) in self.raw_inputs or _hash(text) in self.raw_answers:
                return {COPY}
            keys=forms(text)
            if keys & self.exact:
                return {COPY}
            if not uncertain and any(self._suspect(key) for key in keys):
                uncertain=True
        return {REVIEW} if uncertain else set()


@lru_cache(maxsize=2)
def _compile(sources, evidence, version):
    files=dict(sources)
    application=_application(files)
    require(len(application)==163,"application scope")
    if version>=2:
        new=files["open_meaning.py"]
        application+=tuple(literals(new,"CASES",first=True))+(literals(new,"MIX"),)
        require(len(application)==210,"022 application scope")
    if version>=3:
        new=files["open_conditions.py"]
        application+=tuple(literals(new,"CASES",first=True))+(literals(new,"MIX"),)
        require(len(application)==279,"024 application scope")
    if version>=4:
        application+=tuple(literals(files["open_locators.py"],"CASES",first=True))
        require(len(application)==285,"024 locator scope")
    replay_ranges={"meaning-022":(163,210),"inheritance-024":(210,279),"inheritance-024b":(210,285)}
    if version>=5:
        new=files["open_polarity.py"]
        application+=tuple(literals(new,"CASES",first=True))+(literals(new,"MIX"),)
        require(len(application)==322,"025 application scope")
        replay_ranges["theory-025"]=(285,322)
    if version>=6:
        new=files["open_holidays.py"]
        application+=tuple(literals(new,"CASES",first=True))+(literals(new,"MIX"),)
        require(len(application)==359,"028 application scope")
        replay_ranges["holidays-028"]=(322,359)
    if version>=7:
        new=files["open_labor.py"]
        application+=tuple(literals(new,"CASES",first=True))+(literals(new,"MIX"),)
        require(len(application)==438,"029 application scope")
        replay_ranges["labor-history-029"]=(359,438)
    if version>=8:
        new=files["open_scope.py"]
        application+=tuple(literals(new,"CASES",first=True))+(literals(new,"MIX"),)
        require(len(application)==495,"030 application scope")
        replay_ranges["scope-030"]=(438,495)
    inputs,answers=set(),set()
    for name,raw in evidence:
        run=json.loads(raw,object_pairs_hook=unique)
        require(not run["llm"] and not run["release_eligible"],"invalid probe scope")
        records=run.get("prior",[])+run["checks"]
        if name in replay_ranges:
            start,end=replay_ranges[name]
            require([r["input_sha256"] for r in records]==[_hash(q) for q in application[:end]],
                    "application replay changed")
            require([r["input_sha256"] for r in run["before"]]==[_hash(q) for q in application[start:end]],
                    "application baseline changed")
            records.extend(r for r in run["before"] if r["status"]==200)
        if name=="questions-019":
            require([r["input_sha256"] for r in records]==[_hash(q) for q in application[:163]],
                    "application replay changed")
        for r in records+run.get("edge",[]):
            q=r["input_sha256"]
            a=r.get("answer_sha256",r.get("output_sha256"))
            require(all(isinstance(s,str) and re.fullmatch("[a-f0-9]{64}",s) for s in (q,a)),
                    "invalid development digest")
            inputs.add(q)
            answers.add(a)
    prompts=[*application,*_other_probes(files)]
    if version>=6:
        queue=json.loads(files["queue.json"],object_pairs_hook=unique)
        require(len(queue["items"])==24 and not queue["human_verified"],"028 technical prompts")
        prompts.extend(row["question"] for row in queue["items"])
    exact=frozenset(k for q in prompts for k in forms(q))
    masked=frozenset(_masked(k) for k in exact)
    grams=tuple(_grams(k) for k in sorted(exact|masked))
    posting=defaultdict(list)
    for i,gs in enumerate(grams):
        for g in gs:
            posting[g].append(i)
    pins,runs=_pins(version)
    key=_hash(json.dumps(dict(version=version,policy=POLICY,files=pins,runs=runs,
                              tokens=sorted(exact),masked=sorted(masked)),sort_keys=True))
    return Registry(key,application,exact,masked,frozenset(inputs),frozenset(answers),grams,
                    MappingProxyType({k:tuple(v) for k,v in posting.items()}))


def load_registry(*, version=8):
    require(type(version) is int and version in (1,2,3,4,5,6,7,8),"unknown open registry version")
    package=Path(__file__).absolute().parent
    tests=package.parents[2]/"engine/tests/v3_knowledge"
    home=Path.home()/".codex/vietlaw-v3/03-knowledge/evidence"
    pins,runs=_pins(version)

    def folder(name):
        if (version == 7 and name == "open_labor.py") or (2 <= version <= 7 and name == "open_inheritance.py"):
            return home/"scope-030"
        if version>=6 and name=="queue.json":
            return home.parent/"drafts/holidays-028"
        if version==7 and name=="open_publication_cards.py":
            return home/"scope-030"
        if version==6 and name=="open_publication_cards.py":
            return home/"labor-history-029"
        if version<=5 and name in ("open_gazette.py","open_publication_cards.py"):
            return home/"holidays-028"
        if version==1 and name=="open_inheritance.py":
            return home/"meaning-022"
        return tests if name.startswith("open_") else package

    sources=tuple((k,read_pinned(folder(k),k,h)) for k,h in pins.items())
    paths={"scope-030":"scope-030/exposed.json","labor-history-029":"labor-history-029/exposed.json",
           "holidays-028":"holidays-028/exposed.json",
           "theory-025":"theory-025/exposed.json",
           "inheritance-024b":"inheritance-024/bound.json",
           "inheritance-024":"inheritance-024/exposed.json","meaning-022":"meaning-022/exposed.json"}
    results=tuple((k,read_pinned(home,paths.get(k,k+"/live.json"),h)) for k,h in runs.items())
    return _compile(sources,results,version)


def check_entries(entries, report):
    """Hold connected relatives as well as the actual copied rows."""
    try:
        registry=load_registry()
        blocked=set()
        by_key=defaultdict(set)
        keys={}
        for i,row,prove in entries:
            flags=registry.flags(row)
            keys[i]={(k,row[k].casefold()) for k in ("family_id","source_group") if k in row}
            for key in keys[i]:
                by_key[key].add(i)
            if COPY in flags:
                report(i,COPY)
                blocked.add(i)
            elif REVIEW in flags and prove("open_probe_review",registry_sha256=registry.identity,
                                          reason=REVIEW) is not True:
                report(i,REVIEW)
                blocked.add(i)
        queue=list(blocked)
        while queue:
            for key in keys[queue.pop()]:
                for i in by_key.pop(key,set())-blocked:
                    report(i,"OPEN_PROBE_COMPONENT")
                    blocked.add(i)
                    queue.append(i)
        return registry.identity
    except (ValueError,TypeError,KeyError,IndexError,OSError,RecursionError,SyntaxError,AttributeError):
        report(None,"OPEN_PROBE_REGISTRY")
        return None


def diagnostic(*, version=8):
    from .leakage import open_registry
    reg=load_registry(version=version)
    pins,runs=_pins(version)
    rows=open_registry()
    holds=[]
    for r in rows:
        flags=reg.flags(dict(question=r["issue"],facts=[r["graph"]]))
        if flags:
            holds.append(dict(family=r["family_id"],split=r["split"],flags=sorted(flags)))
    return dict(owner="03",registry_sha256=reg.identity,fixtures=pins,runs=runs,
                application_replays=len(reg.application),
                copies_caught=sum(COPY in reg.flags(dict(question=q)) for q in reg.application),
                views=len(reg.exact),input_digests=len(reg.raw_inputs),answer_digests=len(reg.raw_answers),
                registrations=len(rows),by_split=dict(Counter(r["split"] for r in rows)),
                registered_design_holds=holds,actual_golden_rows=0,approved_rows=0,human_reviews=0,
                release_eligible=False,sealed_access=False,legacy_checked=False,
                status="OPEN_DIAGNOSTIC_ONLY")
