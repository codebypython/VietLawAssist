"""Build and pin the local React overlay, leaving the original distribution untouched."""
from pathlib import Path
from hashlib import sha256
import json
import shutil

from . import publication, gazette
from .recovery import require, digest, no_links, checked_path, load_json

DIST_PIN = "b11d721f68e3326f102a4c087764116bb6bb4366d4a9b676093926fbf6b6a925"
MODULE = r'''// Only normalized bibliographic records bound to this turn may be displayed.
const identity = __IDENTITY__ as const
const canonical = new Set<string>(__BODIES__)

export interface Publication {
  metadata_id: string
  order: string
  index: string
  sha256: string
  legal_conclusion: false
  statement_numbers: number[]
  statement_bodies: string[]
}

export function publication(value: unknown, answer?: string): Publication | undefined {
  if (!answer || typeof answer !== "string" || typeof value !== "object" || !value) return
  const obj = value as Record<string, unknown>
  if (Object.keys(obj).length !== 7 ||
      !Object.entries(identity).every(([k,v])=>obj[k]===v)) return
  const ns = obj.statement_numbers
  const bodies = obj.statement_bodies
  if (!Array.isArray(ns) || !Array.isArray(bodies) || ns.length !== bodies.length ||
      !ns.length || ns.length > 20) return
  const sections = answer.split(/\n\n(?=### Câu \d+ — )/)
  if (sections.length > 20 || !ns.every((n,i) => {
    if (!Number.isInteger(n) || n <= (i ? ns[i-1] : 0) || n > sections.length) return false
    const part = sections[n-1]
    const prefix = '### Câu '+n+' — '
    if (sections.length>1 && !part.startsWith(prefix)) return false
    return typeof bodies[i]==="string" && bodies[i]===part &&
      canonical.has(part.startsWith(prefix) ? part.slice(prefix.length).trimStart() : part)
  })) return
  return {...identity,statement_numbers:[...ns],statement_bodies:[...bodies]}
}

export function publicationOnly(value: unknown, answer?: string) {
  const record=publication(value,answer)
  return !!record && record.statement_bodies.join("\n\n")===answer
}
'''
PANEL = '''  const publicationSource = p?.publication_record
  const order = publicationSource && (
    <div className="reference" data-export-citation="Lệnh 30/2024/L-CTN · Công báo số 1537 + 1538">
      <p><strong>Hồ sơ công bố luật</strong> · Mốc ngày đã đối chiếu</p>
      <p><a href={publicationSource.order} target="_blank" rel="noopener noreferrer">
        Lệnh 30/2024/L-CTN ngày 02/12/2024 ↗</a></p>
      <p><a href={publicationSource.index} target="_blank" rel="noopener noreferrer">
        Công báo số 1537 + 1538 ngày 30/12/2024, trang 2–3 ↗</a></p>
      <p className="sub">Nguồn này xác nhận ngày tháng. Cần kiểm tra riêng điều khoản và hiệu lực khi áp dụng.</p>
    </div>
  )
  if (!sources.length && !verified.length && !order)'''


def inventory(folder):
    no_links(folder)
    files = {}
    for file in sorted(folder.rglob("*")):
        no_links(file)
        if file.is_file():
            files[file.relative_to(folder).as_posix()] = digest(file)
    require("index.html" in files, "missing local client entry point")
    return files


def fingerprint(files):
    return sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def verify_dist(folder, expected):
    current = inventory(folder)
    require(current == expected, "local client assets changed")
    return len(current)


def runtime(home):
    folder = checked_path(home, "runtime-018/dist/index.html").parent
    files = inventory(folder)
    require(fingerprint(files) == DIST_PIN, "React 018 changed")
    return folder


def _catalog(home):
    card = gazette.card(home)
    require(card is not None, "no bound publication data")
    values = set()
    questions = ["Phân biệt ngày thông qua, ngày công bố và ngày có hiệu lực của luật.",
                 "Ngày công bố Luật Tư pháp người chưa thành niên và ngày đăng Công báo có trùng nhau không?"]
    for kind, day in [("thông qua", "30/11/2024"), ("công bố", "02/12/2024"), ("đăng Công báo", "30/12/2024")]:
        stem = f"Ngày {kind} Luật 59/2024/QH15"
        questions.extend([stem + " là ngày nào?", stem + f" là ngày {day}. Đúng hay sai?",
                          stem + " là ngày 01/01/2025. Đúng hay sai?"])
    for question in questions:
        response = gazette.answer(question, card)
        require(response and response.record == card, "invalid metadata form")
        values.add((response.verdict+"\n\n"+response.text).strip())
    require(len(values)==11, "publication forms changed")
    identity=dict(metadata_id="30/2024/L-CTN", order=publication.ORDER_PAGE, index=publication.INDEX,
                  sha256=card.digest, legal_conclusion=False)
    return MODULE.replace("__IDENTITY__",json.dumps(identity)).replace(
        "__BODIES__",json.dumps(sorted(values),ensure_ascii=False))


def prepare(home, workspace):
    """Copy trusted, already installed dependencies locally. No package scripts or network."""
    from .recovery import verify
    verify(workspace,home.parent)
    original=checked_path(home,"runtime-007/web/source/package.json").parent
    seed=load_json(checked_path(home,"evidence/true-false-007/runtime-manifest.json"))
    lock={r["path"]:r["sha256"] for r in seed["files"]}
    target=home/"runtime-018/source"
    no_links(target)
    require(not target.exists(),"choose a clean version directory")
    for file in original.rglob("*"):
        require(not (file.lstat().st_file_attributes & 1024), "unexpected reparse point")
        rel=file.relative_to(original)
        if not file.is_file() or rel.parts[0]=="node_modules":
            continue
        expected=lock.get(file.relative_to(home.parent).as_posix())
        if expected is None:
            expected=digest(checked_path(workspace/"VietLawAssist_Cloud_V2/frontend",rel.as_posix()))
        require(digest(file)==expected,"untrusted frontend source")
    shutil.copytree(original,target)
    overlay(home)


def overlay(home):
    folder=checked_path(home,"runtime-018/source/src/App.tsx").parent
    edits=[]
    def amend(name,pin,old,new):
        file=checked_path(folder,name)
        require(digest(file)==pin,"frontend source drift")
        body=file.read_text("utf8")
        require(body.count(old)==1,"unexpected template")
        edits.append((file,body.replace(old,new)))
    amend("api/types.ts","a633ee6e4ba7b747107757abaf96d1a6392ecbceaa6a791d9bdb72c1683d90c3",
          "export interface Provenance extends ModelUse {",
          'export interface Provenance extends ModelUse {\n  publication_record?: import("../context/publication").Publication;')
    amend("context/history.ts","5bbb1a92c14b5dbcbc5751fbd76f8173b048d58febdd1def55da7f197a74fc6f",
          "      ...modelUse(p),",
          """      ...modelUse(p),
      ...(p.publication_record && {
        publication_record: publication(p.publication_record,t.state==="done" ? t.answer : undefined),
      }),""")
    amend("context/evidence.ts","c0fdbf1cc9f41f47dcb1e7c25059ad0df20e6199aa9f4b54dbff6ebb526105ea",
          "    !math &&\n    !interrupted &&",
          """    !math &&
    !publicationOnly(p?.publication_record, t.answer) &&
    !interrupted &&""")
    amend("views/reasoning/CitationPanel.tsx","f137d8b967e2f7e2e67d01294350ece37f0deae03512a5bf9d790a0a8cf47d95",
          "  if (!sources.length && !verified.length)",PANEL)
    module=_catalog(home)
    for file,body in edits:
        if file.name=="history.ts":
            body='import { publication } from "./publication.ts";\n'+body
        if file.name=="evidence.ts":
            body='import { publicationOnly } from "./publication.ts";\n'+body
        if file.name=="CitationPanel.tsx":
            heading="<h3 tabIndex={-1}>Nguồn và căn cứ</h3>"
            require(body.count(heading)==1,"citation heading changed")
            body=body.replace(heading,heading+"\n      {order}")
        file.write_text(body,encoding="utf8",newline="\n")
    (folder/"context/publication.ts").write_text(module,encoding="utf8",newline="\n")
