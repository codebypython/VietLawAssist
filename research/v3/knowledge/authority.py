"""Offline replay of the priority review, including all control paragraphs."""
from collections import defaultdict
import json
from pathlib import Path

from . import corrections, legal, official, source_units, labor_structure, penal_priority
from .recovery import checked_path, digest, load_json, require

PINS = {
    "evidence/official-recheck/official-evidence.json": "3741bedac8367cf1b5e49a7377c1c7feff438665e58f4278309109f86b6a0ff5",
    "evidence/source-units-003/audit.json": "f5d390254428a7e8c3449a8e44c563d11771fc8112f8e42f33cdb42bdad899c1",
    "drafts/corrections-010/index.json": "329c83ebbda1ec6e9c5ddc32ab00e23fb4664b94ad2d4924fcfe8d2003d96edf",
    "evidence/admission-015/audit.json": "4cbcf02f800db9a23124166588112f9aaf385eaeef5181847f5a3f39aea6fa25",
    "evidence/authority-016/vbpl.json": "376b92a0ca8c449e3fbced385a77045d9e75221e39d55c8ca53a0cae66240ac3",
}
NUMBERS = (22, 23, 24, 320, 321, 330, 423, 424, 425, 426)
CODE = "BLDS2015"
TONE = "DIFF_TONE_PLACEMENT_ONLY"
CLOSED = dict(human_verified=False, citation_allowed=False, train=False, release_eligible=False)


def _locked(home, name):
    path = checked_path(home, name)
    require(digest(path) == PINS[name], "review input drift")
    return load_json(path)


def compare_body(left, right, official_normalized_sha):
    """Compare codepoint ranges in NFC with whitespace collapsed. No implicit approval."""
    if not left.strip() or not right.strip() or official.evidence_hash(legal.normal(right)) != official_normalized_sha:
        raise ValueError("missing or changed reference")
    delta = corrections.difference(left, right)
    if delta["kind"] not in ("SAME", "TONE"):
        raise ValueError("non-editorial delta")
    if delta["kind"] == "TONE":
        # Token equivalence alone can disguise a simultaneous punctuation spacing edit.
        a, b = legal.normal(left), legal.normal(right)
        if len(a) != len(b) or any((x.isspace() or y.isspace()) and x != y for x, y in zip(a, b)):
            raise ValueError("compound spacing change")
    return delta


def _compare_unit(number, witness, unit, raw, prior, suggestion, loc):
    actual = source_units.inspect_unit(CODE, str(number), witness, unit, raw)
    require(actual == prior and actual["proof"], "unit binding drift")
    body = " ".join(witness[x["start"]:x["end"]] for x in actual["proof"])
    delta = compare_body(raw.split("]", 1)[1], body, actual["official_combined_sha256"])
    kind = "CONTROL"
    if delta["kind"] == "TONE":
        require(suggestion and actual["comparison"] == TONE, "missing proposed change")
        cand = suggestion["candidate"]
        require(suggestion["basis"]["location"] == loc and cand["proof"] == actual["proof"]
                and cand["block_sha256"] == loc["block_text_sha256"]
                and cand["combined_sha256"] == delta["new_sha256"]
                and suggestion["basis"]["unit_sha256"] == unit["byte_sha256"]
                and not suggestion["citation_allowed"], "detached change")
        kind = cand["change"]
    else:
        require(not suggestion and actual["comparison"] == "MATCH_NFC_WHITESPACE", "unexpected control")
    return dict(id=actual["source_unit_id"], clause=unit["clause"], point=unit["point_hint"],
                p18_sha256=unit["byte_sha256"], proof=actual["proof"], delta=delta, change=kind, **CLOSED)


def civil_check(home):
    old, audit, queue, admission, fresh = (_locked(home, name) for name in PINS)
    targets = [s for s in admission["review_order"] if s.startswith(CODE + ":")]
    require(targets == [f"{CODE}:{n}" for n in NUMBERS], "review order")
    vbpl = old["official_html"]["VBPL-95942"]
    origin = audit["sources"][CODE]
    require(vbpl["url"] == origin["url"] == official.BLDS_HTML
            and fresh["source"]["url"].split("?")[0] == official.BLDS_HTML
            and vbpl["fragment_sha256"] == origin["fragment_sha256"] == fresh["source"]["fragment_sha256"]
            and origin["edition"] == fresh["source"]["edition"] == "91/2015/QH13"
            and origin["articles"] == fresh["source"]["articles"] == 689, "source binding")
    primary = {int(r["article"]): r for r in old["rows"] if r["code"] == CODE}
    recent = {r["article"]: r for r in fresh["capture"]}
    require(tuple(recent) == NUMBERS and len(fresh["capture"]) == len(NUMBERS), "capture coverage")
    prior = {r["source_unit_id"]: r for r in audit["rows"]}
    pending = {r["basis"]["source_unit_id"]: r for r in queue["rows"]}
    sources = official.source_data(home.parent)
    blocks = defaultdict(list)
    for code, n, unit, raw in source_units.local_units(home.parent):
        if code == CODE and int(n) in NUMBERS:
            blocks[int(n)].append((unit, raw))
    rows = []
    for n in NUMBERS:
        meta = primary[n]
        loc = audit["locations"][f"{CODE}:{n}"]
        left, right = (sources[k][CODE, n] for k in ("P18", "F-STATUTES"))
        ids = meta["location"]["body_paragraphs"]
        require(meta["official_source"] == "VBPL-95942"
                and loc["location"] == recent[n]["location"]
                and meta["location"]["heading_html_id"] == loc["location"]["heading_html_id"]
                and [x["ordinal_after_heading"] for x in ids] == list(range(1, len(ids) + 1))
                and len(ids) == len(loc["location"]["paragraph_ordinals"]) == len(right.splitlines())
                and loc["block_text_sha256"] == official.evidence_hash(right) == recent[n]["block_sha256"]
                and loc["article_sha256"] == meta["official_normalized_sha256"] == recent[n]["normalized_sha256"],
                "official article or paragraph receipt")
        delta = compare_body(left, right, loc["article_sha256"])
        require(delta["kind"] == "TONE" and meta["comparisons"] == {
            "F-STATUTES": official.compare(right, right), "P18": official.compare(right, left)
        }, "article comparison")
        items = []
        for unit, raw in blocks[n]:
            uid = unit["source_unit_id"]
            items.append(_compare_unit(n, right, unit, raw, prior[uid], pending.get(uid), loc))
        changed = sum(x["change"] != "CONTROL" for x in items)
        require(changed and len(items) == sum(r["law_code"] == CODE and r["article"] == str(n)
                                             for r in audit["rows"]), "source unit count")
        rows.append(dict(target=f"{CODE}:{n}", location=loc, body_paragraphs=ids,
                         alignment=TONE, delta=delta, units=items, differences=changed,
                         controls=len(items)-changed, **CLOSED))
    return dict(rows=rows, changed=sum(r["differences"] for r in rows),
                controls=sum(r["controls"] for r in rows), source=fresh["source"],
                normalized_offsets="NFC plus collapsed spaces, half-open codepoints",
                proof_offsets="original VBPL paragraph block, half-open codepoints", **CLOSED)


def assemble(home, workspace):
    civil = civil_check(home)
    penal = penal_priority.assemble(home.parent, workspace)
    labor = labor_structure.assemble(home, workspace)
    order = _locked(home, "evidence/admission-015/audit.json")["review_order"]
    require(set(order) == {r["target"] for r in civil["rows"]} | set(penal["admission_priority"])
            and len(order) == 16 and not any(r["release_eligible"] or r["human_verified"]
                                            for r in (civil, penal, labor)), "priority boundary")
    return dict(owner="03", status="PENDING_REVIEW", rights="UNCONFIRMED", pins=PINS,
                order=order + [labor["article_id"]], civil=civil, penal=penal, labor=labor, **CLOSED)


if __name__ == "__main__":
    print(json.dumps(assemble(Path.home()/".codex/vietlaw-v3/03-knowledge", Path.cwd()),
                     ensure_ascii=False, sort_keys=True, allow_nan=False))
