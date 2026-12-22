import { test } from "node:test";
import assert from "node:assert/strict";
import { annotate, assess, officialUrl, courseUrl } from "../src/context/evidence.ts";
import { finishTurn, publicTurn } from "../src/context/history.ts";

const article = {
  doc_type: "article",
  law_code: "BLDS2015",
  article_number: 651,
  article_id: "BLDS2015_651",
  law_name: "Bộ luật Dân sự 2015",
  verification_status: "verified_official",
  verification_source: "https://vbpl.vn/a",
  source_doc: "91/2015/QH13",
  effective_date: "2017-01-01",
};
const provenance = {
  statutory_hits: [article],
  expanded_evidence: [article],
  verified_parts: { source_ids: ["BLDS2015_651"] },
};
const base = {
  id: "t1",
  mode: "AUTO",
  state: "done",
  action: "auto",
  query: "đề",
  answer: "Điểm a khoản 1 Điều 651 BLDS 2015. Điều 651 Bộ luật Dân sự 2015.",
  provenance,
  telemetry: { outcome: "answer" },
};

test("link every occurrence to one source, preserve the original and distinguish clauses", () => {
  const v = annotate(base);
  assert.equal(v.sources.length, 1);
  assert.equal(v.links.length, 2);
  assert.equal(v.links[0].clause, 1);
  assert.equal(v.links[0].point, "a");
  assert.ok(v.markdown.includes(v.links[1].href));
  assert.notEqual(v.links[0].href, v.links[1].href);
  assert.equal(v.links[1].clause, undefined);
  assert.equal(base.answer.includes("#"), false);
});
test("the slow-network view uses the same public answer before citation markup", () => {
  const annotated = annotate(base);
  assert.equal(annotated.preview, base.answer);
  assert.ok(!annotated.preview.includes("#cite-"));
  const blocked = annotate({
    ...base,
    answer: "- **Lý do (ABSTAIN_TEST):** BLDS2015",
    telemetry: { answer_source: "retrieval_abstain" },
  });
  assert.equal(blocked.preview, "- **Lý do** Bộ luật Dân sự 2015");
  assert.equal(blocked.preview, blocked.markdown);
});

test("do not attribute another law, code, existing hyperlink or ambiguous article", () => {
  const ambiguous = {
    ...provenance,
    statutory_hits: [
      article,
      {
        ...article,
        article_id: "BLHS2015_651",
        law_code: "BLHS2015",
        law_name: "Bộ luật Hình sự 2015",
      },
    ],
  };
  assert.equal(annotate({ ...base, provenance: ambiguous, answer: "Điều 651" }).links.length, 0);
  for (const answer of [
    "Điều 651 BLHS 2015",
    "Điều 651 Luật khác",
    "Điều 651a BLDS",
    "Điều 651 BLDS 2005",
    "\x60Điều 651\x60",
    "[Điều 651](https://vbpl.vn)",
  ]) {
    assert.equal(annotate({ ...base, answer }).links.length, 0, answer);
  }
});
test("public history preserves evidence, rejects unsafe URLs and warns on rejected final claim", () => {
  const t = publicTurn({
    ...base,
    telemetry: {
      outcome: "answer",
      guardrail: { audit_target: "final_answer", claim_entailment: "CONTRADICTED", citations: [] },
    },
  });
  assert.equal(
    officialUrl(t.provenance.statutory_hits[0].verification_source),
    "https://vbpl.vn/a",
  );
  for (const url of [
    "javascript:alert(1)",
    "https://vbpl.vn.invalid/a",
    "https://user@vbpl.vn",
    "http://vbpl.vn/a",
  ])
    assert.equal(officialUrl(url), undefined);
  assert.equal(
    courseUrl({
      page: 12,
      source_url: "https://example.edu/a.pdf",
      license: "CC BY 3.0",
      page_verified: true,
    }),
    "https://example.edu/a.pdf#page=12",
  );
  assert.equal(courseUrl({ page: 12, source_url: "https://example.edu/a.pdf" }), undefined);
  assert.ok(assess(t).reasons.length);
  assert.deepEqual(assess(publicTurn(t)), assess(t));
  assert.equal(
    assess({
      ...t,
      telemetry: {
        outcome: "answer",
        guardrail: {
          audit_target: "rejected_candidate",
          claim_entailment: "CONTRADICTED",
          citations: [],
        },
      },
    }).reasons.length,
    0,
  );
});
test("math alone cannot certify law, stale and unverified evidence require review", () => {
  const math = assess({
    ...base,
    provenance: { verified_parts: { symbolic_calculation: "complete" } },
  });
  assert.equal(math.math, true);
  assert.equal(math.law, false);
  assert.ok(math.reasons.length);
  assert.ok(
    assess({
      ...base,
      provenance: { ...provenance, statutory_hits: [{ ...article, is_active: 0 }] },
    }).reasons.length,
  );
  assert.ok(
    assess({
      ...base,
      provenance: { ...provenance, statutory_hits: [{ ...article, effective_date: "2099-06-01" }] },
    }).reasons.length,
  );
  assert.ok(assess({ ...base, answer: "Điều 651 BLDS và Điều 999 BLDS." }).reasons.length);
});
test("storage error retains available answer with a distinct warning", () => {
  const t = finishTurn(base, { ...base, error: { code: "HISTORY_UNCONFIRMED" } });
  assert.equal(t.state, "failed");
  assert.equal(t.answer, base.answer);
  assert.match(t.notice, /chưa xác nhận đã lưu/);
});
