import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { sectionForPage, reviseProgress, readProgress, readerWindow } from "../src/context/study.ts";
const chapters = JSON.parse(
  readFileSync(new URL("../src/views/learning.json", import.meta.url), "utf8"),
).chapters;
const entries = chapters.flatMap((ch) =>
  ch.sections.map((section) => ({ key: section.id, section })),
);
test("all 185 lessons can be reached at their printed ranges without guessing cover pages", () => {
  assert.equal(entries.length, 185);
  for (const e of entries) {
    for (const n of [e.section.start_pdf, e.section.end_pdf])
      assert.equal(sectionForPage(entries, n, e)?.key, e.key);
  }
  for (let n = 12; n <= 296; n++) {
    const hit = sectionForPage(entries, n);
    assert.ok(hit && hit.section.start_pdf <= n && hit.section.end_pdf >= n);
  }
  for (const n of [1, 2, 3, 5, 11, 297, 298]) assert.equal(sectionForPage(entries, n), undefined);
  assert.equal(sectionForPage(entries, 4)?.key, "preface");
  assert.equal(sectionForPage(entries, 74)?.key, "2.4.1.2");
  assert.equal(
    sectionForPage(
      entries,
      75,
      entries.find((e) => e.key === "2.4.1.2"),
    )?.key,
    "2.4.1.2",
  );
  assert.equal(sectionForPage(entries, 198)?.key.startsWith("5"), true);
});
test("the visible table of contents always contains the active lesson after ranking or filtering", () => {
  assert.deepEqual(readerWindow([], "", "", 8), { selected: undefined, start: 0 });
  for (let n = 0; n < entries.length; n++) {
    const target = { ...entries[n], doc_id: "different passage" };
    const list = entries.with(n, target);
    const result = readerWindow(list, target.key, entries[0].key, 8);
    assert.equal(result.selected, target);
    assert.ok(list.slice(result.start, result.start + 8).includes(target));
    assert.equal(result.start % 8, 0);
  }
  const opened = entries[20];
  const filtered = entries.filter((_, i) => i % 2 === 0);
  assert.deepEqual(readerWindow(filtered, "removed", opened.key, 8), { selected: opened, start: 8 });
  assert.deepEqual(readerWindow(filtered, "removed", "missing", 8), { selected: entries[0], start: 0 });
});
test("interleaved changes only edit the specified note or bookmark", () => {
  const a = reviseProgress(readProgress(null), { id: "2.1", pdf: 42, note: "một", marked: true });
  const b = reviseProgress(a, { id: "1", pdf: 12, note: "hai", marked: true });
  const c = reviseProgress(b, { id: "2.1", pdf: 43, marked: false });
  assert.deepEqual(c.marks, ["1"]);
  assert.equal(c.notes["2.1"], "một");
  assert.equal(c.notes["1"], "hai");
  assert.equal(c.pdf, 43);
  assert.deepEqual(reviseProgress(c, { id: "2.1", pdf: 44, note: "" }).notes, { 1: "hai" });
  assert.equal(a.pdf, 42);
});
