"""CPU-only open registration diagnostics and an in-memory custodian interface.

The CLI has no path or corpus argument. Only the 272 *designs* pinned by K08 can
reach it. A future custodian can run custodian_flags inside the isolated area.
No positive release assertion can be obtained from these diagnostics.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations
import json
from math import log, sqrt
from pathlib import Path
import re
import unicodedata

from .families import validate_lock, logical, SEED
from .recovery import require, checked_path, digest, load_json, publish

MASK = "MASKED"
SUSPECT = "MANUAL_REVIEW"
VERSION = "open-registration-004"
K08 = "d30c5385558340c73c47531675918375d71a2542c9c7448f5d8e6539e8ed8114"
POLICY = {"ngram":5, "jaccard":.80, "manual_from":.70, "graph":True, "semantic_review":True,
          "quarantine":"connected component"}
OPEN = frozenset(("development", "train", "validation"))
OPAQUE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}")
NUM = re.compile(r"\d+(?:[.,:/\-]\d+)*")
TOKEN = re.compile(r"[^\W_]+")
FIELDS = ("family_id", "source_group", "variant_root")
BANDS, BAND_SIZE = 32, 4


def _tokens(text):
    require(type(text) is str and len(text) <= 100_000, "invalid text")
    text.encode("utf-8")
    # Removing a format code can rejoin a Vietnamese base and combining tone.
    folded = "".join(c for c in text.casefold() if unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFC", folded)


def words(text, entities=None):
    folded = _tokens(text)
    if entities is None:
        return tuple(TOKEN.findall(folded))
    require(type(entities) is list and len(entities) <= 256, "invalid entities")
    named = []
    for value in entities:
        require(type(value) is str and len(value) <= 256, "oversized entity")
        phrase = tuple(TOKEN.findall(NUM.sub(" numbermask ", _tokens(value))))
        require(phrase, "invalid entity")
        named.append(phrase)
    named.sort(key=lambda x:(-len(x),x))
    seq = TOKEN.findall(NUM.sub(" numbermask ", folded))
    out, i = [], 0
    while i < len(seq):
        for part in named:
            if tuple(seq[i:i+len(part)]) == part:
                i += len(part)
                out.append("<entity>")
                break
        else:
            out.append(seq[i])
            i += 1
    return tuple(out)


def _grams(tokens):
    return frozenset(tokens[i:i+5] for i in range(len(tokens)-4))


def exact_score(left,right):
    intersection = len(left & right)
    return intersection/max(1,len(left)+len(right)-intersection)


def fingerprint(grams):
    """128 deterministic keyed hash functions. Never persist or return private sketches."""
    if not grams:
        return None
    encoded = [b"\0".join(t.encode("utf-8") for t in gram) for gram in grams]
    results = []
    for n in range(BANDS*BAND_SIZE):
        salt = f"VLA03|{SEED}|{n}|".encode("ascii")
        results.append(min(sha256(salt+g).digest()[:8] for g in encoded))
    return tuple(results)


@dataclass(frozen=True, repr=False)
class Prepared:
    tokens: tuple
    masked: tuple
    raw5: frozenset
    masked5: frozenset
    graph: str | None
    identity: tuple


def prepare(row):
    require(type(row) is dict and all(isinstance(row.get(k),str) and OPAQUE.fullmatch(row[k])
            for k in ("id", *FIELDS)), "invalid row identity")
    require(isinstance(row.get("answer"),str) and type(row.get("entities")) is list
            and "question" in row, "missing input")
    _tokens(row["answer"])
    tokens = words(row["question"])
    masks = words(row["question"],row["entities"])
    require(tokens and masks, "empty input")
    graph = None
    if row.get("graph") is not None:
        from .family_graph import graph_key
        graph = graph_key(row["graph"])
    return Prepared(tokens, masks, _grams(tokens), _grams(masks), graph,
                    tuple(row[k].casefold() for k in FIELDS))


def candidates(values):
    bins = defaultdict(list)
    matches = set()
    for index,value in enumerate(values):
        for grams in {value.raw5,value.masked5}:
            sketch = fingerprint(grams)
            if not sketch:
                continue
            for offset in range(0,len(sketch),BAND_SIZE):
                group = bins[offset, sketch[offset:offset+BAND_SIZE]]
                matches.update((other,index) for other in group if other!=index)
                group.append(index)
    return matches


def comparison_flags(a,b):
    flags = set()
    if a.tokens == b.tokens:
        flags.add("EXACT")
    if a.masked == b.masked:
        flags.add(MASK)
    if a.graph and a.graph == b.graph:
        flags.add("GRAPH")
    score = max(exact_score(a.raw5,b.raw5),exact_score(a.masked5,b.masked5))
    if score >= POLICY["jaccard"]:
        flags.add("NEAR")
    elif score >= POLICY["manual_from"]:
        flags.add(SUSPECT)
    return flags


def _audit(rows, num_open, exclusions, approved, *, sketches=True):
    from .rare_overlap import answer_segments, find_overlaps
    require(0 < num_open <= len(rows), "missing rows")
    values = [prepare(r) for r in rows]
    require(len({r["id"].casefold() for r in rows}) == len(rows), "duplicate ID")
    require(all(r.get("split") in {"test","holdout","blind","legacy","safety"}
                for r in rows[num_open:]), "unexpected custody role")
    require(all(r.get("split") in OPEN for r in rows[:num_open]), "unexpected split")
    lsh = candidates(values) if sketches else set()
    exclusions = {} if exclusions is None else exclusions
    approved = set() if approved is None else approved
    require(type(exclusions) is dict and all(type(k) is int and 0<=k<len(rows)
            and type(v) is list for k,v in exclusions.items()), "invalid exclusions")
    require(type(approved) in (set, frozenset), "invalid digest registry")
    answers = [r["answer"] for r in rows]
    overlap = find_overlaps(answers, exclusions, approved, open_count=num_open)
    exact_answers = [tuple(answer_segments(answer,exclusions.get(i,[]),approved))
                     for i,answer in enumerate(answers)]
    parent = list(range(len(rows)))
    stats, pairs_by_split = Counter(), Counter()
    marks, lsh_hits = defaultdict(set), 0

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def connect(i,j):
        a,b = root(i),root(j)
        parent[max(a,b)] = min(a,b)

    for i,j in combinations(range(len(rows)),2):
        a,b = values[i],values[j]
        private = j >= num_open
        across = (i < num_open <= j or rows[i].get("split") != rows[j].get("split"))
        if across and not private:
            pairs_by_split["/".join(sorted([rows[i]["split"],rows[j]["split"]]))] += 1
        causes = comparison_flags(a,b)
        if exact_answers[i] and exact_answers[i] == exact_answers[j]:
            causes.add("ANSWER_EXACT")
        if (i,j) in overlap:
            causes.add("ANSWER_RARE")
        same_family = a.identity[0] == b.identity[0]
        same_keys = {field.upper() for field,x,y in zip(FIELDS,a.identity,b.identity,strict=True) if x==y}
        if same_keys or causes:
            connect(i,j)
        if same_family and not across:
            # Valid co-located variants are expected to share structure.
            causes &= {"EXACT"}
            if a.identity != b.identity:
                causes.add("CONFLICTING_ORIGIN")
        else:
            causes.update(same_keys)
        if not causes:
            continue
        if (i,j) in lsh and causes & {"NEAR", SUSPECT}:
            lsh_hits += 1
        if across:
            causes.add("CROSS_SPLIT")
        if i < num_open <= j:
            causes = {"CUSTODY_OVERLAP"}
        elif private:
            continue
        marks[i].update(causes)
        marks[j].update(causes)
        stats.update(causes)
    clusters = defaultdict(set)
    for i,reasons in marks.items():
        clusters[root(i)].update(reasons)
    held = []
    for i,row in enumerate(rows[:num_open]):
        if root(i) in clusters:
            reasons = clusters[root(i)]
            if "CUSTODY_OVERLAP" in reasons:
                reasons = {"CUSTODY_OVERLAP"}
            held.append(dict(id=row["id"], reasons=sorted(reasons)))
    return dict(all_pairs=len(rows)*(len(rows)-1)//2, split_counts=dict(Counter(r["split"] for r in
                rows[:num_open])), by_split_pairs=dict(sorted(pairs_by_split.items())),
                pairs_by_reason=dict(sorted(stats.items())), minhash_candidates=len(lsh),
                candidate_hits=lsh_hits, components_held=len(clusters),
                quarantined=sorted(held,key=lambda x:x["id"]),
                release_eligible=False,method=dict(POLICY, seed=SEED, bands=BANDS, rows_per_band=BAND_SIZE,
                all_pairs=True, minhash_is_filter=False),
                graph_rows=sum(x.graph is not None for x in values[:num_open]))


def check_open(rows, *, exclusions=None, approved=None):
    """Diagnostics only. Reviewed users supply entity, graph and trusted exclusion metadata."""
    report = _audit(rows,len(rows),exclusions,approved)
    report["review_gaps"] = dict(
        short_prompts=sorted(r["id"] for r in rows if min(len(words(r["question"])),
                             len(words(r["question"],r["entities"]))) < 5),
        missing_graph=sorted(r["id"] for r in rows if r.get("graph") is None),
        missing_answer=sorted(r["id"] for r in rows if not words(r["answer"])))
    return report


def custodian_flags(open_rows,references, *, exclusions=None, approved=None):
    """In-memory only, no logging. Input approval, completeness and custody are external gates.

    Exclusions refer to indices in open_rows followed by references. The result
    never certifies a clean split. An exception or missing reference blocks the gate.
    """
    try:
        require(open_rows and references, "missing")
        rows = list(open_rows) + list(references)
        result = _audit(rows,len(open_rows),exclusions,approved,sketches=False)
        return {x["id"]:x["reasons"] for x in result["quarantined"]}
    except Exception:
        pass
    raise ValueError("invalid custody input") from None


def open_registry():
    base = Path.home() / ".codex/vietlaw-v3"
    path = checked_path(base,"coordination/03/K08/001/receipt.json")
    require(digest(path) == K08, "unexpected K08 receipt")
    receipt = load_json(path)
    pins = {x["path"]:x["sha256"] for x in receipt["outputs"]}
    locks = {}
    for key in ("families.json","rubric.lock","protocol.lock","split.lock"):
        name = "03-knowledge/"+key
        file = checked_path(base,name)
        require(digest(file) == pins[name], "lock changed")
        locks[key] = load_json(file)
    validate_lock(locks)
    require(locks["protocol.lock"]["collision"] == POLICY and
            locks["protocol.lock"]["actual_test_locked"] is False, "wrong method")
    rows = [r for r in locks["families.json"] if r["kind"] == "design"]
    require(len(rows)==272 and all(r["split"] in OPEN for r in rows),"design scope")
    return rows


def article_question(row):
    return row["issue"]+" "+row["graph"]


def _open_views(reg):
    for field in ("issue","graph","combined"):
        rows = []
        for x in reg:
            question = article_question(x) if field == "combined" else x[field]
            rows.append(dict(id=x["family_id"], question=question,entities=[], answer="",
                             split=x["split"], graph=None, **{k:x[k] for k in FIELDS}))
        yield field, rows


def _rank(rows):
    """One cross-split neighbour per open design to triage semantic review.

    TF-IDF word uni/bigrams are a ranking aid, never an acceptance threshold.
    Nothing from a reservation, old exam, private test, answer or key is read.
    """
    features = []
    df = Counter()
    for row in rows:
        seq = words(article_question(row),[])
        tokens = Counter((x,) for x in seq)
        tokens.update(zip(seq,seq[1:]))
        df.update(tokens.keys())
        features.append(tokens)
    vecs = []
    for token in features:
        weighted = {k:(1+log(n))*(1+log((1+len(rows))/(1+df[k]))) for k,n in token.items()}
        length = sqrt(sum(x*x for x in weighted.values()))
        vecs.append({k:v/length for k,v in weighted.items()})
    neighbours = defaultdict(list)
    for i,j in combinations(range(len(rows)),2):
        if rows[i]["split"]==rows[j]["split"]:
            continue
        a,b=vecs[i],vecs[j]
        cosine = round(sum(v*b.get(k,0) for k,v in a.items()),8)
        neighbours[i].append((-cosine,j))
        neighbours[j].append((-cosine,i))
    selected = {}
    for i in range(len(rows)):
        neg, j = min(neighbours[i])
        left,right = sorted((i,j))
        key = (left,right)
        selected[key] = dict(left_id=rows[left]["family_id"],right_id=rows[right]["family_id"],
                             similarity=-neg, status="PENDING_SEMANTIC_REVIEW")
    return sorted(selected.values(),key=lambda r:(-r["similarity"],r["left_id"],r["right_id"]))


def audit_registry(reg):
    require(reg == open_registry(), "incomplete or altered designs")
    # Registration describes issues only. Keep the pinned report schema separate
    # from the row-level annotation/completeness report.
    views = {name:_audit(rows,len(rows),None,None) for name,rows in _open_views(reg)}
    summary = views["combined"]
    flagged = sorted({r["id"] for s in views.values() for r in s["quarantined"]})
    return dict(owner="03",task="K08",status="DIAGNOSTIC_ONLY",version=VERSION,
                registration=K08,design_digest=logical(reg),
                open_designs=len(reg), actual_questions=0, answers=0, blind_checks=0,
                legacy_checks=0, human_reviews=0, grammatical_graphs=0,
                method=summary["method"], all_pairs=summary["all_pairs"],
                split_counts=summary["split_counts"],by_split_pairs=summary["by_split_pairs"],
                views=views, candidates_for_quarantine=flagged,
                manual_pairs=_rank(reg),release_eligible=False,
                limits=["No approved questions, answers, structured relationship graphs or signed dispositions.",
                        "Open issue and graph descriptions only. Numeric masking only on these descriptions.",
                        "Human semantic and origin checks, sealed and historical overlap are pending."])


if __name__ == "__main__":
    report = audit_registry(open_registry())
    path = Path.home()/".codex/vietlaw-v3/03-knowledge/evidence/leakage-004/open.json"
    publish(path,report)
    require(load_json(path)==report,"report drift")
    print(json.dumps(dict(sha256=digest(path),open_designs=report["open_designs"],
                          all_pairs=report["all_pairs"],review_pairs=len(report["manual_pairs"]),
                          flagged=len(report["candidates_for_quarantine"]),release_eligible=False)))
