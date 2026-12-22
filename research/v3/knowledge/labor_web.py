"""Build and validate the local React client for Labour Code evidence 029."""

from hashlib import sha256
import json
from pathlib import Path
import re
import shutil

from . import evidence_web, holiday_source, holiday_web
from .recovery import checked_path, check_files, digest, load_json, no_links, publish, require, verify

BASE_MANIFEST = "evidence/holidays-028/web/frontend.json"
BASE_SHA256 = "744cc55ed1a81c23518bd30ea212af8e655a092ac65211ba19bf8458ebedf2bd"
MANIFEST = "evidence/labor-history-029/web/frontend.json"
DIST_PIN = "6d68f6c9ea388614313316e0770aca3f74b30d65c4dc51d3ab72f3d81d4a61fa"


def runtime(home: Path) -> Path:
    dist = checked_path(home, "runtime-029/dist/index.html").parent
    require(evidence_web.fingerprint(evidence_web.inventory(dist)) == DIST_PIN,
            "React 029 dist changed")
    return dist


def _make_catalog():
    from . import labor_history, labor_reading

    pin = labor_history.SNAPSHOT_SHA256
    require(isinstance(pin, str) and re.fullmatch(r"[a-f0-9]{64}", pin)
            and pin != holiday_source.SNAPSHOT_SHA256, "invalid independent labour snapshot pin")
    existing = json.loads(holiday_web._make_catalog().splitlines()[1].split(" = ", 1)[1][:-1])
    catalog = {}
    samples = tuple(labor_reading.examples())
    require(bool(samples), "missing Labour Code cases")
    for query in samples:
        parsed = labor_reading.parse(query)
        require(parsed is not None and parsed.result in (-1, 1, 2)
                and parsed.label in ("", "ĐÚNG.", "SAI.") and parsed.body not in existing
                and bool(parsed.units) and len(set(parsed.units)) == len(parsed.units)
                and all(re.fullmatch(r"(?:98|111)\.[1-4](?:\.[abc])?|112\.1(?:\.đ)?", unit)
                        for unit in parsed.units),
                "invalid Labour Code case or locator")
        item = catalog.setdefault(parsed.body, {"units": list(parsed.units), "hashes": {}})
        require(item["units"] == list(parsed.units), "conflicting labour locators")
        label = parsed.label
        item["hashes"]["standalone:" + label] = sha256(
            (label + "\n\n" + parsed.body).strip().encode()).hexdigest()
        if label:
            for number in range(1, 21):
                section = f"### Câu {number} — {label}\n\n{parsed.body}"
                item["hashes"][f"sheet:{number}:{label}"] = sha256(section.encode()).hexdigest()
    return ('export const laborSnapshotSha256 = "' + pin + '" as const;\n'
            'export const laborCatalog: Record<string, {units: string[]; hashes: Record<string, string>}> = '
            + json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + ';\n')


def _paths(folder: Path, *, installed=False):
    no_links(folder)
    for child in sorted(folder.iterdir()):
        if installed and child.name == "node_modules":
            continue
        no_links(child)
        if child.is_dir():
            yield from _paths(child)
        else:
            require(child.is_file(), "unexpected frontend path")
            yield child


def _overlay(home: Path, workspace: Path):
    verify(workspace, home.parent)
    previous = checked_path(home, BASE_MANIFEST)
    require(digest(previous) == BASE_SHA256, "frontend 028 manifest changed")
    base = load_json(previous)
    require(base["fingerprint"] == holiday_web.DIST_PIN and base["dist"] == "03-knowledge/runtime-028/dist",
            "unexpected frontend 028 revision")
    holiday_web.runtime(home)
    check_files(home.parent, base["files"])
    source = checked_path(home, "runtime-028/source/package.json").parent
    target = home / "runtime-029/source"
    no_links(target)
    require(target.is_dir() and {path.name for path in target.iterdir()} == {"node_modules"},
            "expected isolated dependencies before copying source")
    pinned = {row["path"] for row in base["files"]}
    for old in _paths(source, installed=True):
        require(old.relative_to(home.parent).as_posix() in pinned, "new file in 028 source")
        new = target / old.relative_to(source)
        no_links(new)
        new.parent.mkdir(parents=True, exist_ok=True)
        with old.open("rb") as before, new.open("xb") as after:
            shutil.copyfileobj(before, after)
    path = checked_path(target, "src/context/holiday-original.ts")
    text = path.read_text(encoding="utf8")
    edits = [
        ('import { originalEdition, catalog } from "./holiday-catalog.ts";',
         'import { originalEdition, catalog } from "./holiday-catalog.ts";\n'
         'import { laborSnapshotSha256, laborCatalog } from "./labor-catalog.ts";'),
        ('        !Object.entries(originalEdition).every(([k, v]) => entry[k] === v) ||\n', ''),
        ('    if (!Object.prototype.hasOwnProperty.call(catalog, body)) return [];\n'
         '    const expected = catalog[body];',
         '    const isLabor = Object.prototype.hasOwnProperty.call(laborCatalog, body);\n'
         '    if (!isLabor && !Object.prototype.hasOwnProperty.call(catalog, body)) return [];\n'
         '    const expected = isLabor ? laborCatalog[body] : catalog[body];\n'
         '    const identity = isLabor ? { ...originalEdition, sha256: laborSnapshotSha256 } : originalEdition;\n'
         '    if (!Object.entries(identity).every(([k, v]) => entry[k] === v)) return [];'),
        ('    bindings.push({ source: { ...originalEdition, statement: last, units: [...expected.units],',
         '    bindings.push({ source: { ...identity, statement: last, units: [...expected.units],'),
    ]
    for before, after in edits:
        require(text.count(before) == 1, "unexpected source binding")
        text = text.replace(before, after)
    path.write_text(text, encoding="utf8", newline="\n")
    panel = checked_path(target, "src/views/reasoning/CitationPanel.tsx")
    text = panel.read_text(encoding="utf8")
    before = "Đối chiếu bản gốc. Cần kiểm tra hiệu lực và lịch nghỉ khi áp dụng."
    after = ("Đối chiếu bản gốc. Cần kiểm tra hiệu lực và quy định áp dụng "
             "cho từng trường hợp.")
    require(text.count(before) == 1, "unexpected source card text")
    panel.write_text(text.replace(before, after), encoding="utf8", newline="\n")
    with (target / "tests/labor-original.test.mjs").open("xb") as out:
        out.write(NODE_TEST.encode())


def _write_catalog(home: Path):
    source = checked_path(home, "runtime-029/source/package.json").parent
    path = source / "src/context/labor-catalog.ts"
    no_links(path)
    with path.open("xb") as out:
        out.write(_make_catalog().encode())


def _publish_manifest(home: Path):
    dist = runtime(home)
    source = checked_path(home, "runtime-029/source/package.json").parent
    files = [{
        "path": path.relative_to(home.parent).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": digest(path),
    } for folder in (dist, source) for path in _paths(folder, installed=(folder == source))]
    check_files(home.parent, files)
    publish(home / MANIFEST, {"dist": "03-knowledge/runtime-029/dist", "fingerprint": DIST_PIN, "files": files})


NODE_TEST = r'''import { createHash } from "node:crypto";
import assert from "node:assert/strict";
import test from "node:test";
import { annotate, assess } from "../src/context/evidence.ts";
import { originalBindings } from "../src/context/holiday-original.ts";
import { originalEdition, catalog } from "../src/context/holiday-catalog.ts";
import { laborSnapshotSha256, laborCatalog } from "../src/context/labor-catalog.ts";
import { publicTurn } from "../src/context/history.ts";

const sha = (text) => createHash("sha256").update(text).digest("hex");
const holiday = Object.entries(catalog).find(([,x]) =>
  x.units.includes("112.1.đ") && "sheet:3:ĐÚNG." in x.hashes);
const labor = Object.entries(laborCatalog).find(([,x]) =>
  x.units.some((unit) => unit.startsWith("98.")) &&
  ("standalone:ĐÚNG." in x.hashes || "standalone:SAI." in x.hashes));
const verdict = "standalone:ĐÚNG." in labor[1].hashes ? "ĐÚNG." : "SAI.";
const laborSection = verdict + "\n\n" + labor[0];

function citation(pair, section, snapshotSha256, statement = 1) {
  return { ...originalEdition, statement, units: [...pair[1].units],
    sha256: snapshotSha256, answer_sha256: sha(section) };
}

test("binds exact pay and weekly rest sections to their own snapshot", () => {
  let reviewed = 0;
  for (const pair of Object.entries(laborCatalog)) {
    const [body, meta] = pair;
    for (const key of Object.keys(meta.hashes).filter((x) => x.startsWith("standalone:"))) {
      const label = key.slice("standalone:".length);
      const answer = label ? label + "\n\n" + body : body;
      const source = citation(pair, answer, laborSnapshotSha256);
      assert.deepEqual(originalBindings([source], answer), [{ source, start: 0, end: answer.length }]);
      for (const wrong of [
        { ...source, sha256: originalEdition.sha256 },
        { ...source, edition: "10/2012/QH13" },
        { ...source, url: "https://vbpl.vn/van-ban/another-document" },
        { ...source, units: ["98.1.d"] },
        { ...source, current_law: true },
      ]) assert.deepEqual(originalBindings([wrong], answer), []);
      assert.deepEqual(originalBindings([{ ...source, answer_sha256: sha(answer + "!") }], answer + "!"), []);
      reviewed++;
    }
  }
  assert.ok(reviewed > 5);
});

test("keeps old holiday and new labour records in their own positions through reload", () => {
  const first = "### Câu 1 — " + verdict + "\n\n" + labor[0];
  const held = "### Câu 2 — CHƯA ĐỦ CĂN CỨ.\n\nThiếu Điều 94 BLDS 2015.";
  const third = "### Câu 3 — ĐÚNG.\n\n" + holiday[0];
  const answer = [first, held, third].join("\n\n");
  const labourSource = citation(labor, first, laborSnapshotSha256);
  const holidaySource = citation(holiday, third, originalEdition.sha256, 3);
  const sources = [labourSource, holidaySource];
  const turn = {
    id: "example", query: "Làm thêm và nghỉ lễ", mode: "TRUE_FALSE", action: "auto",
    state: "done", answer,
    telemetry: { outcome: "answer", answer_source: "evidence_rule",
      warnings: ["Kiểm tra hiệu lực."],
      guardrail: { audit_target: "corpus_and_original_sections", citations: [] } },
    provenance: { original_sources: sources, verified_parts: { source_ids: [] } },
  };
  const displayed = annotate(publicTurn(JSON.parse(JSON.stringify(publicTurn(turn)))));
  assert.deepEqual(displayed.originals.map((x) => x.source), sources);
  assert.equal(displayed.unresolved, 1);
  assert.ok(assess(turn, displayed).reasons.includes("Kiểm tra hiệu lực."));
  assert.deepEqual(originalBindings([...sources].reverse(), answer), []);
  assert.deepEqual(originalBindings([labourSource, { ...holidaySource, sha256: laborSnapshotSha256 }], answer), []);
  assert.deepEqual(originalBindings([labourSource, { ...holidaySource, statement: 2 }], answer), []);
});

test("accepts persisted standalone pay answer only at its exact byte digest", () => {
  const source = citation(labor, laborSection, laborSnapshotSha256);
  assert.equal(originalBindings([source], laborSection).length, 1);
  assert.deepEqual(originalBindings([{ ...source, answer_sha256: "f".repeat(64) }], laborSection), []);
});
'''
