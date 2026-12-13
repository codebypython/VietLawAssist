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

test("a shared trailing code qualifies each explicit clause in a comparison", () => {
  const original = turn();
  for (const [query, missing] of [
    ["So sánh khoản 1 Điều 117 và khoản 1 Điều 119 BLDS 2015", [[117, 1, undefined]]],
    [
      "Điểm đ khoản 2 Điều 117, khoản 1 Điều 118 và khoản 1 Điều 119 Bộ luật Dân sự",
      [
        [117, 2, "đ"],
        [118, 1, undefined],
      ],
    ],
    ["Khoản 2 Điều 117 với khoản 1 Điều 119 BLDS 2015", [[117, 2, undefined]]],
    ["Điều 117. Khoản 1 Điều 119 BLDS 2015", []],
    ["Khoản 1 Điều 117 và khoản 1 Điều 119 BLDS 2005", []],
    ["Khoản 1 Điều 117 BLHS và khoản 1 Điều 119 BLDS 2015", [[117, 1, undefined]]],
  ]) {
    for (const t of [{ ...original, query }, publicTurn({ ...original, query })]) {
      const actual = assess(t);
      assert.deepEqual(
        actual.gaps.map((x) => [x.articleNumber, x.clause, x.point]),
        missing,
        query,
      );
      assert.equal(actual.law, !missing.length, query);
    }
  }
});

test("explicit scope omissions do not apply to negated conclusions or later requests", () => {
  const h = { ...article, article_id: "BLDS2015_D651", article_number: 651 };
  const t = turn(
    {},
    { statutory_hits: [h], verified_parts: { source_ids: [h.article_id] } },
    "Theo Điều 651 BLDS 2015.",
  );
  for (const [query, expected] of [
    ["Không xét Điều 644 BLDS 2015. Chỉ xác định hàng thừa kế theo Điều 651 BLDS 2015", true],
    ["Bỏ qua khoản 1 Điều 644 BLDS. Xét Điều 651 BLDS.", true],
    ["Không xét Điều 644 BLDS. Vậy Điều 644 BLDS quy định gì?", false],
    ["Vì sao không xét Điều 644 BLDS?", false],
    ["Không xét Điều 644 BLDS có đúng không?", false],
    ["Không xét Điều 644 BLDS và Điều 650 BLDS. So sánh Điều 650 BLDS và Điều 651 BLDS.", false],
    ["Không áp dụng Điều 644 BLDS 2015 là đúng hay sai?", false],
    ["Đề không xét Điều 644 BLDS nhưng em muốn kiểm tra.", false],
  ]) {
    assert.equal(assess(publicTurn({ ...t, query })).law, expected, query);
  }
});

test("the last law in a clause comparison cannot bind an earlier clause to another code", () => {
  const other = {
    ...article,
    article_id: "BLHS2015_D117",
    law_code: "BLHS2015",
    article_number: 117,
  };
  const t = turn(
    {},
    { statutory_hits: [article, other], verified_parts: { source_ids: [id, other.article_id] } },
    "So sánh khoản 1 Điều 117 và khoản 1 Điều 119 BLDS.",
  );
  assert.equal(assess(t).law, false);
  const civil = { ...other, article_id: "BLDS2015_D117", law_code: "BLDS2015" };
  const ok = turn(
    {},
    {
      statutory_hits: [article, civil, other],
      verified_parts: { source_ids: [id, civil.article_id] },
    },
    t.answer,
  );
  assert.equal(assess(ok).law, true);
});

test("an official source for another article must not certify the requested provision", () => {
  const wrong = { ...article, article_id: "BLDS2015_D129", article_number: 129 };
  const t = turn(
    {},
    {
      statutory_hits: [article, wrong],
      verified_parts: { source_ids: [id, wrong.article_id] },
    },
    "Theo Điều 129 BLDS 2015.",
  );
  t.query = "Minh hỏi về khoản 1 Điều 119 BLDS 2015. Đúng hay sai?";
  for (const current of [t, publicTurn(t), publicTurn(publicTurn(t))]) {
    const result = assess(current);
    assert.equal(result.law, false);
    assert.ok(result.reasons.some((s) => s.includes("Khoản 1 điều 119 BLDS 2015")));
    assert.ok(result.reasons.every((s) => !s.includes("Minh")));
    assert.deepEqual(
      result.gaps.map((x) => x.articleNumber),
      [119],
    );
  }
  const otherLaw = { ...t, query: "Điều 129 BLHS 2015 quy định gì?" };
  assert.equal(assess(otherLaw).law, false);
  assert.equal(assess({ ...t, query: "Điều 129 BLDS 2015 quy định gì?" }).law, true);
});

test("cover each explicitly requested clause, point and article, without filling in ranges", () => {
  const t = turn(
    {},
    {
      statutory_hits: [
        { ...article, content: "1. Điều kiện A.\na) Một.\nb) Hai.\n2. Điều kiện B." },
      ],
    },
    "Điểm a khoản 1 Điều 119 BLDS 2015.",
  );
  for (const [query, expected] of [
    ["Khoản 1 Điều 119 BLDS?", []],
    ["Điểm a khoản 1 Điều 119 BLDS?", []],
    ["Điểm b khoản 1 Điều 119 BLDS?", [[119, 1, "b"]]],
    ["Khoản 2 và khoản 1 Điều 119 Bộ luật Dân sự 2015?", [[119, 2, undefined]]],
    ["Điều 117 và Điều 119 BLDS 2015?", [[117, undefined, undefined]]],
    [
      "Các Điều 117, 118 và 119 BLDS?",
      [
        [117, undefined, undefined],
        [118, undefined, undefined],
      ],
    ],
    ["Điều 119 BLHS 2015?", [[119, undefined, undefined]]],
    ["Điều 119 BLDS 2005?", []],
    ["Điều 119?", []],
  ]) {
    const result = assess({ ...t, query });
    assert.deepEqual(
      result.gaps.map((x) => [x.articleNumber, x.clause, x.point]),
      expected,
      query,
    );
  }
  const specific = { ...t, query: "Theo khoản 1 Điều 119 BLDS?", answer: "Đọc Điều 119 BLDS." };
  assert.equal(assess(specific).law, false);
  const broader = publicTurn({
    ...t,
    query: "Theo khoản 1 Điều 119 BLDS?",
    answer: "Có điều kiện.",
    provenance: {
      ...t.provenance,
      claim_links: [
        { claim: "Có điều kiện.", source_id: id, quote: "Điều kiện A.", clause_number: 1 },
      ],
    },
  });
  assert.deepEqual(assess(broader).gaps, []);
  assert.equal(assess(broader).law, true);
});

test("guarded messages, requests to clarify and incomplete streams do not infer missing authorities", () => {
  for (const token of [
    "scope_abstain",
    "model_identity",
    "scope_greeting",
    "clarification",
    "error",
  ]) {
    const t = turn(
      {
        answer_source: token,
        outcome: ["clarification", "error"].includes(token) ? token : "answer",
      },
      {},
      "Cần bổ sung thông tin.",
    );
    assert.deepEqual(assess({ ...t, query: "Điều 129 BLDS?" }).gaps, []);
  }
});

test("only a citation linked to the final answer can substantiate a source confirmation", () => {
  for (const answer of [
    "Theo quy định chung.",
    "Xem [Điều 119 BLDS](https://example.org)",
    "Nội dung: `Điều 119 BLDS`",
  ]) {
    const t = turn({}, {}, answer);
    assert.equal(assess(t).law, false);
    assert.ok(assess(t).reasons.length);
  }
});

test("a shared law qualifier applies to all articles and ranges never get a blanket badge", () => {
  const h = { ...article, article_id: "BLDS2015_D117", article_number: 117 };
  const multiple = (s) =>
    turn(
      {},
      { statutory_hits: [article, h], verified_parts: { source_ids: [id, h.article_id] } },
      s,
    );
  for (const s of ["Điều 117 và Điều 119 BLDS 2015.", "Các Điều 117, 119 BLDS."]) {
    const t = multiple(s);
    assert.deepEqual(
      annotate(t).links.map((l) => l.index),
      [1, 0],
    );
    assert.equal(assess(t).law, true);
  }
  for (const s of [
    "Điều 117 và Điều 119 BLHS 2015.",
    "Điều 117, 119 BLDS 2005.",
    "Điều 117, 119 Luật khác.",
  ]) {
    assert.equal(annotate(multiple(s)).links.length, 0, s);
    assert.equal(assess(multiple(s)).law, false);
  }
  assert.equal(assess(multiple("Điều 117 đến Điều 119 BLDS.")).law, false);
  assert.equal(assess(multiple("Điều 117–119 BLDS.")).law, false);
});

test("true/false evidence is a rule check, never an arithmetic guarantee", () => {
  const complete = { symbolic_calculation: "complete", source_ids: [id] };
  const t = turn({ mode: "TRUE_FALSE", answer_source: "symbolic" }, { verified_parts: complete });
  for (const item of [t, publicTurn(t)]) {
    const check = assess(item);
    assert.equal(check.math, false);
    assert.equal(check.statement, true);
    assert.equal(check.law, true);
  }
  const noLaw = { ...t, provenance: { verified_parts: { symbolic_calculation: "complete" } } };
  assert.equal(assess(noLaw).law, false);
  assert.ok(assess(noLaw).reasons.length);
  assert.doesNotMatch(assess(noLaw).reasons.join(" "), /phép tính/i);
  for (const patch of [{ state: "failed" }, { anchor: { status: "CONDITIONAL" } }]) {
    assert.equal(assess({ ...t, ...patch }).statement, false);
  }
});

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
