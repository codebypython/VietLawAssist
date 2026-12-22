import { test } from "node:test";

test("follow explicit government links in a signed-source description", () => {
  const gov = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/9/135-vbhn-vpqh.pdf#page=5";
  const described = "135/VBHN-VPQH, Điều 9, trang 5: " + gov + " | bổ sung: https://vbpl.vn/law";
  assert.equal(evidence.articleUrl({ verification_source: described }), gov);
  for (const link of [
    "https://example.invalid/?target=" + gov,
    "https://user@vbpl.vn/",
    "Nguồn: https://vbpl.vn.invalid/a",
    "Nguồn: https://vbpl.vn@example.invalid/",
  ])
    assert.equal(evidence.articleUrl({ verification_source: link }), undefined);
});

test("the age solver also places the clause after the article number", () => {
  const refs = evidence.annotate(stored(article, "Điều 651 Khoản 2 Bộ luật Dân sự 2015."));
  assert.equal(refs.links[0].clause, 2);
  assert.equal(refs.links[0].text, "Điều 651 Khoản 2 Bộ luật Dân sự 2015");
  assert.equal(evidence.annotate(stored(article, "Điều 651 khoản 2 BLHS")).links.length, 0);
});

test("render a refusal in Vietnamese while keeping the original answer for follow-up", () => {
  const answer =
    "**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**\n\n- **Lý do (ABSTAIN_MISSING_ARTICLE):** Chưa đủ căn cứ cho các trích dẫn được yêu cầu (BLDS2015 Khoản 1 Điều 466).";
  const t = {
    ...stored(null, answer),
    telemetry: { outcome: "abstain", answer_source: "retrieval_abstain" },
  };
  const display = evidence.annotate(t).markdown;
  assert.doesNotMatch(display, /ABSTAIN|BLDS2015|\[TỪ CHỐI/);
  assert.match(display, /Bộ luật Dân sự 2015 Khoản 1 Điều 466/);
  assert.match(display, /Chưa đủ căn cứ cho các trích dẫn/);
  assert.equal(t.answer, answer);
  assert.equal(evidence.annotate(stored(null, answer)).markdown, answer);
});

test("do not show a positive source indicator when the answer has additional unverified citations", () => {
  assert.equal(evidence.assess(stored(article, "Điều 651 và Điều 922 BLDS.")).law, false);
  const t = stored();
  t.telemetry.guardrail = { unverified: true };
  assert.equal(evidence.assess(t).law, false);
});

test("a missing verification link or source date cannot confirm a current citation", () => {
  for (const diff of [
    { verification_source: "" },
    { effective_date: undefined },
    { effective_date: "không rõ" },
  ]) {
    const t = stored({ ...article, ...diff });
    assert.equal(evidence.assess(t).law, false);
    assert.ok(evidence.assess(t).reasons.length);
  }
});
import assert from "node:assert/strict";
import * as evidence from "../src/context/evidence.ts";
import { currentKey, publicTurn, restore } from "../src/context/history.ts";

const id = "BLDS2015_D651";
const article = {
  article_id: id,
  article_number: 651,
  law_name: "Bộ luật Dân sự năm 2015",
  law_code: "BLDS2015",
  doc_type: "article",
  content: "1. Thứ tự\nđ) Nội dung lưu.\n2. Khoản hai.",
  effective_date: "2017-01-01",
  is_active: true,
  as_of_status: "active_in_snapshot",
  verification_status: "verified_official",
  verification_source: "https://vbpl.vn/a",
};
function stored(hit = article, answer = "Điểm đ khoản 1 Điều 651 BLDS 2015.", links = []) {
  return publicTurn({
    id: "A",
    state: "done",
    mode: "AUTO",
    answer,
    query: "Đề",
    telemetry: {
      as_of: "2026-12-13",
      outcome: "answer",
      final_provenance: {
        statutory_hits: hit ? [hit] : [],
        verified_parts: { source_ids: [id], symbolic_calculation: "complete" },
        claim_links: links,
      },
    },
  });
}

test("do not confirm official law based solely on an article ID", () => {
  for (const hit of [
    null,
    { ...article, verification_status: "curated_unverified" },
    { ...article, verification_status: undefined },
    { ...article, is_active: 0 },
    { ...article, as_of_status: "historical_or_inactive" },
    { ...article, effective_date: "2027-01-01" },
    { ...article, deprecation_warning: "Cần xem lại" },
  ]) {
    const check = evidence.assess(stored(hit));
    assert.equal(check.law, false);
    assert.equal(check.math, true);
    assert.ok(check.reasons.some((r) => r.includes("Chỉ kiểm chứng được phép tính")));
  }
  assert.equal(evidence.assess(stored()).law, true);
});

test("keep the exact excerpt with the right clause and article even after restore", () => {
  const claim = "Điểm đ khoản 1 Điều 651 BLDS 2015 bảo vệ quyền lợi.";
  const cited = { claim, source_id: id, quote: "đ) Nội dung lưu.", clause_number: 1, point: "đ" };
  const saved = stored(article, claim + "\n\nKhoản 2 Điều 651 BLDS.", [cited]);
  const refs = evidence.annotate(publicTurn(saved)).links;
  assert.equal(refs.length, 2);
  assert.equal(refs[0].quote, cited.quote);
  assert.equal(refs[1].quote, undefined);
  assert.equal(refs[1].clause, 2);
  assert.equal(
    evidence.annotate(stored(article, claim, [{ ...cited, clause_number: 2 }])).links[0].quote,
    undefined,
  );
  assert.equal(
    evidence.annotate(stored(article, claim, [{ ...cited, source_id: "OTHER" }])).links[0].quote,
    undefined,
  );
});

test("never turn an explicit citation to another law into a link to the civil code", () => {
  for (const name of [
    "Hiến pháp 2013",
    "BLTTHS",
    "Luật khác",
    "BHXH",
    "HNGĐ",
    "Nghị quyết số 2",
    "Pháp lệnh A",
  ]) {
    const value = evidence.annotate(stored(article, "Điều 651 " + name));
    assert.equal(value.links.length, 0, name);
    assert.ok(value.unresolved, name);
  }
});

test("compare archived text and metadata before showing current corpus content", () => {
  const lookup = { ...article, content: article.content.replaceAll("\n", "\r\n") };
  assert.equal(evidence.sourceChanged(article, lookup), false);
  for (const diff of [
    { content: "Nội dung khác" },
    { law_code: "OTHER" },
    { effective_date: "2030-01-01" },
    { is_active: 0 },
    { verification_status: "unverified" },
  ]) {
    assert.equal(evidence.sourceChanged(article, { ...lookup, ...diff }), true);
  }
  assert.equal(evidence.sourceChanged(article, { ...lookup, is_active: 1 }), false);
});

test("track each cited point, even with multiple points in one claim", () => {
  const claim = "Điểm a và điểm đ khoản 1 Điều 651 BLDS.";
  const refs = ["a", "đ"].map((point) => ({
    source_id: id,
    claim,
    quote: point + ") Trích đoạn",
    clause_number: 1,
    point,
  }));
  const out = evidence.annotate(stored(article, claim, refs));
  assert.deepEqual(out.links.map((l) => l.point).sort(), ["a", "đ"]);
  assert.equal(new Set(out.links.map((l) => l.href)).size, 2);
  assert.ok(out.links.every((l) => out.markdown.includes(l.href)));
});

test("restore dated lettered citations with their own excerpts and no integer fallback", () => {
  for (const [code, article, clause, day, label, snippet] of [
    ["PCTN2018", 8, "3a", "2026-12-14", "Luật Phòng, chống tham nhũng 2018", "Ngăn chặn, hủy bỏ thông tin"],
    ["VBQPPL2015", 4, "8a", "2021-03-01", "Luật Ban hành văn bản quy phạm pháp luật 2015", "Thông tư liên tịch"],
  ]) {
    const answer = "Khoản " + clause + " Điều " + article + " " + label;
    const id = code + "_D" + article;
    const hit = {
      doc_id: id, article_id: id, doc_type: "article",
      law_code: code, article_number: article,
      verification_source: "https://vbpl.vn/",
      verification_status: "verified_official",
      as_of_status: "active_in_snapshot", effective_date: "2020-01-01",
      as_of: day, clause_number: clause,
      content: clause[0] + ". Khoản khác.\n" + clause + ". " + snippet + ".\n" +
        (Number(clause[0]) + 1) + ". Đoạn khác.",
    };
    const link = {
      claim: answer, source_id: id, quote: snippet, clause_number: clause.toUpperCase(),
    };
    const build = (changes = {}, linkChanges = {}) => {
      const turn = stored(null, answer);
      const proof = {
        ...turn,
        provenance: {
          as_of: day, statutory_hits: [{ ...hit, ...changes }],
          claim_links: [{ ...link, ...linkChanges }],
          verified_parts: { source_ids: [id] },
        },
      };
      const result = restore((key) => key === currentKey ? JSON.stringify({
        activeId: "study", sessions: [{ id: "study", title: "Tra cứu", turns: [proof] }],
      }) : null);
      assert.equal(result.sessions[0]?.turns?.length, 1);
      return result.sessions[0].turns[0];
    };
    const restored = build();
    assert.equal(restored.provenance.as_of, day);
    assert.equal(restored.provenance.statutory_hits[0].clause_number, clause);
    assert.equal(restored.provenance.claim_links[0].clause_number, clause);
    const view = evidence.annotate(restored);
    assert.deepEqual(view.links.map((row) => [row.clause, row.quote]), [[clause, snippet]]);
    assert.equal(view.unresolved, 0);
    assert.equal(evidence.matchesExcerpt(hit, { clause_number: clause, quote: "Khoản khác" }), false);
    assert.equal(evidence.matchesExcerpt(hit, { clause_number: Number(clause[0]), quote: snippet }), false);

    for (const rejected of [
      build({ content: clause[0] + ". " + snippet + "." }),
      build({}, { quote: "Đoạn khác" }),
      build({}, { quote: undefined }),
      build({ verification_status: "curated_unverified" }),
      build({}, { clause_number: Number(clause[0]) }),
    ]) {
      const result = evidence.annotate(rejected);
      assert.equal(result.links.length, 0);
      assert.equal(result.unresolved, 1);
    }
  }
});
