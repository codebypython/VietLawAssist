import { test } from "node:test";
import assert from "node:assert/strict";
import { annotate, studySection } from "../src/context/evidence.ts";
import { publicTurn } from "../src/context/history.ts";

const id = "F-LEARNING:section:2.3.1";
const note = {
  doc_id: id,
  article_id: id,
  doc_type: "textbook",
  title: "Quan hệ pháp luật",
  content: "Nội dung của quan hệ pháp luật gồm quyền và nghĩa vụ.",
};

const turn = {
  id: "note-turn", query: "Phân tích nội dung quan hệ pháp luật", state: "done",
  mode: "QHPL_STRUCTURE", action: "auto", telemetry: { outcome: "answer" },
  provenance: { textbook_hits: [note], verified_parts: { textbook_ids: [id] } },
};

test("an exact authored note retains its identity in saved history", () => {
  assert.equal(studySection(note), "2.3.1");
  assert.equal(studySection(publicTurn(turn).provenance.textbook_hits[0]), "2.3.1");
  for (const hit of [
    { ...note, doc_type: "article" }, { ...note, doc_type: undefined },
    { ...note, doc_id: id + ".abc" }, { ...note, content: "" },
  ]) assert.equal(studySection(hit), undefined);
});

test("annotate verified plain and inline-code references without changing the saved answer", () => {
  const answer = "Theo **" + id + "** và mục \x60" + id.toLowerCase() + "\x60.";
  const evidence = annotate({ ...turn, answer });
  assert.equal(evidence.links.length, 2);
  assert.equal(evidence.preview, answer);
  assert.deepEqual(evidence.links.map(link => evidence.sources[link.index].doc_id), [id, id]);
  assert.ok(evidence.markdown.includes("**" + id + "** ["));
  assert.ok(evidence.markdown.includes("\x60" + id.toLowerCase() + "\x60 ["));
});

test("only annotate verified complete references in normal prose", () => {
  for (const answer of [
    "Theo " + id + "0.",
    "Theo " + id + ".abc.",
    "Theo [" + id + "](https://example.com).",
    "~~~\n" + id + "\n~~~",
    "$" + id + "$",
  ]) assert.equal(annotate({ ...turn, answer }).links.length, 0, answer);
  const answer = "Theo " + id + ".";
  assert.equal(annotate({ ...turn, answer, state: "failed" }).links.length, 0);
  assert.equal(annotate({ ...turn, answer, provenance: { textbook_hits: [note] } }).links.length, 0);
  assert.equal(annotate(publicTurn({ ...turn, answer })).links.length, 1);
});
