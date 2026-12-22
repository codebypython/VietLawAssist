"""Find conflicting units without conflating P18 keys, printed locators and dates."""
from difflib import SequenceMatcher
from hashlib import sha256
import json
import re

from . import legal, official, source_units
from .recovery import require

PENAL = "135/VBHN-VPQH"
BASE = "64/2025/QH15"
AMENDED = "87/2025/QH15"
# Coverage is intentionally limited to disputed provisions and sibling controls.
SLICE = {
    "BLHS2015": {"134": ("1g",), "138": ("1","2","2a","2b","3"),
                 "174": ("1d","1đ","2d","2đ","2e","2g","3b","4b"), "180": ("2",),
                 "287": ("3b",), "341": ("2c",)},
    "VBQPPL2025": {"54": ("2","2a","2b","2c","2d"), "55": ("3",), "57": ("2",)},
}


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(",",":")).encode()).hexdigest()


def parts(payload, lead):
    if lead is None:
        return None, payload
    require(lead and payload.startswith(lead+" ") and payload[len(lead)+1:].strip(), "unbound repeated lead")
    return lead, payload[len(lead)+1:]


def difference(before, after):
    """Compute changes in normalized codepoints. Include whitespace and punctuation in both hashes."""
    before, after = map(legal.normal, (before, after))
    edits = []
    cursor = 0
    replay = []
    for op,a,b,c,d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        edits.append(dict(op=op, before=[a,b], after=[c,d],
                          old_sha256=official.evidence_hash(before[a:b]),
                          new_sha256=official.evidence_hash(after[c:d])))
        replay.extend((before[cursor:a],after[c:d]))
        cursor = b
    require("".join(replay)+before[cursor:] == after, "delta replay failed")
    if before == after:
        kind = "SAME"
    elif official.compare(after,before)["comparison"] == "DIFF_TONE_PLACEMENT_ONLY":
        kind = "TONE"
    elif re.findall(r"\w+|[^\w\s]", before) == re.findall(r"\w+|[^\w\s]", after):
        kind = "SPACING"
    elif re.findall(r"\d+",before) != re.findall(r"\d+",after):
        kind = "NUMBER"
    elif re.findall(r"\w+",before) == re.findall(r"\w+",after):
        kind = "PUNCTUATION"
    else:
        kind = "TEXT"
    return dict(kind=kind, edits=edits, old_sha256=official.evidence_hash(before),
                new_sha256=official.evidence_hash(after))


def relabel(raw, value):
    """Require exactly one matching sibling inside the original clause. Never relabel the source row."""
    prefix = "[BLHS2015 - Điều 174 - Khoản 1 - Điểm đ]"
    require(value.startswith(prefix), "wrong scope for relabel")
    points = [s.point for s in legal.parse_structure(raw) if s.clause == "1" and s.kind == "point"]
    require("đ" not in points, "existing point cannot be remapped")
    hits = []
    for point in points:
        probe = prefix[:-2]+point+"]"+value[len(prefix):]
        unit = dict(source_unit_id="BLHS2015_D174_K1_P"+point, byte_sha256=official.evidence_hash(probe),
                    point_hint=point, clause="1")
        candidate = source_units.inspect_unit("BLHS2015","174",raw,unit,probe)
        pieces = candidate["proof"]
        full = legal.normal(" ".join(raw[x["start"]:x["end"]] for x in pieces))
        expected = legal.normal(value[len(prefix):])
        # PDF marker 98 precedes the final stop. Keep the extraction hash, even
        # when an independent reading matches after that single layout edit.
        spacing = full.endswith(" .") and full[:-2]+"." == expected
        if candidate["comparison"] == source_units.OK or spacing:
            hits.append(dict(candidate,spacing=spacing))
    require(len(hits) == 1 and hits[0]["point_hint"] == "d", "ambiguous or missing sibling")
    return {k:hits[0][k] for k in ("point_hint","proof","official_combined_sha256","spacing")}


def route(code, article, clause, point, day, authority=None, exception=None, *, pending=None):
    """Candidate document routing for review only. Never certify an actual legal conclusion."""
    require(authority in (None,"other","district") and exception in (None,"none","higher","local")
            and (exception in (None,"none") or authority == "district"), "transition facts")
    require(pending is None or type(pending) is bool, "proceeding status")
    out = dict(law_code=code,article=article,clause=clause,point=point,day=day,
               authority=authority,exception=exception,pending=pending,
               citation_allowed=False, human_verified=False, release_eligible=False)

    def result(branch, reason=None, transition=None):
        return dict(out, branch=branch, decision=reason or branch, transition=transition)

    if (not all(isinstance(x,str) for x in [code,article,clause]) or not re.fullmatch(r"[1-9]\d*",clause)
            or not (point is None or isinstance(point,str) and re.fullmatch(r"[a-zđ]",point))
            or clause+(point or "") not in SLICE.get(code,{}).get(article,())):
        return result("OUTSIDE_SLICE")
    if day is None:
        return result("AS_OF_REQUIRED")
    try:
        legal.civil_date(day)
    except (TypeError,ValueError):
        return result("AS_OF_INVALID")

    if code == "VBQPPL2025":
        if day < "2025-04-01":
            return result("PRIOR_EDITION_REQUIRED", transition="CHECK_ARTICLE_72")
        if day < "2025-07-01":
            branch, start, end, transition = BASE,"2025-04-01","2025-07-01","CHECK_ARTICLE_72"
            if point == "d":
                return result(BASE,"NO_LOCATOR_IN_EDITION",transition)
        else:
            after = day >= "2027-03-01"
            if authority is None:
                transition = "ISSUER_REQUIRED"
            elif authority == "district":
                transition = {"local":"LOCAL_DISAPPLICATION_DATE", "higher":"SUPERIOR_EXCEPTION",
                              None:"EXCEPTION_FACTS_REQUIRED",
                              "none":"DISTRICT_WINDOW_ENDED" if after else "CHECK_PRIOR_BOUNDARY"}[exception]
            else:
                transition = "CHECK_ARTICLE_83" if after else "CHECK_ARTICLE_72"
            if after:
                # No implicit correspondence between 64 and 32 even when numbers coincide.
                return result("SUCCESSOR_REVIEW",transition=transition)
            branch, start, end = AMENDED,"2025-07-01","2027-03-01"
    else:
        # Document examination boundaries, not a declaration of validity for the consolidated text.
        start = "2026-01-01" if article=="134" else "2018-01-01"
        if day < start:
            return result("PRIOR_EDITION_REQUIRED",transition="CHECK_EARLIER_AND_FAVORABLE_RULES")
        branch,end = PENAL,None
        transition = "CHECK_ARTICLE_179" if article == "134" else "CHECK_OFFENCE_DATE_AND_AMENDMENTS"
        if article=="174" and (clause,point)==("1","đ"):
            return result(PENAL,"NO_LOCATOR_IN_EDITION",transition)
        if article=="174" and (clause,point) in {("2","g"),("3","b"),("4","b")}:
            return result(PENAL,"REPEALED_MARKER",transition)
        if article=="134" and pending is not False:
            return result(PENAL,"TRANSITION_FACTS_REQUIRED",
                          "CHECK_ARTICLE_179" if pending else "PROCEEDING_STATUS_REQUIRED")

    gate = "facts" if branch==AMENDED and (not authority or authority=="district") else None
    target = legal.ArticleVersion(f"{branch}:{article}:{clause}:{point}",code,article,clause,point,
                                  start,end,"PENDING_REVIEW","UNCONFIRMED",branch,"REVIEW_ONLY",gate)
    decision = legal.approved_decision([target],law_code=code,article_number=article,clause=clause,
                                       point=point,scope="REVIEW_ONLY",day=day)
    require(decision.version is None and decision.reason in ("REVIEW_REQUIRED","TRANSITION_FACTS_REQUIRED"),
            "review slice cannot answer")
    return result(branch,decision.reason,transition)


def probes():
    cases = []
    for code, articles in SLICE.items():
        dates = (None,"2025-02-29","2025-03-31","2025-04-01","2025-04-02","2025-06-30","2025-07-01",
                 "2025-07-02","2027-02-27","2027-02-28","2027-03-01","2027-03-02") if code=="VBQPPL2025" else (
                 None,"2017-12-31","2018-01-01","2018-01-02","2025-06-30","2025-07-01","2025-07-02",
                 "2025-12-31","2026-01-01","2026-01-02")
        for n,targets in articles.items():
            for label in targets:
                for day in dates:
                    args = (code,n,label[0],label[1:] or None,day)
                    cases.append(route(*args))
                    if code=="VBQPPL2025" and day and day >= "2025-07-01":
                        for actor,exc in [("district","none"),("district","local"),("district","higher"),
                                          ("district",None),("other","none")]:
                            cases.append(route(*args,actor,exc))
                    if n == "134" and day:
                        cases.extend(route(*args,pending=flag) for flag in (True,False))
    return cases


def blank(slot, uid, pin):
    require(slot in ("A","B") and re.fullmatch("[a-f0-9]{64}",pin), "form identity")
    return dict(slot=slot,source_unit_id=uid,basis_sha256=pin,reviewer=None,decision=None,
                edition=None,article=None,clause=None,point=None,page_or_anchor=None,raw_span_sha256=None,
                date_from=None,until_exclusive=None,transition_basis=None,rights_evidence=None,
                reason=None,signed_record_sha256=None,human_verified=False,citation_allowed=False)


def check_blank(item,slot,uid,pin):
    require(fingerprint(item)==fingerprint(blank(slot,uid,pin)), "template changed")
