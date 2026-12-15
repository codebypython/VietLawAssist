import { test } from "node:test";
import assert from "node:assert/strict";
import { annotate, examPartSource } from "../src/context/evidence.ts";
import { examMetadata, examSourceTargets } from "../src/context/exam-response.ts";
import { finishTurn, publicTurn } from "../src/context/history.ts";

const id = "BLDS_2015_ART_119";
const other = "BLDS_2015_ART_117";
const first = "2025-06-20";
const second = "2026-06-20";
const query = "Câu 1.\nCâu 2.";
const common = { mode: "CIVIL_INHERIT", status: "answer", source: "symbolic", depends_on: [] };
const partA = { ...common, label: "Câu 1", source_ids: [other], start: 0, end: 6 };
const partB = { ...common, label: "Câu 2", source_ids: [id, other], start: 7, end: 13,
  as_of: first, requires_results: ["Câu 1"], source_dates: { [second]: [id], [first]: [id] } };
const raw = { version: 1, complete: true, parts: [partA, partB] };

test("Optional and required links plus dated source metadata survive SSE and history", () => {
  const previous = { id: "exam", query, mode: "AUTO", action: "auto", state: "waiting" };
  const result = finishTurn(previous, { answer: "Lời đáp", sessionId: "sess", provenance: {},
    telemetry: { outcome: "answer", turn_id: 8, final_provenance: { exam: raw } } });
  assert.deepEqual(result.provenance.exam, raw);
  assert.deepEqual(publicTurn(JSON.parse(JSON.stringify(result))).provenance.exam, raw);
});

test("invalid extension metadata is rejected like the existing date and dependency fields", () => {
  for (const fields of [
    {requires_results: ["Ngoài đề"]}, {requires_results: ["Câu 2"]},
    {source_dates: {[first]: "article"}}, {source_dates: {"2025-02-29": [id]}},
    {source_dates: {[first]: [id, id]}}, {source_dates: {[first]: ["UNKNOWN"]}},
  ]) {
    assert.equal(examMetadata({ ...raw, parts: [partA, { ...partB, ...fields }] }, query), undefined);
  }
});

test("the same article has two explicit controls with verified dates and no cross-date fallback", () => {
  const [earlier, later, ungrouped] = examSourceTargets(partB);
  const shared = { doc_type: "article", article_id: id, law_code: "BLDS", article_number: 119 };
  const early = { ...shared, as_of: first, content: "Nội dung trước" };
  const late = { ...shared, as_of: second, content: "Nội dung sau" };
  assert.deepEqual([earlier, later, ungrouped], [
    {id, asOf: first, explicitDate: true}, {id, asOf: second, explicitDate: true},
    {id: other, asOf: first, explicitDate: false},
  ]);
  assert.equal(examPartSource([late, early], earlier), early);
  assert.equal(examPartSource([early, late], later), late);
  assert.equal(examPartSource([{ ...late, as_of: undefined }, early], later), undefined);
  assert.equal(examPartSource([{doc_id: id, doc_type: "textbook", content: "text"}], later), undefined);
});

test("an in-answer citation across two snapshots never opens a guessed date", () => {
  const hit = { doc_type: "article", article_id: id, law_code: "BLDS", article_number: 119 };
  const early = { ...hit, as_of: first, content: "Nội dung trước, câu có căn cứ." };
  const late = { ...hit, as_of: second, content: "Nội dung sau, câu có căn cứ." };
  const result = annotate({
    id: "exam", query, mode: "AUTO", action: "auto", state: "done",
    answer: "## Câu 2\n\nĐiều 119 BLDS. Một câu cần kiểm.",
    provenance: { exam: raw, statutory_hits: [late, early], claim_links: [
      {claim: "Một câu cần kiểm.", source_id: id, quote: "câu có căn cứ."},
    ] },
  });
  assert.equal(result.links.length, 0);
  assert.equal(result.unresolved, 1);
});