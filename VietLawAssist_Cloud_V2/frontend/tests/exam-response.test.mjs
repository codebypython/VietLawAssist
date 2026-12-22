import { test } from "node:test";
import assert from "node:assert/strict";
import { annotate, selectPartSource } from "../src/context/evidence.ts";
import { finishTurn, publicTurn } from "../src/context/history.ts";
import { examMetadata, examExcerpt } from "../src/context/exam-response.ts";

const query = "Câu 1. Nêu quy phạm.\nCâu 2. 👩‍⚖️ Phân loại quan hệ.";
const boundary = Array.from(query).indexOf("\n") + 1;
const partA = {
  label: "Câu 1",
  mode: "QPPL_STRUCTURE",
  status: "answer",
  source: "llm",
  source_ids: ["BLDS_2015_ART_119"],
  as_of: "2025-06-20",
  depends_on: [],
  start: 0,
  end: boundary - 1,
};
const partB = {
  label: "Câu 2",
  mode: "QHPL_STRUCTURE",
  status: "clarification",
  source: "clarification",
  source_ids: [],
  depends_on: ["Câu 1"],
  start: boundary,
  end: Array.from(query).length,
};
const raw = { version: 1, complete: false, parts: [partA, partB] };

test("the same public exam outline survives the final SSE payload and history sanitization", () => {
  const turn = { id: "exam", query, mode: "AUTO", action: "auto", state: "waiting" };
  const answer = "## Câu 1\n\nLời giải thứ nhất.\n\n## Câu 2\n\nBạn bổ sung dữ kiện.";
  const result = finishTurn(turn, {
    answer, sessionId: "sess", provenance: {},
    telemetry: {
      outcome: "answer", turn_id: 8,
      final_provenance: { exam: {
        ...raw, draft: "never store", parts: raw.parts.map((part) => ({ ...part, internal: "never store" })),
      } },
    },
  });
  assert.equal(result.state, "done");
  assert.equal(result.answer, answer);
  assert.deepEqual(result.provenance.exam, raw);
  assert.deepEqual(publicTurn(JSON.parse(JSON.stringify(result))).provenance.exam, raw);
  assert.equal(JSON.stringify(result).includes("never store"), false);
  assert.equal(publicTurn({ ...result, provenance: {} }).provenance.exam, undefined);
});

test("part excerpts use Unicode code point offsets over the complete original query", () => {
  assert.equal(examExcerpt(query, partA), "Câu 1. Nêu quy phạm.");
  assert.equal(examExcerpt(query, partB), "Câu 2. 👩‍⚖️ Phân loại quan hệ.");
  assert.equal(examExcerpt(query, { start: partB.start + 1, end: partB.end }), "âu 2. 👩‍⚖️ Phân loại quan hệ.");
  assert.equal(examExcerpt(query, { start: 0, end: partB.end + 5 }), undefined);
});

test("unknown versions, overlapping ranges, repeated labels, unknown dependencies and malformed statuses are excluded", () => {
  for (const invalid of [
    { ...raw, version: 2 },
    { ...raw, parts: [partA, { ...partB, label: partA.label }] },
    { ...raw, parts: [partA, { ...partB, depends_on: ["Câu 99"] }] },
    { ...raw, parts: [partA, { ...partB, depends_on: [partB.label] }] },
    { ...raw, parts: [partA, { ...partB, status: "pass" }] },
    { ...raw, parts: [partA, { ...partB, as_of: "2025-02-29" }] },
    { ...raw, parts: [partA, { ...partB, start: 0 }] },
    { ...raw, parts: [partA, { ...partB, end: 8000 }] },
    { ...raw, parts: [partA, { ...partB, label: "Câu\n2" }] },
    { ...raw, parts: [partA, { ...partB, source_ids: ["x", null] }] },
  ]) assert.equal(examMetadata(invalid, query), undefined);
  assert.deepEqual(examMetadata({ ...raw, complete: true }, query), raw);
});

test("dated scrutiny only accepts a saved edition for the part's date and rejects ambiguous editions", () => {
  const id = partA.source_ids[0];
  const base = { doc_type: "article", article_id: id, law_code: "BLDS", content: "Nội dung đã lưu" };
  const saved = { ...base, as_of: partA.as_of, document_number: "91/2015/QH13" };
  const later = { ...base, as_of: "2026-06-20", content: "Nội dung thay đổi" };
  assert.equal(selectPartSource([later, saved, { ...saved }], id, partA.as_of), saved);
  assert.equal(selectPartSource([base, later], id, partA.as_of), undefined);
  assert.equal(selectPartSource([saved, { ...saved, document_number: "x" }], id, partA.as_of), undefined);
  assert.equal(selectPartSource([base], id), base);
  assert.equal(selectPartSource([base, later], id), undefined);
  const textbook = { doc_type: "textbook", doc_id: id, content: "Học liệu" };
  assert.equal(selectPartSource([later, textbook], id, partA.as_of), undefined);
});

test("inline citations bind to the dated evidence of their own answer heading", () => {
  const id = partA.source_ids[0];
  const early = {
    doc_type: "article", article_id: id, law_code: "BLDS", article_number: 119,
    as_of: partA.as_of, content: "Nội dung tại ngày thứ nhất",
  };
  const late = { ...early, as_of: "2026-06-20", content: "Nội dung tại ngày thứ hai" };
  const datedExam = {
    ...raw, complete: true, parts: [
      partA, { ...partB, as_of: late.as_of, status: "answer", source_ids: [id] },
    ],
  };
  const result = annotate({
    id: "t1", mode: "AUTO", state: "done", action: "auto", query,
    answer: "## Câu 1\n\nĐiều 119 BLDS.\n\n## Câu 2\n\nĐiều 119 BLDS.",
    provenance: { exam: datedExam, statutory_hits: [late, early] },
  });
  assert.equal(result.links.length, 2);
  assert.deepEqual(result.links.map((link) => result.sources[link.index]), [early, late]);
  assert.deepEqual(result.conflicts, [false, false]);

  const missingEdition = annotate({
    id: "t1", mode: "AUTO", state: "done", action: "auto", query,
    answer: "## Câu khác\n\nĐiều 119 BLDS.\n\n## Câu 1\n\nĐiều 119 BLDS.",
    provenance: { exam: datedExam, statutory_hits: [late] },
  });
  assert.equal(missingEdition.links.length, 0);
  assert.equal(missingEdition.unresolved, 2);
});
