import { test } from "node:test";
test("limit the source caption when the saved audit confirms only the article", () => {
  assert.equal(assess(turn()).articleOnly, true);
  const proof = {
    guardrail: { citations: [{ article_id: id, clause_number: 1, verified: true }] },
  };
  assert.equal(assess(turn(proof)).articleOnly, false);
  assert.equal(
    assess(
      turn(
        proof,
        { statutory_hits: [{ ...article, content: "1. Điều kiện A.\na) Tùy trường hợp." }] },
        "Điểm a khoản 1 Điều 119 BLDS.",
      ),
    ).articleOnly,
    true,
  );
});
test("an article match cannot verify an absent clause or point", () => {
  const recorded = {
    guardrail: { citations: [{ article_id: id, clause_number: 1, verified: true }] },
  };
  for (const [text, reason] of [
    ["Khoản 9 Điều 119 BLDS.", false],
    ["Điểm b khoản 1 Điều 119 BLDS.", false],
    ["Khoản 1 Điều 119 BLDS.", true],
  ]) {
    const status = assess(turn(recorded, {}, text));
    assert.equal(status.law, reason, text);
    if (!reason) assert.ok(status.reasons.length);
  }
});
test("do not lose final guardrail evidence on fallback when restored twice", () => {
  const fallback = turn({
    outcome: "fallback",
    guardrail: { audit_target: "final_answer", claim_entailment: "CONTRADICTED", citations: [] },
  });
  assert.ok(assess(publicTurn(fallback)).reasons.some((r) => r.includes("mâu thuẫn")));
  const rejected = turn({
    outcome: "fallback",
    guardrail: {
      audit_target: "rejected_candidate",
      claim_entailment: "CONTRADICTED",
      citations: [],
    },
  });
  assert.ok(!assess(publicTurn(rejected)).reasons.some((r) => r.includes("mâu thuẫn")));
});
test("distinguish an actual textbook from a stale ID", () => {
  const proof = { verified_parts: { textbook_ids: ["book"] }, statutory_hits: [] };
  assert.ok(assess(turn({}, proof, "Học liệu.")).reasons.length);
  assert.deepEqual(
    assess(
      turn(
        {},
        { ...proof, textbook_hits: [{ doc_id: "book", doc_type: "textbook", content: "Ví dụ" }] },
        "Học liệu.",
      ),
    ).reasons,
    [],
  );
});

import assert from "node:assert/strict";
import { annotate, assess, checkedArticle, needsDateReview } from "../src/context/evidence.ts";
import { publicTurn } from "../src/context/history.ts";

const id = "BLDS2015_D119";
const article = {
  doc_type: "article",
  article_id: id,
  article_number: 119,
  law_code: "BLDS2015",
  is_active: true,
  as_of_status: "active_in_snapshot",
  effective_date: "2017-01-01",
  verification_source: "https://vbpl.vn/a",
  verification_status: "verified_official",
  content: "1. Điều kiện A.\r\n2. Điều kiện B.",
};
function turn(fields = {}, evidence = {}, sentence = "Theo khoản 1 Điều 119 BLDS.") {
  return publicTurn({
    id: "a",
    query: "Đề",
    answer: sentence,
    state: "done",
    mode: "FREE_CHAT",
    telemetry: { outcome: "answer", answer_source: "llm", ...fields },
    provenance: {
      as_of: "2026-12-13",
      statutory_hits: [article],
      verified_parts: { source_ids: [id] },
      ...evidence,
    },
  });
}

test("an interrupted or invalid calculation cannot confirm arithmetic", () => {
  const parts = { verified_parts: { symbolic_calculation: "complete" } };
  const t = turn({}, parts);
  assert.equal(assess(t).math, true);
  for (const value of [
    { ...t, state: "failed" },
    { ...t, state: "waiting" },
    { ...t, anchor: { status: "ERROR" } },
    ...["fallback", "error", "empty", "truncated"].map((outcome) => turn({ outcome }, parts)),
  ])
    assert.equal(assess(publicTurn(value)).math, false);
});

test("a list of clauses needs a link and proof for each member", () => {
  const verified = (n) => ({ article_id: id, clause_number: n, verified: true });
  const proof = { guardrail: { citations: [verified(1)] } };
  for (const phrase of ["Khoản 2 và khoản 1", "Các khoản 2, 1", "Khoản 2 và 1"]) {
    const t = turn(proof, {}, phrase + " Điều 119 BLDS 2015.");
    const refs = annotate(t);
    assert.deepEqual(
      refs.links.map((l) => l.clause),
      [2, 1],
      phrase,
    );
    assert.equal(assess(publicTurn(t)).articleOnly, true);
    assert.ok(assess(t).reasons.length);
    const full = turn({ guardrail: { citations: [verified(1), verified(2)] } }, {}, t.answer);
    assert.equal(assess(full).articleOnly, false);
    assert.equal(assess(full).law, true);
  }
  const missing = turn(proof, {}, "Khoản 4 và khoản 1 Điều 119 BLDS.");
  assert.equal(assess(missing).law, false);
  assert.equal(assess(turn(proof, {}, "Khoản 1 đến khoản 8 Điều 119 BLDS.")).law, false);
});

test("conflicting versions with the same article ID require review before deduplication", () => {
  for (const change of [
    { is_active: false },
    { effective_date: "2030-01-01" },
    { content: "1. Bản khác." },
    { as_of_status: "inactive" },
  ]) {
    const t = publicTurn(turn({}, { expanded_evidence: [{ ...article, ...change }] }));
    assert.equal(assess(t).law, false);
    assert.ok(assess(t).reasons.some((r) => r.includes("phiên bản")));
    assert.equal(checkedArticle(t.provenance.statutory_hits[0], t.provenance), false);
  }
  const same = turn(
    {},
    {
      expanded_evidence: [
        { ...article, is_active: 1, content: article.content.replace("\r\n", "\n") },
      ],
    },
  );
  assert.equal(assess(same).law, true);
});

test("guarded scope messages stay clean but legal free chat needs a source", () => {
  for (const source of ["model_identity", "scope_abstain", "scope_greeting"]) {
    assert.equal(assess(turn({ answer_source: source }, {}, "Xin chào")).reasons.length, 0);
  }
  for (const source of ["llm", "llm_repaired", undefined]) {
    assert.ok(
      assess(
        turn(
          { answer_source: source },
          { statutory_hits: [], verified_parts: {} },
          "Hợp đồng này có hiệu lực.",
        ),
      ).reasons.length,
    );
  }
});

test("preserve warnings from the saved evidence even without telemetry warnings", () => {
  const archived = turn(
    { warnings: [] },
    { warnings: ["Câu trả lời có thể chưa chính xác. Kiểm tra lại giả định."] },
  );
  const reasons = assess(publicTurn(archived)).reasons;
  assert.ok(reasons.includes("Kiểm tra lại giả định."));
  const t = turn({ warnings: ["Câu trả lời có thể chưa chính xác"] });
  assert.ok(assess(t).reasons.length);
});

test("a contradiction or missing excerpt cannot carry a blanket source confirmation", () => {
  for (const problem of [{ claim_entailment: "CONTRADICTED" }, { grounding_issue: true }]) {
    const checked = assess(turn({ guardrail: { audit_target: "final_answer", ...problem } }));
    assert.ok(checked.reasons.length);
    assert.equal(checked.law, false);
    assert.equal(
      assess(turn({ guardrail: { audit_target: "rejected_candidate", ...problem } })).law,
      true,
    );
  }
  const claim = {
    claim: "Theo khoản 1 Điều 119 BLDS.",
    source_id: id,
    quote: "1. Điều kiện A.",
    clause_number: 1,
  };
  assert.equal(assess(turn({}, { claim_links: [claim] })).law, true);
  for (const patch of [
    { quote: "Không có trong văn bản." },
    { source_id: "OTHER" },
    { quote: "2. Điều kiện B." },
  ]) {
    const t = turn({}, { claim_links: [{ ...claim, ...patch }] });
    assert.equal(assess(t).law, false);
    assert.ok(assess(t).reasons.length);
  }
});

test("validity uses a real calendar date, archived decision day and explicit inactive flags", () => {
  for (const diff of [
    { effective_date: "2025-02-29" },
    { effective_date: "2024-02-30" },
    { effective_date: "2024-04-31" },
    { is_active: 2 },
    { effective_date: "2027-01-01" },
  ]) {
    const h = { ...article, ...diff };
    assert.equal(needsDateReview(h, "2026-12-13"), true, JSON.stringify(diff));
    assert.equal(checkedArticle(h, turn().provenance), false);
  }
  assert.equal(needsDateReview(article, "2026-02-30"), true);
  assert.equal(needsDateReview({ ...article, effective_date: "2024-02-29" }, "2024-02-29"), false);
  assert.equal(needsDateReview(article, "2016-12-31"), true);
});

test("a fallback, empty or interrupted response never certifies the answer", () => {
  for (const outcome of ["fallback", "error", "empty", "truncated"]) {
    const a = assess(turn({ outcome }));
    assert.equal(a.law, false);
    assert.ok(a.reasons.length);
  }
});
