import { test } from "node:test";
import assert from "node:assert/strict";
import { annotate, assess } from "../src/context/evidence.ts";
import { examMetadata } from "../src/context/exam-response.ts";

const day = "2025-03-01";
const opening = { article_id: "BLDS2015_D611", article_number: 611, law_code: "BLDS2015",
  law_name: "Bộ luật Dân sự năm 2015", content: "1. Thời điểm mở thừa kế.",
  effective_date: "2017-01-01", verification_source: "https://vbpl.vn/nguon", doc_type: "article",
  as_of: day, verification_status: "verified_official", is_active: true, as_of_status: "active_in_snapshot" };
const family = { ...opening, law_code: "HNGD2014", article_number: 66, article_id: "HNGD2014_D66",
  law_name: "Luật Hôn nhân và gia đình năm 2014", content: "1. Khoản đầu.\n2. Tài sản chung được chia đôi." };
const transition = { ...opening, article_id: "BLDS2015_D688", article_number: 688,
  content: "Điều khoản chuyển tiếp." };
const part = { status: "answer", source: "symbolic", mode: "CIVIL_INHERIT",
  depends_on: [], source_ids: [opening.article_id, family.article_id], as_of: day };
const answer = "Khoản 1 Điều 611 BLDS 2015. Điều 688 BLDS 2015.\n\n" +
  "## Ý a\n\nKhoản 2 Điều 66 Luật Hôn nhân và gia đình 2014.\n\n## Ý b\n\nĐã đối chiếu.";
function turn(changes = {}) {
  return { id: "exam", mode: "AUTO", query: "Ý a.\nÝ b.", state: "done", answer,
    telemetry: { outcome: "answer", answer_source: "symbolic" },
    provenance: { as_of: day, answer_source: "symbolic", statutory_hits: [opening, family, transition],
      verified_parts: { source_ids: [opening.article_id, family.article_id, transition.article_id],
        symbolic_calculation: "complete" },
      exam: { version: 1, complete: true, preamble_sources: {
        source_ids: [opening.article_id, transition.article_id], as_of: day, as_of_until: "2025-03-31",
      }, parts: [
        { ...part, label: "Ý a", start: 0, end: 4 },
        { ...part, label: "Ý b", source_ids: [...part.source_ids, transition.article_id], start: 5, end: 9 },
      ] }, ...changes },
  };
}

test("shared preamble uses the parent-verified common edition and family statute qualifies exactly", () => {
  const t = turn();
  const evidence = annotate(t);
  assert.equal(evidence.unresolved, 0);
  assert.deepEqual(evidence.links.map((link) => [
    evidence.sources[link.index].article_id, link.clause,
  ]), [[opening.article_id, 1], [transition.article_id, undefined], [family.article_id, 2]]);
  assert.deepEqual(assess(t, evidence).reasons, []);
});

test("common preamble never reuses a different edition or searches after an unknown heading", () => {
  const value = turn();
  const parts = value.provenance.exam.parts;
  for (const change of [
    { ...value, provenance: { ...value.provenance, as_of: "2024-01-01" } },
    { ...value, provenance: { ...value.provenance, exam: { ...value.provenance.exam,
      preamble_sources: undefined } } },
    { ...value, provenance: { ...value.provenance, exam: { ...value.provenance.exam,
      preamble_sources: {...value.provenance.exam.preamble_sources, as_of_until: "2025-02-28"} } } },
    { ...value, answer: "## Ý ngoài đề\n\n" + value.answer },
    { ...value, provenance: { ...value.provenance, verified_parts: { source_ids: [] } } },
  ]) {
    const out = annotate(change);
    assert.ok(out.unresolved > 0);
    assert.ok(!out.links.some((link) => out.sources[link.index].article_id === opening.article_id));
  }
});

test("a named family law cannot be substituted by another code with the same article", () => {
  const t = turn({ statutory_hits: [opening, { ...family, law_code: "BLDS2015",
    law_name: opening.law_name, article_id: "BLDS2015_D66" }, transition] });
  const out = annotate(t);
  assert.equal(out.unresolved, 1);
  assert.equal(assess(t, out).law, false);
});

test("named family law still requires its recorded clause and year", () => {
  const base = turn();
  const wrongYear = annotate({ ...base, answer: answer.replace("gia đình 2014", "gia đình 2020") });
  assert.ok(wrongYear.unresolved > 0);
  const wrongClause = { ...base, answer: answer.replace("Khoản 2 Điều 66", "Khoản 9 Điều 66") };
  assert.ok(assess(wrongClause).reasons.some((reason) => /Không tìm thấy khoản/.test(reason)));
});

test("preamble metadata survives sanitization without widening its source scope", () => {
  const t = turn();
  assert.deepEqual(examMetadata(t.provenance.exam, t.query).preamble_sources,
    t.provenance.exam.preamble_sources);
  const outOfScope = { ...t, answer: t.answer.replace("Khoản 1 Điều 611 BLDS 2015.",
    "Khoản 2 Điều 66 Luật Hôn nhân và gia đình 2014.") };
  assert.equal(annotate(outOfScope).unresolved, 1);
  const changed = structuredClone(t.provenance.exam);
  changed.preamble_sources.as_of = "2025-08-99";
  assert.equal(examMetadata(changed, t.query).preamble_sources, undefined);
});
