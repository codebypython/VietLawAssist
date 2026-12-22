import { test } from "node:test";

test("a fallback stores a known reason without exposing untrusted worker details", () => {
  for (const [code, note] of Object.entries({
    rejected: "không qua kiểm tra",
    timeout: "quá thời gian",
    unavailable: "chưa sẵn sàng",
    incomplete: "chưa hoàn tất",
    empty: "không trả về nội dung",
  })) {
    const turn = saved(
      {},
      {
        model_attempted: true,
        model_fallback: true,
        model_fallback_reason: code,
        answer_source: "evidence_rule",
      },
    );
    assert.equal(turn.provenance.model_attempted, true);
    assert.equal(turn.provenance.model_fallback, true);
    assert.equal(turn.provenance.model_fallback_reason, code);
    assert.match(answerOrigin(turn), /^Dự phòng/);
    assert.ok(answerOrigin(turn).includes(note));
  }
  const broken = saved({
    model_attempted: 1,
    model_fallback: true,
    model_fallback_reason: "secret",
    answer_source: "symbolic",
  });
  assert.equal(broken.telemetry.model_attempted, undefined);
  assert.match(answerOrigin(broken), /^Dự phòng/);
  assert.ok(!JSON.stringify(broken).includes("secret"));
  const conflict = saved({ answer_source: "llm", final_provenance: { answer_source: "symbolic" } });
  assert.equal(answerOrigin(conflict), "Chưa rõ nguồn lời giải");
  assert.equal(
    answerOrigin(saved({ answer_source: "llm", model_attempted: false })),
    "Chưa rõ nguồn lời giải",
  );
  assert.equal(
    answerOrigin(saved({ answer_source: "llm", model_fallback: true })),
    "Lời giải dự phòng",
  );
});

import assert from "node:assert/strict";
import { publicTurn, finishTurn } from "../src/context/history.ts";
import { answerOrigin } from "../src/context/answer-origin.ts";

const base = { id: "1", state: "done", mode: "AUTO", query: "Đề", answer: "Lời giải." };
const saved = (telemetry, provenance) =>
  publicTurn(publicTurn({ ...base, telemetry: { outcome: "answer", ...telemetry }, provenance }));

test("only the final answer can be attributed to the model, before and after restore", () => {
  for (const source of ["llm", "llm_repaired"]) {
    const result = finishTurn(base, {
      sessionId: "demo",
      provenance: { answer_source: "symbolic" },
      telemetry: {
        outcome: "answer",
        raw_llm_used: true,
        answer_source: source,
        final_provenance: { answer_source: source },
      },
      answer: "Nội dung đã kiểm tra.",
    });
    for (const turn of [result, publicTurn(result)]) {
      assert.equal(turn.telemetry.raw_llm_used, true);
      assert.equal(
        answerOrigin(turn),
        source === "llm" ? "Mô hình soạn lời giải" : "Mô hình soạn và hiệu chỉnh lời giải",
      );
    }
  }
});

test("a model draft alone does not imply model authorship of the final text", () => {
  for (const source of ["symbolic", "evidence_rule"]) {
    const rules = saved({ answer_source: source, raw_llm_used: false });
    assert.equal(rules.telemetry.raw_llm_used, false);
    assert.match(answerOrigin(rules), /quy tắc/);
    const fallback = saved({ answer_source: source, raw_llm_used: true, outcome: "fallback" });
    assert.match(answerOrigin(fallback), /Dự phòng.*quy tắc/);
    assert.doesNotMatch(answerOrigin(fallback), /Mô hình soạn/);
  }
  assert.equal(answerOrigin(saved({ raw_llm_used: true })), "Chưa rõ nguồn lời giải");
  assert.equal(
    answerOrigin(saved({ answer_source: "llm", raw_llm_used: false })),
    "Chưa rõ nguồn lời giải",
  );
  assert.equal(
    answerOrigin(saved({ answer_source: "llm", outcome: "fallback" })),
    "Lời giải dự phòng",
  );
});

test("support older saved answers and ignore misleading metadata and non-answer states", () => {
  assert.equal(answerOrigin(saved({}, { answer_source: "llm" })), "Mô hình soạn lời giải");
  assert.equal(answerOrigin(saved({ answer_source: "future_source" })), "Chưa rõ nguồn lời giải");
  assert.equal(answerOrigin(saved({ answer_source: "constructor" })), "Chưa rõ nguồn lời giải");
  const plain = saved({ raw_llm_used: "true", rejected_draft_audits: ["secret"] });
  assert.equal(plain.telemetry.raw_llm_used, undefined);
  assert.ok(!JSON.stringify(plain).includes("secret"));
  for (const outcome of ["clarification", "abstain", "truncated", "error", "empty"])
    assert.equal(answerOrigin(saved({ outcome, answer_source: "llm" })), undefined);
  for (const state of ["waiting", "failed"])
    assert.equal(answerOrigin({ ...saved({ answer_source: "llm" }), state }), undefined);
  for (const source of ["scope_abstain", "model_identity", "scope_greeting", "retrieval_abstain"])
    assert.equal(answerOrigin(saved({ answer_source: source })), undefined);
});
