import { test } from "node:test";
import assert from "node:assert/strict";
import { annotate, assess } from "../src/context/evidence.ts";
import { answerOrigin } from "../src/context/answer-origin.ts";

const id = "BLDS2015_D119";
const early = {
  article_id: id, article_number: 119, law_code: "BLDS2015", doc_type: "article",
  content: "1. Quy định trước.", as_of: "2020-05-01", effective_date: "2017-01-01",
  verification_status: "verified_official", verification_source: "https://vbpl.vn/first",
  as_of_status: "active_in_snapshot", is_active: true,
};
const late = {
  ...early, content: "1. Quy định sau.", as_of: "2025-05-01", effective_date: "2024-01-01",
};
const part = { mode: "CIVIL_INHERIT", status: "answer", source: "symbolic", depends_on: [],
  start: 0, end: 6, label: "Câu 1", source_ids: [id] };
function turn(statutory_hits = [early, late], delta = {}) {
  return {
    id: "x", state: "done", query: "Câu 1.\nCâu 2.", mode: "AUTO",
    answer: "## Câu 1\n\nKhoản 1 Điều 119 BLDS.\n\n## Câu 2\n\nHoàn tất.",
    telemetry: { outcome: "answer", answer_source: "mixed", model_fallback: true },
    provenance: {
      as_of: early.as_of, answer_source: "mixed",
      verified_parts: { source_ids: [id], symbolic_calculation: "none" },
      statutory_hits, exam: { version: 1, complete: true, parts: [
        { ...part, source_dates: { [early.as_of]: [id], [late.as_of]: [id] } },
        { ...part, label: "Câu 2", start: 7, end: 13, source_ids: [] },
      ] },
      ...delta,
    },
  };
}

test("two confirmed snapshots use their own dates and their explicit dated controls", () => {
  const saved = turn();
  const evidence = annotate(saved);
  assert.equal(evidence.links.length, 0);
  assert.equal(evidence.unresolved, 1);
  const quality = assess(saved, evidence);
  assert.deepEqual(quality.reasons, []);
  assert.equal(quality.law, true);
});

test("a missing snapshot or cited clause still raises a real warning", () => {
  const missingDate = turn([early]);
  assert.equal(annotate(missingDate).links.length, 0);
  for (const bad of [missingDate, turn([early, { ...late, content: "2. Khoản khác" }]),
    turn([early, { ...late, is_active: false }]), turn([early, late], { missing_citations: [id] }),
    turn([early, late, { ...late, content: "1. Xung đột cùng ngày." }]),
    { ...turn(), answer: "## Câu 1\n\nĐiều 9999 BLDS.\n\n## Câu 2\n\nHoàn tất." }]) {
    const quality = assess(bad);
    assert.equal(quality.law, false);
    assert.ok(quality.reasons.length);
  }
});

test("retrieval and a matched number cannot replace aggregated verification", () => {
  const quality = assess(turn([early, late], { verified_parts: undefined }));
  assert.equal(quality.law, false);
  assert.ok(quality.reasons.length);
});

test("mixed authorship reports that only part of the answer uses fallback", () => {
  assert.equal(answerOrigin(turn()), "Nguồn lời giải theo từng câu, ý. Có phần dùng lời giải dự phòng.");
  assert.equal(answerOrigin({ ...turn(), telemetry: { outcome: "answer", answer_source: "mixed" } }),
    "Nguồn lời giải theo từng câu, ý.");
});
