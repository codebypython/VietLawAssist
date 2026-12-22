"""Compare all P18 units against independently pinned public editions, CPU only."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from . import legal, official, special_laws, subspans
from .recovery import checked_path, digest, load_json, publish, require

SNAPSHOT = "69be6cfd717ba82544bcf5dee790c6e73b6b05aa8c1f04fa4b16ba7eac26dd92"
DRAFT = "c58ad95aceddd306a45a423bd7b5c8dfff3c9e05d466691d99cc6be05b32ab9e"
POINTERS = "e947b05f0ce9cfc46e278e40b30f8a560e6e36050123891dba6b86ebe01d80ff"
OK = "MATCH_NFC_WHITESPACE"


def classify(reference, local):
    return official.compare(reference, local)["comparison"]


def explain_gloss(local, primary):
    """Surface a possible explanatory suffix without deleting it or approving the text."""
    if local == primary:
        return "IDENTICAL"
    match = re.fullmatch(r"(.+?) \([^()\n]{1,100}\)([.;,]?)", local, re.DOTALL)
    if match and match[1] + match[2] == primary:
        return "PARENTHETICAL_ADDITION"
    return "OTHER_DIFFERENCE"


def join_labels(raw):
    """Join detached PDF label and body without moving offsets or joining two labels."""
    return re.sub(r"(?m)^(\d+[a-z]?\.|[a-zđ]\))\n(?=[^\s\d])(?!(?:[a-zđ]\)))", r"\1 ", raw)


def family_check(draft, refs):
    needs = {name for name, r in draft["articles"].items()
             if r["evidence_status"] == "ARTICLE_PIN_MISSING"}
    require(needs == {f"HNGD2014:{n}" for n in (66,131,132)}, "unexpected article gap")
    rows = []
    for n in (66, 131, 132):
        code = "HNGD2014"
        require((code,n) in refs, "missing family evidence")
        source = refs[code, n]
        material = " ".join(source["lines"])
        require(material.strip() and source["location"], "insufficient article proof")
        rows.append(dict(ref=f"{code}:{n}", source_locator=source["location"],
                         normalized_sha256=official.evidence_hash(material),
                         blocks=len(source["lines"]), review="PENDING_REVIEW", citation_allowed=False))
    return rows


def supplement(base):
    path = checked_path(base, "03-knowledge/evidence/inheritance-003/audit.json")
    pin = digest(path)
    require(pin == "385859850f5fb36f8273c6dc0f6da0de990344d3634cddf57c7fc31fc68f4f8f", "K02 map drift")
    prior_inputs(base)
    code = "HNGD2014"
    refs, info = other_refs(code, [66,131,132],
                            "c84963ec94d120bb78244100cadc70f062d517d1a86f21e90efd49291d68df9e")
    draft = load_json(path)
    rows = family_check(draft, refs)
    require(len(draft["articles"]) == 27 and len(draft["cases"]) == 5, "K02 scope")
    return dict(task="K02", owner="03", utc=datetime.now(timezone.utc).isoformat(),
                status="PENDING_REVIEW", release_eligible=False, mapping_sha256=pin,
                source=info, rows=rows, counts=dict(articles=27, prior=24, additional=len(rows),
                                                   citations_allowed=0),
                limits=["Bản ban hành 52/2014/QH13. Cần kiểm các sửa đổi, Điều 131, 132 và ngày liên quan.",
                        "Điều 66 liên quan phân định tài sản. Không suy ra người thừa kế hay phần được hưởng."])


def inspect_unit(code, number, raw, unit, value):
    require(official.evidence_hash(value) == unit["byte_sha256"], "altered source unit")
    spans = legal.parse_structure(raw)
    label = unit["clause"]
    point = unit["point_hint"]
    result, proof = legal.align_unit(raw, spans, value, code, number, label, point)
    if result == "LABEL_MATCH_BODY_DIFF" and label == "0" and point is None and not proof:
        if len(spans) == 1:
            proof = [legal._unit_span(raw, 0, len(raw), "article")]
        elif spans[1].kind == "lead":
            proof = [legal._unit_span(raw, spans[1].start, spans[1].end, "lead")]
    signal = "NO_EXACT_LOCATOR"
    candidate = None
    if proof:
        for item in proof:
            start, stop = item["start"], item["end"]
            require(0 <= start < stop <= len(raw) and
                    official.evidence_hash(raw[start:stop]) == item["raw_sha256"], "invalid offsets")
        combined = legal.normal(" ".join(raw[x["start"]:x["end"]] for x in proof))
        candidate = official.evidence_hash(combined)
        payload = legal.normal(value.split("]", 1)[1])
        signal = classify(combined, payload)
        if result.endswith("EQUIVALENT"):
            require(signal == OK, "alignment contradicts text")
    return dict(law_code=code, article=number, source_unit_id=unit["source_unit_id"],
                unit_sha256=unit["byte_sha256"], clause_label=label, point_hint=point,
                alignment=result, proof=proof, official_combined_sha256=candidate,
                comparison=signal, citation_allowed=False, review="PENDING_REVIEW")


def summarize(rows, article_count):
    require(len(rows) == len({r["source_unit_id"] for r in rows}) == 2280, "unit inventory")
    grouped = defaultdict(list)
    for r in rows:
        require(r["citation_allowed"] is False and r["review"] == "PENDING_REVIEW", "claim")
        grouped[r["law_code"], r["article"]].append(r)
    require(len(grouped) == article_count == 714, "article inventory")
    return dict(units=len(rows), articles=len(grouped), citations_allowed=0,
                counts=dict(Counter(r["comparison"] for r in rows)),
                aligned_articles=sum(all(r["comparison"] == OK for r in unit_rows)
                                     for unit_rows in grouped.values()),
                composite_spans=sum(len(r["proof"]) == 2 for r in rows),
                by_code={code: dict(Counter(r["comparison"] for r in rows if r["law_code"] == code))
                         for code in sorted({r["law_code"] for r in rows})})


def other_refs(code, needed, expected):
    require(code in ("BLLD2019", "VBQPPL2025", "HNGD2014"), "unexpected source")
    doc = special_laws.DOCUMENTS[code]
    page = special_laws.download(doc.url)
    if code in {"BLLD2019", "HNGD2014"}:
        fragment, items = special_laws.capture(page, doc.title, doc.articles)
        parser = official.ParagraphParser()
    else:
        fragment, items = special_laws.capture_gov(page, doc.number, doc.articles)
        parser = special_laws.GovernmentParser()
    fingerprint = official.evidence_hash(fragment)
    require(fingerprint == expected, "special law changed")
    parser.feed(fragment)
    parser.close()
    parser.finish()
    result = {}
    for n in needed:
        item = items[n]
        start, = (i for i, p in enumerate(parser.paragraphs) if p == item.heading)
        data = []
        for i, p in enumerate(parser.paragraphs[start+1:], start+1):
            if p.text.startswith(official.RATIFICATION):
                break
            if code in {"BLLD2019", "HNGD2014"}:
                if p.classes & official.SUBDIVISIONS or "prov-article" in p.classes and (
                        special_laws.HEADING.fullmatch(p.text)):
                    break
            elif p.classes & {"h2", "h3", "h4", "h5"}:
                if p.text.startswith("Chương ") or special_laws.HEADING.fullmatch(p.text):
                    break
                continue
            if p.text:
                data.append((i+1, p))
        lines = [p.text for _, p in data]
        require(" ".join(lines) == item.text and [p.id for _, p in data] == item.paragraph_ids,
                "unexpected subdivisions")
        result[code, n] = subspans.reference(lines, dict(
            heading_ordinal=start+1, heading_html_id=item.heading.id,
            heading_sha256=official.evidence_hash(item.heading.text),
            paragraph_ordinals=[i for i, _ in data]))
    return result, dict(url=doc.url, edition=doc.number, fragment_sha256=fingerprint)


def prior_inputs(base):
    root = base / "03-knowledge"
    plan = load_json(base / "02-planning/OWNERSHIP.json")
    legal._verified_prerequisites(base, Path(plan["roots"]["foundation"]))
    prior = {}
    for name, pin in [("legal-snapshot/legal.sqlite", SNAPSHOT),
                      ("drafts/review-legal-002/queue.json", DRAFT),
                      ("evidence/subspans-003/audit.json", POINTERS),
                      ("evidence/special-laws/audit.json", subspans.PINS["special-laws/audit.json"])]:
        path = checked_path(root, name)
        require(digest(path) == pin, "changed metadata")
        if name.endswith("json"):
            prior[name] = load_json(path)
    return prior


def local_units(base):
    file = checked_path(base, legal.P18)
    ledger = checked_path(base, "03-knowledge/legal-snapshot/legal.sqlite")
    with closing(legal._safe_db(file, legal.P18_SHA)) as db, closing(
            legal._safe_db(ledger, SNAPSHOT)) as local:
        for con in (db, local):
            con.execute("PRAGMA query_only=ON")
            require(con.execute("PRAGMA quick_check").fetchall() == [("ok",)] and
                    not con.execute("PRAGMA foreign_key_check").fetchone(), "sqlite consistency")
        metadata = local.execute("""
            SELECT v.law_code,v.article_number,u.source_id,u.clause,u.point_hint,u.raw_sha256
            FROM p18_source_unit u JOIN article_version v ON u.article_id=v.id
            WHERE v.source_id='P18' ORDER BY u.ordinal
        """).fetchall()
        originals = db.execute("""
            SELECT law_code,article_number,clause_number,clause_id,content
            FROM article_clauses ORDER BY article_id,rowid
        """).fetchall()
    require(len(metadata) == len(originals) == 2280, "row count")
    for (code, number, source, clause, point, pin), (law, article, label, unit_id, raw) in zip(
            metadata, originals, strict=True):
        require((law, str(article), str(label), unit_id) == (code, number, clause, source)
                and official.evidence_hash(raw) == pin, "unit drift")
        yield code, number, dict(clause=clause, point_hint=point, source_unit_id=source,
                                 byte_sha256=pin), raw


def discrepancy_types(base, references, prior):
    material = official.source_data(base)["F-STATUTES"]
    flags = []
    for row in prior["rows"]:
        if not row["target"].startswith("BLHS2015:"):
            continue
        code, number = row["target"].split(":")[:2]
        key = code, int(number)
        proof = row["comparisons"][0]
        require(proof["source_id"] == "F-STATUTES", "unexpected source")
        original = material[key][proof["start_cp"]:proof["end_cp"]]
        span = row["official"]
        public = " ".join(references[key]["lines"])[span["start_cp"]:span["end_cp"]]
        require(official.evidence_hash(original) == proof["raw_sha256"] and
                official.evidence_hash(public) == span["sha256"], "unbound comparison")
        flags.append(dict(target=row["target"], pointer_id=row["pointer_id"],
                          comparison=proof["comparison"], review="PENDING_REVIEW",
                          signal=explain_gloss(legal.normal(original), public)))
    return flags


def run(base):
    prior = prior_inputs(base)
    pins = {(r["code"],int(r["article"])):r["official_normalized_sha256"]
            for r in prior["drafts/review-legal-002/queue.json"]["records"]}
    expected = {r["code"]: r.get("fragment_sha256")
                for r in prior["evidence/special-laws/audit.json"]["documents"]}
    originals = list(local_units(base))
    required = defaultdict(set)
    for code, number, _, _ in originals:
        required[code].add(int(number))
    require({k:len(v) for k,v in required.items()} ==
            {"BLDS2015":689,"BLHS2015":17,"BLLD2019":1,"VBQPPL2025":7}, "wrong scope")
    refs, sources, locations, rows = {}, {}, {}, []
    for code, needed in sorted(required.items()):
        if code == "BLDS2015":
            extracts, info = subspans.fetch_html(code, needed)
        elif code == "BLHS2015":
            extracts, info = subspans.fetch_pdf(needed | {10,11,14,15,16})
        else:
            extracts, info = other_refs(code, needed, expected[code])
        print(json.dumps(dict(source=code, articles=len(needed))))
        refs.update(extracts)
        sources[code] = info
        for n in needed:
            item = extracts[code, n]
            text = join_labels("\n".join(item["lines"]))
            fingerprint = official.evidence_hash(legal.normal(text))
            require(fingerprint == pins[code, n], "different official body")
            locations[f"{code}:{n}"] = dict(location=item["location"],
                                            article_sha256=fingerprint,
                                            block_text_sha256=official.evidence_hash(text))
    for code, number, unit, value in originals:
        lines = refs[code, int(number)]["lines"]
        rows.append(inspect_unit(code, number, join_labels("\n".join(lines)), unit, value))
    signals = discrepancy_types(base, refs, prior["evidence/subspans-003/audit.json"])
    require(digest(base / legal.P18) == legal.P18_SHA, "P18 changed")
    prior_inputs(base)
    return dict(owner="03", task="K06", status="PENDING_REVIEW", release_eligible=False,
                utc=datetime.now(timezone.utc).isoformat(), sources=sources,
                input_pins=dict(p18=legal.P18_SHA,metadata=SNAPSHOT,pointers=POINTERS,queue=DRAFT),
                counts=summarize(rows,len(locations)), locations=locations,
                teaching_differences=signals, rows=rows,
                limits=["Offsets [start,end) in Unicode codepoints in the NFC block text joined with LF.",
                        "NFC block per paragraph or PDF line. LF after an isolated label is replaced by one space per join_labels. Repeated lead-ins stay separate.",
                        "Clause zero and labels on unnumbered material are P18 conventions only.",
                        "Public editions vary in time. No rights or legal clearance is inferred.",
                        "An explanatory suffix can still require substantive legal review."])


if __name__ == "__main__":
    base = Path.home() / ".codex/vietlaw-v3"
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--family-supplement", action="store_true")
    args = parser.parse_args()
    if args.family_supplement:
        data = supplement(base)
        file = base / "03-knowledge/evidence/source-units-003/family.json"
        publish(file, data)
        require(load_json(file) == data, "family readback")
        print(json.dumps(dict(sha256=digest(file), counts=data["counts"])))
        raise SystemExit(0)
    data = run(base)
    path = base / "03-knowledge/evidence/source-units-003/audit.json"
    publish(path, data)
    require(load_json(path) == data, "readback")
    print(json.dumps(dict(sha256=digest(path), counts=data["counts"])))
