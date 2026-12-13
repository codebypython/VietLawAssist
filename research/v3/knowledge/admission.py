"""Owner 03, CPU only. Project approved statutory spans into an isolated SQLite slice.

No default verifier, enrollment, inference or publication. The caller supplies the
complete authenticated edition catalogue and freshly resolved policy for each use.
A draft label in either SQLite file never supplies a signature or permission.
"""
from collections import Counter
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
import json
import re

from . import academic, legal
from .academic_crosswalk import canonical_target
from .evidence_lookup import (Authenticate, Citation, Permission, Proof, Request, Version,
                              claim_sha256, lookup)
from .inventory import authorize, static_db
from .recovery import checked_path, digest, load_json, no_links, require


@dataclass(frozen=True)
class Evidence:
    versions: tuple[Version, ...]
    grants: tuple[tuple[Permission, Proof], ...]
    reviews: dict[Citation, tuple[Proof, ...]]
    catalogue: Proof | None
    authenticate: Authenticate | None


@dataclass(frozen=True)
class Binding:
    citation: Citation
    locator: str
    article_digest: str
    normalized_digest: str
    start: int
    end: int
    length: int


def _hash(value):
    return sha256(value.encode("utf-8")).hexdigest()


def _seal(value):
    return sha256(academic.canonical_json(value)).hexdigest()


def bindings(db):
    """Map each K06 source/version and exact structural path to its evidence identity."""
    rows = db.execute("""
        SELECT a.id,a.law_code,a.article_number,c.scope,f.sha256,a.locator,
               a.raw_sha256,a.codepoints,s.unit_kind,s.clause,s.point,
               s.start_cp,s.end_cp,s.raw_sha256,s.canonical_sha256
        FROM article_version a JOIN source f ON f.id=a.source_id
        JOIN comparison c ON c.law_code=a.law_code AND c.article_number=a.article_number
        JOIN source_span s ON s.article_id=a.id
        WHERE s.unit_kind IN ('article','clause','point')
        ORDER BY a.id,s.start_cp,s.end_cp,s.unit_kind
    """)
    result = {}
    for edition,law,number,scope,file_pin,loc,article,length,kind,k,p,start,end,raw,norm in rows:
        require((kind,k is not None,p is not None) in {
            ("article",False,False),("clause",True,False),("point",True,True)},
            "malformed structural coordinate")
        require(type(loc) is str and loc.strip() and all(type(v) is int for v in (start,end,length))
                and 0<=start<end<=length and all(academic._is_sha(h) for h in (article,file_pin,raw,norm)),
                "invalid span metadata")
        path=("article",number)
        if k is not None:
            path+=("clause",k)
        if p is not None:
            path+=("point",p)
        citation=Citation("legal",law,scope,edition,path,file_pin,raw)
        key=(edition,path)
        require(key not in result,"ambiguous version path")
        result[key]=Binding(citation,loc,article,norm,start,end,length)
    expected=db.execute("SELECT count(*) FROM source_span WHERE unit_kind!='lead'").fetchone()[0]
    require(expected==len(result),"unmapped or unsupported span")
    return result


def _check(queries, evidence):
    """A locally stored slice requires both read and store plus its declared action."""
    require(isinstance(evidence,Evidence) and type(queries) is tuple and queries,"empty selection")
    seen=set()
    for q in queries:
        require(type(q) is Request and type(q.citation) is Citation and q.citation.kind=="legal"
                and q.action in ("read","store","distribute","train") and q.destination=="offline",
                "local legal slice only")
        c=q.citation
        require((q.as_of,q.use_on,q.action,q.purpose,q.destination)==
                (queries[0].as_of,queries[0].use_on,queries[0].action,queries[0].purpose,queries[0].destination),
                "mixed slice contexts")
        key=c.source_id,c.scope,c.path
        require(key not in seen,"duplicate target")
        seen.add(key)
        reviewers=evidence.reviews.get(c,())
        for action in dict.fromkeys(("read","store",q.action)):
            decision=lookup(replace(q,action=action),evidence.versions,evidence.grants,reviewers,
                            catalogue=evidence.catalogue,authenticate=evidence.authenticate)
            require(decision.citation==c and decision.code=="MATCHED_EVIDENCE",decision.code)
        version,=(v for v in evidence.versions if v.citation==c)
        require(all(p.principal.casefold()!=version.author_id.casefold() for p in reviewers),
                "author cannot supply an independent review")


def _request_id(q):
    # Date of use is checked afresh on every invocation. The event date never defaults to today.
    return _seal([asdict(q.citation),q.as_of,q.action,q.purpose,q.destination])


def _select(db, queries):
    catalog=bindings(db)
    resolved=[]
    for q in queries:
        c=q.citation
        row=catalog.get((c.edition_id,c.path))
        require(row and row.citation==c,"unbound citation")
        resolved.append((_request_id(q),row))
    return sorted(resolved,key=lambda item:item[0])


def _excerpt(binding, raw):
    require(type(raw) is str and len(raw)==binding.length and _hash(raw)==binding.article_digest,
            "article bytes changed")
    c=binding.citation
    k=c.path[3] if len(c.path)>2 else None
    p=c.path[5] if len(c.path)>4 else None
    spans=[s for s in legal.parse_structure(raw)
           if (s.kind,s.clause,s.point)==(c.path[-2],k,p)]
    require(len(spans)==1 and (spans[0].start,spans[0].end)==(binding.start,binding.end),
            "exact label or extent changed")
    text=raw[binding.start:binding.end]
    require(_hash(text)==c.span_sha256 and _hash(legal.normal(text))==binding.normalized_digest,
            "span digest mismatch")
    return text


def compile_slice(path, metadata, metadata_sha256, requests, evidence, read_article):
    """read_article(edition_id) is only invoked after preflighting the whole selected set."""
    no_links(path)
    if path.exists():
        raise FileExistsError(path)
    _check(requests,evidence)
    with static_db(metadata,metadata_sha256) as (db,_):
        selection=_select(db,requests)
    # Each payload is independently checked, even for two units of the same article.
    entries=[]
    for rid,binding in selection:
        text=_excerpt(binding,read_article(binding.citation.edition_id))
        entries.append((rid,binding,text))
    _check(requests,evidence)

    def populate(out):
        out.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE selection(
                key TEXT PRIMARY KEY, edition TEXT NOT NULL, binding TEXT NOT NULL,
                catalogue TEXT NOT NULL, metadata TEXT NOT NULL, payload_sha TEXT NOT NULL);
            CREATE TABLE body(
                key TEXT PRIMARY KEY REFERENCES selection, excerpt TEXT NOT NULL);
            CREATE VIRTUAL TABLE search USING fts5(
                key UNINDEXED, excerpt, tokenize='unicode61 remove_diacritics 2');
        """)
        cat=claim_sha256("catalogue",evidence.versions)
        for rid,binding,text in entries:
            out.execute("INSERT INTO selection VALUES(?,?,?,?,?,?)",
                        (rid,binding.citation.edition_id,academic.canonical_json(asdict(binding)).decode(),
                         cat,metadata_sha256,_hash(text)))
            out.execute("INSERT INTO body VALUES (?,?)",(rid,text))
            out.execute("INSERT INTO search VALUES (?,?)",(rid,legal.normal(text)))
        out.execute("INSERT INTO search(search) VALUES ('integrity-check')")
        require(out.execute("SELECT key,excerpt FROM search ORDER BY key").fetchall()==
                [(key,legal.normal(text)) for key,_,text in entries],"FTS projection changed")
        _check(requests,evidence)

    academic._build_db(path,populate)
    return digest(path)


def search(path, pin, query, requests, evidence, *, limit=10):
    """Re-check complete use rights, review and version on every read, including after revocation."""
    require(type(limit) is int and 1<=limit<=50 and type(query) is str,"query parameters")
    _check(requests,evidence)
    keys={_request_id(q):q.citation for q in requests}
    terms=re.findall(r"[^\W_]+",legal.normal(query)[:500])[:20]
    if not terms:
        return []
    with static_db(path,pin) as (db,_):
        cat=claim_sha256("catalogue",evidence.versions)
        ids=list(db.execute("SELECT key,edition,catalogue,payload_sha FROM selection"))
        require(len(ids)==len(keys) and all(k in keys and (ed,version,raw)==
                (keys[k].edition_id,cat,keys[k].span_sha256) for k,ed,version,raw in ids),
                "slice does not match authorized requests")
        rows=[]
        for key,text in db.execute("""
            SELECT b.key,b.excerpt FROM search JOIN body b ON b.key=search.key
            WHERE search MATCH ? ORDER BY bm25(search),b.key LIMIT ?
        """,(" AND ".join('"'+word+'"' for word in terms),limit)):
            require(key in keys and _hash(text)==keys[key].span_sha256,"excerpt mismatch")
            rows.append(dict(edition=keys[key].edition_id,path=keys[key].path,text=text))
    _check(requests,evidence)
    return rows


PINS={
    "legal-snapshot/MANIFEST.json":"25d19b62577919eda677ee83fa6abf67b3832ff27ccc02716000ec51cd0d6e2c",
    "academic-snapshot/MANIFEST.json":"62886279bf9c40905706c6bb464a952bd4f71563f5d5d63d898ee7042b57a631",
    "inventory-rights.json":"31bc8a98af22dbae3948a3939e328e5e9f60f55dc4a07589f92b4d0d0b600b3d",
    "drafts/review-legal-002/queue.json":"c58ad95aceddd306a45a423bd7b5c8dfff3c9e05d466691d99cc6be05b32ab9e",
    "drafts/corrections-010/index.json":"329c83ebbda1ec6e9c5ddc32ab00e23fb4664b94ad2d4924fcfe8d2003d96edf",
}


def _pinned(home,key):
    file=checked_path(home,key)
    require(digest(file)==PINS[key],"admission metadata changed")
    return load_json(file)


def verify_extents(base,catalog):
    """Read-only reconciliation against locked original inputs, separate from admission."""
    p18,seed,_=legal.compare(base)
    versions={item["id"]:item for snapshot in (p18,seed) for item in snapshot.articles.values()}
    checked=Counter()
    held=[]
    for binding in catalog.values():
        row=versions[binding.citation.edition_id]
        require(row["source_locator"]==binding.locator,"source path mismatch")
        if row["structure"]=="AMBIGUOUS_STRUCTURE":
            # Preserve only the whole-article match for audit. Compilation still
            # requires unambiguous labels via _excerpt even with signed evidence.
            raw=row["raw"]
            require(binding.citation.path==("article",row["article_number"])
                    and binding.start==0 and binding.end==binding.length==len(raw)
                    and binding.article_digest==binding.citation.span_sha256==_hash(raw)
                    and binding.normalized_digest==_hash(legal.normal(raw)),"unresolved article")
            held.append(row["id"])
        else:
            _excerpt(binding,row["raw"])
        checked[binding.citation.path[-2]]+=1
    require(len(versions)==checked["article"],"incomplete K06 originals")
    return dict(sorted(checked.items())),sorted(held)


def inspect(home):
    """Preflight the two real catalogues using hashes and IDs only. No article or OCR body."""
    law=_pinned(home,"legal-snapshot/MANIFEST.json")
    acad=_pinned(home,"academic-snapshot/MANIFEST.json")
    inv=_pinned(home,"inventory-rights.json")
    queue=_pinned(home,"drafts/review-legal-002/queue.json")["records"]
    corrections=_pinned(home,"drafts/corrections-010/index.json")["rows"]
    by_key={(r["code"],r["article"]):r for r in queue}
    held={(r["basis"]["code"],r["basis"]["article"]) for r in corrections}
    require(len(by_key)==len(queue)==882,"law review coverage")
    sources={r["source_id"]:r for r in inv["sources"]}
    for key in ("F-STATUTES","P18","F-LEARNING","F-STUDY-CONCEPTS","F-CURRICULUM","TEXTBOOK-OCR"):
        require(authorize(sources[key]["rights"],("read","store"),"inventory_metadata"),
                "metadata permission")
    pins={"legal-snapshot/legal.sqlite":law["sqlite_file_sha256"],
          "academic-snapshot/academic.sqlite":acad["files"]["academic.sqlite"]["sha256"]}
    with static_db(checked_path(home,"legal-snapshot/legal.sqlite"),
                   pins["legal-snapshot/legal.sqlite"]) as (db,_):
        versions=legal.verify_projection(db)
        require(db.execute("PRAGMA foreign_key_check").fetchone() is None,"legal FK")
        catalog=bindings(db)
        for source,pin in db.execute("SELECT id,sha256 FROM source"):
            require(sources[source]["sha256"]==pin,"legal source mismatch")
        logical=legal._digest_rows(db,legal._SQL_TABLES[:-5])["sha256"]
        index=legal._digest_rows(db,legal._SQL_TABLES[-5:])["sha256"]
        require((logical,index)==(law["logical_sha256"],law["index_sha256"]),"K06 drift")
        candidates={}
        for row in catalog.values():
            c=row.citation
            target=":".join((c.source_id,*c.path[1::2]))
            candidates.setdefault(target,[]).append(row)
    with static_db(checked_path(home,"academic-snapshot/academic.sqlite"),
                   pins["academic-snapshot/academic.sqlite"]) as (db,_):
        nodes=academic.verify_projection(db)
        require(db.execute("PRAGMA foreign_key_check").fetchone() is None,"academic FK")
        for key,pin,rights in db.execute("SELECT id,sha256,rights_json FROM source"):
            require(pin==sources[key]["sha256"] and json.loads(rights)==sources[key]["rights"],
                    "academic source mismatch")
        hints=list(db.execute("""
            SELECT e.from_id,e.target,e.evidence_sha256,n.row_sha256 FROM academic_law_edge e
            JOIN node n ON e.from_id=n.id WHERE e.relation='teaching_reference' AND e.status='PENDING'
            ORDER BY 1,2
        """))
        require(all(e==r for _,_,e,r in hints),"academic edge and node mismatch")
        refs=list(db.execute("SELECT note_id,target FROM draft_law_reference WHERE status='PENDING' ORDER BY 1,2"))
        notes=list(db.execute("SELECT note_id,node_id FROM draft_node_reference ORDER BY 1,2"))
    links=[]
    for src,target in [(src,t) for src,t,_,_ in hints]+refs:
        code,number,clause,point=canonical_target(target)
        source=by_key.get((code,number))
        rows=candidates.get(target,[])
        issues=["CATALOGUE_UNVERIFIED","RIGHTS_REQUIRED","REVIEW_REQUIRED"]
        if not rows:
            issues.append("EXACT_UNIT_MISSING")
        if (code,number) in held:
            issues.append("CORRECTION_PENDING")
        if source is None or source["alignment"]!="MATCH_NFC_WHITESPACE":
            issues.append("CHECK_OFFICIAL_TEXT")
        if len({item.normalized_digest for item in rows})>1:
            issues.append("VERSION_TEXT_DIVERGENCE")
        links.append(dict(origin=src,target=target,eligible=False,
                          unit="point" if point else "clause" if clause else "article",
                          downstream_notes=[n for n,k in notes if k==src],
                          candidates=[{"version":r.citation.edition_id,"binding":_seal(asdict(r)),
                                       "span":r.citation.span_sha256} for r in rows],issues=issues))
    require(len(hints)==85 and len(refs)==11 and len(catalog)==6426,"scope drift")
    # Verify allowed location metadata only. No PDF, OCR prose, image or chunk export.
    _,pages,ocr=academic._ocr_metadata(academic.OCR_FILE,sources["TEXTBOOK-OCR"]["sha256"],
                                       sources["TEXTBOOK-PDF"]["expected_sha256"])
    geometry=dict(pages=len(pages),spans=ocr["counts"]["spans"],errors=ocr["errors"],
                  pending=ocr["review_counts"].get("pending"),without_printed=ocr["without_printed_number"])
    checked,ambiguous=verify_extents(home.parent,catalog)
    # These are regression dates, never asserted to be legally applicable dates.
    denied=0
    for item in catalog.values():
        q=Request(item.citation,"2026-12-14","2026-12-14","read","inventory_metadata","offline")
        result=lookup(q,(),(),())
        require(result.citation is None and result.code=="CATALOGUE_UNVERIFIED","unexpected evidence")
        denied+=1
    coverage=Counter(issue for l in links for issue in l["issues"])
    reverse={}
    for l in links:
        reverse.setdefault(l["target"],[]).append(l["origin"])
    urgent=[l for l in links if len(l["issues"])>3]
    impacted={n for item in urgent for n in item["downstream_notes"]}
    impacted.update(item["origin"] for item in urgent if item["origin"].startswith("AC-"))
    order=sorted(set(l["target"] for l in urgent),key=lambda t: (
        not any(l["downstream_notes"] or l["origin"].startswith("AC-") for l in urgent if l["target"]==t),t))

    return dict(status="PENDING_REVIEW",train=False,release_eligible=False,human_verified=False,
                inputs={**PINS,**pins},links=links,issues=dict(sorted(coverage.items())),
                verified_extents=checked,review_order=order,impacted_notes=sorted(impacted),
                ambiguous_structure=ambiguous,ocr_metadata=geometry,
                reverse={k:sorted(v) for k,v in sorted(reverse.items())},
                counts=dict(academic_pointers=len(hints),draft_pointers=len(refs),legal_versions=versions,
                            legal_units=len(catalog),academic_nodes=nodes,distinct_targets=len({l["target"] for l in links}),
                            denied_without_evidence=denied,direct_or_indirect_notes=len(impacted),
                            admitted=0),catalogue_digest=_seal([asdict(r) for r in catalog.values()]))


if __name__=="__main__":
    print(json.dumps(inspect(Path.home()/".codex/vietlaw-v3/03-knowledge"),ensure_ascii=False))
