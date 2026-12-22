import assert from "node:assert/strict";
import { test } from "node:test";
import { answerOrigin } from "../src/context/answer-origin.ts";

test("labels a verified course explanation as academic material even when Qwen rejects all edits", () => {
  assert.equal(answerOrigin({
    state: "done", answer: "Theo học liệu.",
    telemetry: { answer_source: "academic_rule", model_attempted: true, model_fallback: true },
    provenance: { answer_source: "academic_rule", verified_parts: { textbook_ids: ["F-LEARNING:section:2.1.1"] } },
  }), "Giải thích theo học liệu");
});

test("does not give a verified academic label to a source-less response", () => {
  assert.equal(answerOrigin({
    state: "done", answer: "Theo học liệu.",
    telemetry: { answer_source: "academic_rule", model_attempted: false },
    provenance: { answer_source: "academic_rule" },
  }), "Chưa rõ nguồn lời giải");
});
