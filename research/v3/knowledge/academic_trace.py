"""Reconcile versioned academic *metadata* with the local V2 index, without copying prose."""
from collections import defaultdict
from contextlib import ExitStack
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re

from .academic import SOURCE_FILES, _hash
from .course_chat import DB_PIN
from .inventory import SourceChanged, authorize, static_db, verify_sha
from .recovery import checked_path, finite, load_json, no_links, require, unique

DB = "evidence/P0.3/default-2-temp/v2_runtime_data0/vietlaw_v2.db"
CATALOG = "academic-snapshot/academic.sqlite"
CAT_PIN = "a071516fc7184c6b499b137e4738f428674da27afe0fbf91f847386f971a5278"
SPEC_PIN = "62886279bf9c40905706c6bb464a952bd4f71563f5d5d63d898ee7042b57a631"
SEED_PIN = "045baefa097fcd732a22b678f9ea0f5adb9cd8c1add52215670dd68b5b3ecd19"
DRAFT = "drafts/academic-012"
# Topic correspondences for review only, ordered by the pinned inventory's /units/N.
# No corresponding lesson is preferable to an invented page or a fabricated match.
TOPICS = {
    1:"2.2.1",3:"1.1 1.2",4:"1.1.1.1",5:"1.1.1.2 1.1.1.3",6:"1.1.2.1 1.1.2.2",
    7:"1.1.1.1",8:"1.2.1 1.2.4",9:"1.1.1.1",10:"1.1.1.2",11:"1.1.1.3",12:"1.1.2.1",13:"1.1.2.2",
    16:"2.4.1.2",17:"2.2.1",18:"2.1 2.2.2",19:"2.1.1 2.1.2 2.1.3",21:"2.1.4 2.2.2",
    22:"2.2.2",23:"1.2.4",24:"1.2.4",25:"1.2.4",26:"1.2.4",27:"1.2.4",28:"1.2.4",
    29:"4.5",30:"2.4.1.2",31:"2.2.1 2.3.2",32:"2.2.1",33:"2.3.2",34:"2.1.2",
    35:"2.1.3",37:"2.1.4 2.2.2",38:"3.2.2",39:"4.5",40:"2.3.1 2.3.1.5",
    41:"2.3.1",42:"2.3.1.5",43:"2.2.1",44:"2.2.1",45:"2.3.1 2.3.1.1 2.3.1.2 2.3.1.3 2.3.1.4",
    46:"2.3.1.5",47:"3.2.2",48:"2.4.1.2 2.4.2.2",49:"2.4.1 2.4.2",50:"2.4.1.2",51:"2.4.1.2",
    52:"2.3.2",53:"2.4.1.1",54:"2.4.1.2",55:"2.4.1.2",56:"2.4.1.2",
    57:"4.1.4.2 4.4.2 4.3.2 4.5",58:"4.4.2.3",59:"4.3 4.5",60:"2.4.2.1 2.4.2.2",
    63:"3.2.1 3.2.3 3.2.6 3.2.7",64:"3.1",65:"3.2.1 3.2.4",66:"3.2 3.3",
    69:"7.1 7.2",70:"7.1 7.2",
}
# Inclusive one-based line numbers within the local V2 record, never PDF pages.
PASSAGES = {
    "TH_CH01_SEC01_STATE_ORIGIN":(1,11), "TH_CH01_SEC02_STATE_NATURE":(1,7),
    "TH_CH01_SEC04_STATE_FUNCTIONS":(1,5), "TH_CH01_SEC05_STATE_FORMS":(1,8),
    "TH_CH03_SEC01_LAW_ORIGIN_NATURE":(5,7), "TH_CH03_SEC02_LAW_ATTRIBUTES":(1,9),
    "TH_CH03_SEC03_LAW_AND_MORALS":(1,20), "TH_CH04_SEC01_QPPL_STRUCTURE":(1,12),
    "TH_CH04_SEC02_QPPL_EXPRESSION":(1,5), "TH_CH04_SEC03_QHPL_ELEMENTS":(1,11),
    "TH_CH04_SEC04_LEGAL_EVENTS":(1,8), "TH_CH05_SEC01_LAW_IMPLEMENTATION":(1,17),
    "TH_CH05_SEC02_VPPL_SIGNS":(1,9), "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS":(1,16),
    "TH_CH05_SEC04_ERROR_CLASSIFICATION":(1,16),
}


def _sha(s):
    return sha256(s.encode("utf8")).hexdigest()


def classify(a,b):
    if a==b:
        return "EXACT"
    # Match the four observed spelling changes only. Do not strip all Vietnamese accents.
    key = {"họat":"hoạt","Họat":"Hoạt","HÒAN":"HOÀN","hòan":"hoàn",
           "tóan":"toán","TÓAN":"TOÁN","TÒAN":"TOÀN"}
    adjusted = re.sub(r"\w+", lambda m:key.get(m[0],m[0]),a)
    return "TONE_POSITION" if adjusted==b else "HOLD"


def span(code,text):
    if code not in PASSAGES:
        return None
    start,end=PASSAGES[code]
    lines=text.splitlines(keepends=True)
    require(1<=start<=end<=len(lines),"line range")
    left=sum(map(len,lines[:start-1]))
    right=sum(map(len,lines[:end]))
    require(0<=left<right<=len(text) and text[left:right].strip(),"empty span")
    return dict(first_line=start,last_line=end,offset_unit="unicode_codepoint",
                start=left,end_exclusive=right,raw_sha256=_sha(text[left:right]))


def _pinned_json(path, expected):
    no_links(path)
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise SourceChanged(f"source digest mismatch: {path.name}")
    require(b"\r" not in raw, "non-LF JSON")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_float=finite,
                      parse_constant=lambda _: require(False, "nonfinite number"))


def _runtime_rows(db):
    rows = {}
    for code, chapter, title, body in db.execute(
        "SELECT chunk_id, chapter_number, section_title, content FROM textbook_chunks"
    ):
        require(code not in rows and title and body, "invalid study entry")
        rows[code] = chapter, title, body
    require(len(rows) == 71 and PASSAGES.keys() <= rows.keys(), "course inventory")
    return rows


def _card(code, chapter, title, body):
    return dict(chapter=chapter, title_sha256=_sha(title), raw_sha256=_sha(body),
                source_id=code, version=DB_PIN, span=span(code, body))


def _require_metadata(ac):
    for source_id in ("F-CURRICULUM", "F-LEARNING", "F-STUDY-CONCEPTS"):
        entry = ac.execute("SELECT rights_json FROM source WHERE id = ?", (source_id,)).fetchone()
        require(entry is not None, "missing metadata permission")
        policy = json.loads(entry[0], object_pairs_hook=unique)
        require(isinstance(policy, dict) and authorize(policy, ("read", "store"), "inventory_metadata"),
                "metadata permission changed")


def cards(home):
    path = checked_path(home, DB)
    with ExitStack() as inputs:
        ac, _ = inputs.enter_context(static_db(checked_path(home, CATALOG), CAT_PIN))
        _require_metadata(ac)
        db, _ = inputs.enter_context(static_db(path, DB_PIN))
        registry = {code: _card(code, *row) for code, row in _runtime_rows(db).items()}
    return registry


def identify(doc,registry):
    version=registry.get(doc.doc_id)
    require(version and doc.doc_type=="textbook" and doc.is_active and doc.chapter_number==version["chapter"]
            and _sha(doc.title)==version["title_sha256"] and _sha(doc.content)==version["raw_sha256"],
            "changed academic hit")
    return {**version, "source_type":"local_study", "legal_authority":False,
            "human_verified":False, "page_verified":False}


def assemble(home,workspace):
    dbfile=checked_path(home,DB)
    catalog=checked_path(home,CATALOG)
    seed=checked_path(workspace,SOURCE_FILES["F-CURRICULUM"])
    spec=checked_path(home,"academic-snapshot/MANIFEST.json")
    manifest = _pinned_json(spec, SPEC_PIN)
    require(manifest["files"]["academic.sqlite"]["sha256"] == CAT_PIN, "catalog pin")
    rows=[]
    reverse={k:defaultdict(list) for k in ("section","concept","family")}
    with ExitStack() as inputs:
        ac, _ = inputs.enter_context(static_db(catalog, CAT_PIN))
        _require_metadata(ac)
        require(not ac.execute("PRAGMA foreign_key_check").fetchall(), "invalid links")
        units = _pinned_json(seed, SEED_PIN)["units"]
        db, _ = inputs.enter_context(static_db(dbfile, DB_PIN))
        runtime_rows = _runtime_rows(db)
        nodes={x[0]:dict(kind=x[1],key=x[2],locator=x[3],sha256=x[4]) for x in ac.execute(
            "SELECT id,kind,key,locator,row_sha256 FROM node ORDER BY id")}
        edges=ac.execute("SELECT from_id,to_id,relation FROM semantic_edge ORDER BY from_id,to_id").fetchall()
        hints=ac.execute("SELECT from_id,target FROM academic_law_edge ORDER BY from_id,target").fetchall()
        for i,u in enumerate(units):
            k=u["unit_code"]
            src="F-CURRICULUM:curriculum:"+k
            n=nodes[src]
            require(n["locator"]==f"/units/{i}" and n["sha256"]==_hash(u),"seed row drift")
            chapter, title, body = runtime_rows[k]
            require(u["chapter_number"]==chapter,"chapter changed")
            body_diff=classify(u["content"],body)
            title_diff=classify(u["section_title"],title)
            require("HOLD" not in (title_diff,body_diff),"unresolved text difference")
            changes=[]
            for field,original,actual in (("title",u["section_title"],title),("content",u["content"],body)):
                if original==actual:
                    continue
                require(len(original)==len(actual),"offset shift")
                for m in re.finditer(r"\w+",original):
                    x,y=m.span()
                    if original[x:y]!=actual[x:y]:
                        changes.append(dict(field=field,start=x,end_exclusive=y,offset_unit="unicode_codepoint",
                                            seed_sha256=_sha(original[x:y]),v2_sha256=_sha(actual[x:y])))
            concepts=[a for a,b,rel in edges if b==src and rel=="teaching_reference"]
            families=sorted({a for a,b,rel in edges if b in concepts and rel=="contains"
                             and nodes[a]["kind"]=="family"})
            sections=TOPICS.get(i,"").split()
            require(all("F-LEARNING:section:"+s in nodes for s in sections),"unknown lesson")
            links=dict(section=sections,concept=[nodes[x]["key"] for x in concepts],
                       family=[nodes[x]["key"] for x in families])
            for rel,targets in links.items():
                for key in targets:
                    reverse[rel][key].append(k)
            rows.append(dict(unit=k,**_card(k, chapter, title, body),locator=n["locator"],seed_record=n["sha256"],
                      seed_body=_sha(u["content"]),seed_title=_sha(u["section_title"]),
                      content_comparison=body_diff,title_comparison=title_diff,changes=changes,
                      sections=sections,concepts=links["concept"],families=links["family"],
                      review="PENDING",legal_authority=False,release=False,
                      pdf_page=None,printed_page=None))
    require(len(rows)==71 and {r["unit"] for r in rows}==runtime_rows.keys(),"nonunique inventory")
    counts=dict(units=len(rows),exact=sum(not r["changes"] for r in rows),
                tone=sum(r["content_comparison"]=="TONE_POSITION" for r in rows),
                title_differences=sum(r["title_comparison"]!="EXACT" for r in rows),
                changed_tokens=sum(len(r["changes"]) for r in rows),passages=len(PASSAGES),
                with_lessons=sum(bool(r["sections"]) for r in rows),topic_edges=sum(len(r["sections"]) for r in rows),
                concept_edges=sum(len(r["concepts"]) for r in rows),approved=0)
    by_source,by_law=defaultdict(list),defaultdict(list)
    for node,law in hints:
        require(node in nodes,"unknown source for law hint")
        by_source[node].append(law)
        by_law[law].append(node)
    require(len(hints)==85 and len(set(hints))==85,"law hint inventory")
    counts["teaching_hints"]=len(hints)
    verify_sha(seed, SEED_PIN)
    verify_sha(spec, SPEC_PIN)
    return dict(legal_links=dict(relation="teaching_reference",authority=False,
                                 by_source=dict(by_source),by_law=dict(by_law)),
                schema="K07-version-map/1",inputs=dict(seed=SEED_PIN,catalog=CAT_PIN,runtime=DB_PIN),
                scope="LOCAL_METADATA_REVIEW",release=False,training=False,cloud=False,counts=counts,
                nodes=nodes,rows=rows,reverse={k:dict(sorted(v.items())) for k,v in reverse.items()})


def validate(result,expected):
    require(_hash(result)==_hash(expected),"academic trace altered")


def packet_values(bundle):
    out={"index.json":bundle}
    for lane in ("A","B"):
        out[lane+".json"]=dict(lane=lane,index_sha256=_hash(bundle),purpose="BLANK_REVIEW_ONLY",
          reviews=[dict(unit=r["unit"],version=r["version"],raw_sha256=r["raw_sha256"],
            reviewer=None,statement_scope=None,topic_mapping=None,rights_evidence=None,
            source_check=None,conflicts=None,decision=None,signed_at=None,signature=None) for r in bundle["rows"]])
    return out


def packet(bundle,out):
    no_links(out)
    out.mkdir(parents=True,exist_ok=False)
    for k,v in packet_values(bundle).items():
        from .recovery import publish
        publish(out/k,v)
    with (out/"REVIEW.html").open("xb") as file:
        file.write(render(bundle).encode("utf8"))


def verify_packet(home,workspace,out):
    expected=assemble(home,workspace)
    no_links(out)
    contents=packet_values(expected)
    require({x.name for x in out.iterdir()}==set(contents)|{"REVIEW.html"},"unexpected review item")
    for k,v in contents.items():
        validate(load_json(checked_path(out,k)),v)
    require(checked_path(out,"REVIEW.html").read_bytes()==render(expected).encode("utf8"),"view changed")
    return expected["counts"]


def render(bundle):
    entries=[]
    for r in sorted(bundle["rows"],key=lambda row:(not row["changes"],row["unit"])):
        k=escape(r["unit"])
        sections=" · ".join(map(escape,r["sections"])) or "Chưa nối"
        scope="Chờ rà dấu" if r["changes"] else "Trùng nội dung"
        passage=r["span"]
        lines=f"{passage['first_line']}–{passage['last_line']}" if passage else "—"
        entries.append(f'<tr id="{k}"><td><code>{k}</code><br>{r["locator"]}</td><td>{r["chapter"]}</td>'
                       f'<td>{sections}</td><td>{scope} ({len(r["changes"])})</td><td>{lines}</td></tr>')
    links=[]
    for section,codes in bundle["reverse"]["section"].items():
        items=" · ".join(f'<a href="#{escape(k)}">{escape(k)}</a>' for k in codes)
        links.append(f'<li>Mục {escape(section)} — {items}</li>')
    return """<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Rà soát học liệu theo phiên bản</title>
<style>body{color:#15312c;background:#fbfaf5;max-width:74rem;margin:auto;padding:1.3rem;font:1rem/1.55 system-ui}
table{border-collapse:collapse;width:100%}td,th{padding:.65rem;text-align:left;border-bottom:1px solid #ccc}
th{background:#174b42;color:white}tr:target{background:#ffe7ad}code,a{overflow-wrap:anywhere}a{color:#075c57}
div{overflow:auto}li{margin:.6rem 0}</style>
<h1>Đối chiếu học liệu V2 với danh mục V3</h1>
<p>Kiểm tra phiên bản của 71 mục. Hai người duyệt dùng hai bản sao riêng của
<a href="A.json">phiếu A</a> và <a href="B.json">phiếu B</a>. Giữ nguyên mẫu và làm độc lập.
Kiểm mã mục, dấu tiếng Việt, phạm vi diễn giải và quyền. Nêu bằng chứng khi có chênh lệch.</p>
<p>Cột chương dùng số trong kho chat V2. Cột mục là đề xuất nối chủ đề với tài liệu học.
Số dòng đếm từ 1 trong mục V2. Chưa xác nhận số trang sách. Chưa có phê duyệt nội dung hay quyền phát hành.
<a href="index.json">Hồ sơ đối chiếu</a> lưu mã băm và vị trí. Chỉ dùng các gợi ý điều luật để tìm tài liệu cần kiểm.</p>
<p><a href="#reverse">Tìm theo mục tài liệu học</a></p><div><table>
<tr><th>Mã kho chat và vị trí trong danh mục</th><th>Chương</th><th>Mục dự kiến</th>
<th>So sánh và số từ khác</th><th>Dòng đối chiếu</th></tr>"""+"".join(entries)+(
        '</table></div><h2 id="reverse">Tìm theo mục tài liệu học</h2><ol>'+"".join(links)+"</ol></html>")


if __name__=="__main__":
    root=Path.home()/".codex/vietlaw-v3/03-knowledge"
    print(json.dumps(verify_packet(root,Path.cwd(),root/DRAFT)))
