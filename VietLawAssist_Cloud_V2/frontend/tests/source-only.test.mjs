import { test } from "node:test";
import assert from "node:assert/strict";
import { answerOrigin } from "../src/context/answer-origin.ts";
import { annotate, assess } from "../src/context/evidence.ts";
import { finishTurn, priorHistory, publicTurn } from "../src/context/history.ts";

const result = {
  sessionId: "test",
  answer: "Chưa kiểm chứng được câu trả lời đầy đủ.\n\n- Điều 651 BLDS 2015",
  provenance: { answer_source: "llm" },
  telemetry: {
    answer_source: "evidence_only", outcome: "fallback", raw_llm_used: true,
    model_attempted: true, model_fallback: false,
    final_provenance: {
      answer_source: "evidence_only",
      statutory_hits: [{
        doc_type: "article", article_id: "BLDS2015_651", article_number: 651,
        law_code: "BLDS2015", verification_status: "verified_official",
        verification_source: "https://vbpl.vn/", effective_date: "2017-01-01",
      }],
    },
  },
};
const turn = finishTurn({ id: "t", query: "Điều 651 BLDS 2015", mode: "AUTO" }, result);

test("a completed stream with only references is not a solution, even after reopening", () => {
  for (const t of [turn, publicTurn(turn)]) {
    assert.equal(t.state, "done");
    assert.equal(answerOrigin(t), "Chỉ có căn cứ tham khảo");
    assert.equal(t.answer, result.answer);
    assert.equal(annotate(t).links.length, 1);
    assert.equal(assess(t).law, false);
    assert.deepEqual(priorHistory({ turns: [t] }), []);
    assert.ok(!assess(t).reasons.includes("Lời giải có thể chưa đầy đủ."));
  }
});

test("legacy evidence entries cannot claim successful verification or feed a follow-up", () => {
  for (const outcome of ["answer", undefined]) {
    const t = publicTurn({
      ...turn, telemetry: { outcome, warnings: ["Kiểm tra ngày áp dụng."] },
      provenance: {
        ...turn.provenance,
        verified_parts: { symbolic_calculation: "complete", source_ids: ["BLDS2015_651"] },
      },
    });
    assert.equal(answerOrigin(t), "Chỉ có căn cứ tham khảo");
    const check = assess(t);
    assert.equal(check.law || check.statement || check.math, false);
    assert.ok(check.reasons.includes("Kiểm tra ngày áp dụng."));
    assert.deepEqual(priorHistory({ turns: [t] }), []);
  }
});

test("when the response has no usable references, do not promise attached sources", () => {
  const t = publicTurn({ ...turn, answer: "Chưa kiểm chứng được câu trả lời đầy đủ.", provenance: {} });
  assert.equal(annotate(t).sources.length, 0);
  assert.equal(answerOrigin(t), "Chưa có lời giải");
});

test("contradictions, transport errors and requests for more information stay distinct", () => {
  for (const [left, right] of [["llm", "evidence_only"], ["evidence_only", "symbolic"]]) {
    const conflict = {
      ...turn, telemetry: { outcome: "fallback", answer_source: left },
      provenance: { answer_source: right },
    };
    assert.equal(answerOrigin(conflict), "Chưa rõ nguồn lời giải");
    assert.ok(assess(conflict).reasons.some((v) => v.includes("không nhất quán")));
  }
  for (const outcome of ["abstain", "clarification", "truncated", "empty", "error"]) {
    assert.equal(answerOrigin({ ...turn, telemetry: { outcome } }), undefined);
  }
  assert.equal(answerOrigin({ ...turn, state: "failed" }), undefined);
  assert.equal(answerOrigin({ ...turn, state: "waiting" }), undefined);
});
