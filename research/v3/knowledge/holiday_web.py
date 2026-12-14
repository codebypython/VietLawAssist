"""Create and verify the isolated 028 React client against local pinned evidence."""
from hashlib import sha256
import json
from pathlib import Path

from . import course_holidays as holidays, evidence_web, holiday_source
from .recovery import checked_path, check_files, digest, load_json, no_links, require, verify

BASE_018 = "evidence/evidence-018/frontend.json"
BASE_018_SHA = "19ef2e9fbc630424eb9eebfe8bd31d4d0fdbfb3dfd2d9551c1cf708f03b92b0e"
BASE_007 = "evidence/true-false-007/runtime-manifest.json"
BASE_007_SHA = "06eea7c1dc8fde43ba30f17b1d3f152321c00edea3337dd0d552716e4bf6136b"
DIST_PIN = "95c673b541252522bd4db8286f9914fd6e674f486650f3ea6aa172d8433237d7"


def runtime(home: Path) -> Path:
    dist = checked_path(home, "runtime-028/dist/index.html").parent
    require(evidence_web.fingerprint(evidence_web.inventory(dist)) == DIST_PIN,
            "React 028 changed")
    return dist


def _make_catalog():
    samples = [
        "Điều 112 Bộ luật Lao động 2019 quy định gì?",
        "Điều 112 Bộ luật Lao động 2019 có 3 khoản.",
        "Điều 112 Bộ luật Lao động 2019 có 1 khoản.",
        "Ai quyết định ngày nghỉ Tết Âm lịch và Quốc khánh hằng năm?",
    ]
    for title in ("Tết Dương lịch", "Tết Âm lịch", "Ngày Chiến thắng", "Ngày Quốc tế lao động",
                  "Quốc khánh", "Giỗ Tổ Hùng Vương"):
        samples += [f"Người lao động được nghỉ hưởng nguyên lương {title}.",
                    f"Người lao động không được nghỉ hưởng nguyên lương {title}.",
                    f"Người lao động được nghỉ hưởng nguyên lương {title} mấy ngày?"]
    for stem, yes, no in [
        ("Người lao động được nghỉ lễ 30/4 và 1/5 {x} ngày", "2", "1"),
        ("Người lao động được nghỉ lễ, tết hưởng nguyên lương {x} ngày theo khoản 1 Điều 112 Bộ luật Lao động 2019",
         "11", "1"),
        ("Lao động nước ngoài làm việc tại Việt Nam được nghỉ thêm {x} ngày lễ", "2", "1"),
    ]:
        samples.extend(stem.format(x=x) for x in (yes, no, "bao nhiêu"))
    samples.extend([
        "Ngày nghỉ lễ trùng ngày nghỉ hằng tuần thì người lao động được nghỉ bù.",
        "Ngày nghỉ lễ trùng ngày nghỉ hằng tuần thì người lao động không được nghỉ bù.",
        "Ngày nghỉ lễ trùng ngày nghỉ hàng tuần thì nghỉ bù khi nào?",
    ])
    catalog = {}
    for query in samples:
        parsed = holidays.parse(query)
        require(parsed is not None and holidays.valid(parsed), f"invalid original edition fixture for {query}")
        item = catalog.setdefault(parsed.body, {"units": list(parsed.units), "hashes": {}})
        require(item["units"] == list(parsed.units), "conflicting locators")
        label = parsed.label
        item["hashes"]["standalone:" + label] = sha256(
            (label + "\n\n" + parsed.body).strip().encode()).hexdigest()
        if label:
            for n in range(1, 21):
                item["hashes"][f"sheet:{n}:{label}"] = sha256(
                    f"### Câu {n} — {label}\n\n{parsed.body}".encode()).hexdigest()
    require(len(catalog) == 13, "original edition renderings changed")
    identity = dict(edition=holiday_source.DOCUMENT.number, url=holiday_source.DOCUMENT.url,
                    sha256=holiday_source.SNAPSHOT_SHA256, current_law=False, human_verified=False)
    return ('export const originalEdition = ' + json.dumps(identity) + ' as const;\n'
            'export const catalog: Record<string, {units: string[]; hashes: Record<string, string>}> = '
            + json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + ';\n')

ORIGINAL_TS = r'''import { originalEdition, catalog } from "./holiday-catalog.ts";

export interface OriginalSource {
  statement: number;
  edition: string;
  url: string;
  units: string[];
  sha256: string;
  current_law: false;
  human_verified: false;
  answer_sha256: string;
}

type Binding = { source: OriginalSource; start: number; end: number };
const sectionHeading = /(?:^|\n\n)### Câu (\d+) — (ĐÚNG\.|SAI\.|CHƯA ĐỦ CĂN CỨ\.)\n\n/g;
const fields = ["statement", "edition", "url", "units", "sha256", "current_law",
  "human_verified", "answer_sha256"];

export function originalBindings(value: unknown, answer?: string): Binding[] {
  if (!answer || answer.length > 100_000 || !Array.isArray(value) || !value.length ||
      value.length > 20) return [];
  const sections = [...answer.matchAll(sectionHeading)];
  const sheet = sections.length > 0;
  if (sheet && (sections.length < 2 || sections.length > 20 ||
      sections[0].index !== 0 || sections.some((m, i) => m[1] !== String(i + 1)))) return [];

  let last = 0;
  const bindings: Binding[] = [];
  for (const entry of value) {
    if (!entry || typeof entry !== "object" || Array.isArray(entry) ||
        Object.keys(entry).length !== fields.length ||
        !fields.every((k) => Object.prototype.hasOwnProperty.call(entry, k)) ||
        !Object.entries(originalEdition).every(([k, v]) => entry[k] === v) ||
        !Number.isInteger(entry.statement) || entry.statement <= last ||
        entry.statement > (sheet ? sections.length : 1)) return [];
    last = entry.statement;
    const match = sheet ? sections[last - 1] : undefined;
    const start = match ? match.index + (last === 1 ? 0 : 2) : 0;
    const end = sheet && last < sections.length ? sections[last].index : answer.length;
    const section = answer.slice(start, end);
    const standalone = section.match(/^(ĐÚNG\.|SAI\.)\n\n/);
    const label = match?.[2] ?? standalone?.[1] ?? "";
    const body = match ? answer.slice(match.index + match[0].length, end) :
      section.slice(standalone?.[0].length ?? 0);
    if (!Object.prototype.hasOwnProperty.call(catalog, body)) return [];
    const expected = catalog[body];
    const code = sheet ? "sheet:" + last + ":" + label : "standalone:" + label;
    if (!Array.isArray(entry.units) || expected.units.length !== entry.units.length ||
        !expected.units.every((u, i) => u === entry.units[i]) ||
        !Object.prototype.hasOwnProperty.call(expected.hashes, code) || expected.hashes[code] !== entry.answer_sha256)
      return [];
    bindings.push({ source: { ...originalEdition, statement: last, units: [...expected.units],
      answer_sha256: entry.answer_sha256 }, start, end });
  }
  return bindings;
}

export function unitLabel(value: string): string {
  const [article, clause, point] = value.split(".");
  return (point ? "điểm " + point + " " : "") + "khoản " + clause + " Điều " + article;
}
'''
NODE_TEST = r'''import { createHash } from "node:crypto";
import assert from "node:assert/strict";
import test from "node:test";
import { annotate, assess } from "../src/context/evidence.ts";
import { originalBindings, unitLabel } from "../src/context/holiday-original.ts";
import { originalEdition, catalog } from "../src/context/holiday-catalog.ts";
import { publicTurn } from "../src/context/history.ts";

const sha = (s) => createHash("sha256").update(s).digest("hex");
const body = Object.keys(catalog).find((x) => x.includes("ngày 2/9 dương lịch") &&
  catalog[x].units.join(",") === "112.1,112.1.đ,112.3");
const solo = "ĐÚNG.\n\n" + body;
const entry = (text, statement = 1) => ({
  ...originalEdition, statement, units: [...catalog[body].units], answer_sha256: sha(text),
});

test("bind original metadata to exact body, verdict, digest, units and section", () => {
  const source = entry(solo);
  assert.deepEqual(originalBindings([source], solo), [{ source, start: 0, end: solo.length }]);
  for (const wrong of [
    { ...source, url: "https://vbpl.vn/van-ban/elsewhere" },
    { ...source, statement: 2 }, { ...source, current_law: true },
    { ...source, human_verified: true }, { ...source, edition: "45/2019" },
    { ...source, sha256: "f".repeat(64) }, { ...source, answer_sha256: "0".repeat(64) },
    { ...source, units: ["112.1", "112.1.d", "112.3"] },
    { ...source, unsupported: true },
  ]) assert.deepEqual(originalBindings([wrong], solo), []);
  const altered = solo.replace("ngày 2/9", "ngày 1/9");
  assert.deepEqual(originalBindings([{ ...source, answer_sha256: sha(altered) }], altered), []);
  const forged = "SAI.\n\nĐiều 999.";
  assert.deepEqual(originalBindings([{ ...source, answer_sha256: sha(forged) }], forged), []);
  const prototypeOverride = Object.assign(Object.create({ edition: originalEdition.edition }), source);
  delete prototypeOverride.edition;
  assert.deepEqual(originalBindings([prototypeOverride], solo), []);
  assert.equal(unitLabel("112.1.đ"), "điểm đ khoản 1 Điều 112");
});

const turn = (answer, original_sources, query = "Nghỉ Quốc khánh") => ({
  id: "example", query, mode: "TRUE_FALSE", action: "auto", state: "done", answer,
  telemetry: { outcome: "answer", answer_source: "evidence_rule",
    warnings: ["Kiểm tra lịch từng năm."],
    guardrail: { audit_target: "corpus_and_original_sections", citations: [] },
  },
  provenance: { original_sources, verified_parts: { source_ids: [] } },
});

test("retains exact source after persistence and keeps the scope warning", () => {
  const current = publicTurn(turn(solo, [entry(solo)]));
  const saved = publicTurn(JSON.parse(JSON.stringify(current)));
  for (const t of [current, saved]) {
    const ev = annotate(t);
    assert.equal(ev.unresolved, 0);
    assert.equal(ev.markdown, solo);
    assert.equal(ev.originals.length, 1);
    assert.deepEqual(assess(t, ev).reasons, ["Kiểm tra lịch từng năm."]);
  }
  const held = publicTurn(turn(solo + " khác", [entry(solo)]));
  assert.equal(annotate(held).originals.length, 0);
  assert.ok(assess(held).reasons.some((x) => x.includes("Chưa có căn cứ")));
});

test("isolates mixed statements and leaves unrelated citations subject to the checks", () => {
  const section = "### Câu 2 — ĐÚNG.\n\n" + body;
  const first = "### Câu 1 — CHƯA ĐỦ CĂN CỨ.\n\nThiếu Điều 94 BLDS 2015.";
  const answer = first + "\n\n" + section;
  const candidate = turn(answer, [entry(section, 2)], "Điều 94 Bộ luật Dân sự 2015");
  const ev = annotate(candidate);
  assert.deepEqual(ev.originals.map((x) => x.source.statement), [2]);
  assert.equal(ev.unresolved, 1);
  assert.ok(assess(candidate, ev).reasons.some((x) => x.includes("Điều 94")));
  assert.deepEqual(originalBindings([entry(section, 1)], answer), []);
  assert.deepEqual(originalBindings([entry(section, 2), entry(section, 2)], answer), []);
  assert.deepEqual(originalBindings([entry(section, 2)], answer.replace("Câu 1", "Câu 3")), []);
});
'''


def _overlay(home: Path, workspace: Path):
    verify(workspace, home.parent)
    evidence_web.runtime(home)
    for name, pin in ((BASE_018, BASE_018_SHA), (BASE_007, BASE_007_SHA)):
        require(digest(checked_path(home, name)) == pin, "base manifest changed")
    prior = load_json(checked_path(home, BASE_018))
    check_files(home.parent, prior["files"])
    base = {row["path"]: row["sha256"] for row in load_json(checked_path(home, BASE_007))["files"]}
    base.update({row["path"]: row["sha256"] for row in prior["files"]})
    source = checked_path(home, "runtime-018/source/package.json").parent
    target = home / "runtime-028/source"
    no_links(target)
    require(target.is_dir() and "node_modules" in {p.name for p in target.iterdir()},
            "copy installed dependencies first")
    require({p.name for p in target.iterdir()} == {"node_modules"}, "target source is not clean")
    files = []
    for first in source.iterdir():
        if first.name == "node_modules":
            continue
        for old in (first.rglob("*") if first.is_dir() else (first,)):
            no_links(old)
            if not old.is_file():
                continue
            relative = old.relative_to(source)
            key = "03-knowledge/runtime-018/source/" + relative.as_posix()
            old_key = "03-knowledge/runtime-007/web/source/" + relative.as_posix()
            expected = base.get(key) or base.get(old_key)
            if not expected:
                known = checked_path(workspace / "VietLawAssist_Cloud_V2/frontend", relative.as_posix())
                expected = digest(known)
            require(digest(old) == expected, f"base source changed for {relative}")
            files.append((relative, old.read_bytes()))
    for relative, raw in files:
        new_file = target / relative
        new_file.parent.mkdir(parents=True, exist_ok=True)
        with new_file.open("xb") as stream:
            stream.write(raw)

    def edit(name, before, after):
        path = checked_path(target, name)
        original = path.read_text(encoding="utf8")
        require(original.count(before) == 1, f"unexpected frontend template for {name}")
        path.write_text(original.replace(before, after), encoding="utf8", newline="\n")

    types = "src/api/types.ts"
    edit(types, "export interface Provenance extends ModelUse {",
         'export interface Provenance extends ModelUse {\n  original_sources?: import("../context/holiday-original").OriginalSource[];')
    history = "src/context/history.ts"
    edit(history, 'import { publication } from "./publication.ts";',
         'import { publication } from "./publication.ts";\nimport { originalBindings } from "./holiday-original.ts";')
    edit(history, "  const p = m?.final_provenance ?? t.provenance;",
         """  const p = m?.final_provenance ?? t.provenance;
  const original = originalBindings(p?.original_sources, t.state === "done" ? t.answer : undefined);
  const originalAudit = m?.guardrail?.audit_target === "corpus_and_original_sections" &&
    original.length > 0;""")
    edit(history, '          m.guardrail?.audit_target === "final_answer") &&',
         '          m.guardrail?.audit_target === "final_answer" || originalAudit) &&')
    edit(history, '                m.guardrail.audit_target === "final_answer" ? "final_answer" : undefined,',
         '                originalAudit ? "corpus_and_original_sections" :\n                  m.guardrail.audit_target === "final_answer" ? "final_answer" : undefined,')
    edit(history, "    provenance: p && {\n      ...modelUse(p),",
         "    provenance: p && {\n      ...modelUse(p),\n      ...(original.length && { original_sources: original.map(({ source }) => source) }),")

    evidence = "src/context/evidence.ts"
    edit(evidence, 'import { publicationOnly } from "./publication.ts";',
         'import { publicationOnly } from "./publication.ts";\nimport { originalBindings } from "./holiday-original.ts";')
    edit(evidence, "  const answer = presentedAnswer(turn);",
         """  const answer = presentedAnswer(turn);
  const originals = !interruptedTurn(turn) && answer === turn.answer
    ? originalBindings(p?.original_sources, answer) : [];""")
    original = r'''  let offset = 0;
  const markdown = answer
    .split(/(\x60{3}[\s\S]*?\x60{3}|~~~[\s\S]*?~~~|\x60[^\x60\n]*\x60|\[[^\]\n]*\]\([^)\n]*\))/g)
    .map((part, i) => {
      const base = offset;
      offset += part.length;
      if (i % 2) return part;'''
    replacement = r'''  const codeOrLink = /(\x60{3}[\s\S]*?\x60{3}|~~~[\s\S]*?~~~|\x60[^\x60\n]*\x60|\[[^\]\n]*\]\([^)\n]*\))/g;
  const boundaries = [0, ...originals.flatMap(({ start, end }) => [start, end]), answer.length];
  const parts = boundaries.slice(0, -1).flatMap((start, i) => {
    const text = answer.slice(start, boundaries[i + 1]);
    return originals.some((original) => original.start === start && original.end === boundaries[i + 1])
      ? [{ text, untouched: true }]
      : text.split(codeOrLink).map((text, j) => ({ text, untouched: Boolean(j % 2) }));
  });
  let offset = 0;
  const markdown = parts.map(({ text: part, untouched }) => {
      const base = offset;
      offset += part.length;
      if (untouched) return part;'''
    edit(evidence, original, replacement)
    edit(evidence, "return { markdown, preview: answer, sources, links, unresolved, conflicts };",
         "return { markdown, preview: answer, sources, links, unresolved, conflicts, originals };")
    edit(evidence, '''    m?.guardrail?.audit_target && m.guardrail.audit_target !== "final_answer"
      ? undefined''',
         '''    m?.guardrail?.audit_target && m.guardrail.audit_target !== "final_answer" &&
    !(evidence.originals.length && m.guardrail.audit_target === "corpus_and_original_sections")
      ? undefined''')
    edit(evidence, "    !publicationOnly(p?.publication_record, t.answer) &&",
         """    !publicationOnly(p?.publication_record, t.answer) &&
    !evidence.originals.some(({ start, end }) => start === 0 && end === t.answer?.length) &&""")
    edit(evidence, "            !evidence.links.some((link) => {",
         """            !originalRequestCovered(ref, t.query, evidence) &&
            !evidence.links.some((link) => {""")
    edit(evidence, "export function assess(t: Turn, evidence = annotate(t)) {", r'''function originalRequestCovered(ref: Location, query: string, evidence: Evidence) {
  if (ref.lawCode !== "BLLD2019" || !evidence.originals.length) return false;
  const target = [ref.articleNumber, ref.clause, ref.point].filter(Boolean).join(".");
  const covers = ({ source }: Evidence["originals"][number]) =>
    source.units.some((unit) => unit === target || unit.startsWith(target + "."));
  if (evidence.originals.some((mark) =>
    mark.start === 0 && mark.end === evidence.preview.length && covers(mark))) return true;
  // Preserve any unmatched reference from a different question, even when the
  // same provision occurs in an already supported section.
  const marks = [...query.matchAll(/(?:^|(?<=[.?!;:])[ \t]+)[ \t]*(?:(?:câu|cau)\s+)?(\d{1,2})[.):](?!\d)/gimu)];
  if (marks.length < 2 || marks.some((m, i) => Number(m[1]) !== i + 1) ||
      marks.length !== (evidence.preview.match(/^### Câu \d+ — /gm)?.length ?? 0)) return false;
  return !readAhead(query.slice(0, marks[0].index), 32)
    .some((other) => locationLabel(other) === locationLabel(ref)) &&
    marks.every((m, i) => {
      const body = query.slice(m.index + m[0].length, marks[i + 1]?.index);
      return !readAhead(body, 32).some((other) => locationLabel(other) === locationLabel(ref)) ||
        evidence.originals.some((item) => item.source.statement === i + 1 && covers(item));
    });
}

export function assess(t: Turn, evidence = annotate(t)) {''')

    panel = "src/views/reasoning/CitationPanel.tsx"
    edit(panel, 'import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";',
         'import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";\nimport { unitLabel } from "@/context/holiday-original";')
    edit(panel, "  if (!sources.length && !verified.length && !order)",
         "  if (!sources.length && !verified.length && !order && !evidence.originals.length)")
    edit(panel, "      {order}\n      {sources.map",
         """      {order}
      {evidence.originals.map(({ source }) => {
        const units = source.units.filter((unit) => !source.units.some(
          (detail) => detail.startsWith(unit + ".")));
        const label = units.map(unitLabel).join(", ");
        const sheet = evidence.preview.startsWith("### Câu ");
        return (
          <div className="reference" key={source.statement}
            data-export-citation={"Bộ luật Lao động " + source.edition + " · " + label}>
            <p><strong>{sheet ? "Câu " + source.statement + " · " : ""}Bộ luật Lao động {source.edition}</strong></p>
            <p>{label}</p>
            <p className="sub">Đối chiếu bản gốc. Cần kiểm tra hiệu lực và lịch nghỉ khi áp dụng.</p>
            <a href={source.url} className="inline-source" target="_blank" rel="noopener noreferrer">
              Mở văn bản chính thức trên VBPL
            </a>
          </div>
        );
      })}
      {sources.map""")
    def new_file(relative, value):
        with (target / relative).open("x", encoding="utf8", newline="\n") as stream:
            stream.write(value)

    new_file("src/context/holiday-original.ts", ORIGINAL_TS)
    new_file("src/context/holiday-catalog.ts", _make_catalog())
    new_file("tests/holiday-original.test.mjs", NODE_TEST)
