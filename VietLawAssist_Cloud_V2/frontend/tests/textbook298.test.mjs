import assert from "node:assert/strict";
import test from "node:test";
import { annotate, assess } from "../src/context/evidence.ts";
import { publicTurn } from "../src/context/history.ts";

import { readFileSync } from "node:fs";
import { catalogKind, checkCitations, pdfDigest } from "../src/context/textbook.ts";
import { createHash } from "node:crypto";

const digest = (s) => createHash("sha256").update(s).digest("hex");

test("exact literal SHA, changed answer and prompt hash mismatch after restoring saved records", async () => {
  const answer = "🏫 Đây là câu minh họa trong dữ liệu riêng.";
  const prompt_sha256 = digest("fixture");
  const c = {
    ...citation,
    prompt_sha256,
    match_type: "literal",
    match_sha256: digest(answer.slice(3)),
    answer_start: 3,
    answer_end: answer.length,
  };
  const record = (edit = {}) => ({
    textbook298: { ...trace, hits: [{ ...hit, prompt_sha256 }], citations: [{ ...c, ...edit }] },
  });
  const good = record();
  await checkCitations(good, answer);
  assert.equal(good.textbook298.citations.length, 1);
  for (const [edit, text] of [
    [{}, answer.replace("câu", "kỳ ")],
    [{ match_sha256: undefined }, answer],
    [{ prompt_sha256: digest("other") }, answer],
    [{ match_type: "rank" }, answer],
  ]) {
    const bad = record(edit);
    await checkCitations(bad, text);
    assert.equal(bad.textbook298.citations.length, 0);
  }
});
import { localBookKey, overlay, findStudy, readProgress } from "../src/context/study.ts";
test("reader restricts bounds, avoids crossing sessions and searches accents", () => {
  assert.notEqual(localBookKey("A", "2023"), localBookKey("B", "2023"));
  assert.equal(readProgress("bad").pdf, 1);
  assert.equal(readProgress('{"pdf":999,"marks":"oops"}').pdf, 1);
  assert.equal(readProgress('{"pdf":77}').pdf, 77);
  assert.equal(findStudy("Hành vi trái pháp luật", "HANH vi"), true);
  assert.equal(findStudy("Quy định chung", "Dinh"), true);
  const span = { pdf: 4, printed: 3, x0: 10, y0: 40, x1: 80, y1: 60 };
  assert.deepEqual(overlay(span, [100, 200]), [10, 20, 70, 10]);
  assert.equal(overlay({ ...span, x0: -2 }, [100, 200]), undefined);
  assert.equal(overlay(span, undefined), undefined);
  assert.equal(overlay({ ...span, x1: 102 }, [100, 200]), undefined);
});
const hit = {
  doc_id: "GT298_CH02_P074_L036",
  chapter_number: 2,
  chapter_title: "Chương thử",
  section_title: "Chủ đề 2",
  source_id: "textbook_2023",
  sha256: "1".repeat(64),
  source_sha256: pdfDigest,
  corpus_sha256: "3".repeat(64),
  prompt_sha256: digest("fixture"),
  spans: [
    { pdf: 74, printed: 73 },
    { pdf: 75, printed: 74 },
  ],
  review: "pending",
  page_verified: false,
  is_current_law: false,
};
const answer = "📝 Nhóm thử nghiệm. Nhận định đã khớp với đoạn mẫu.";
const citation = {
  ...hit,
  spans: [hit.spans[1]],
  answer_start: answer.indexOf("Nhận"),
  answer_end: answer.length,
  match_sha256: digest(answer.slice(answer.indexOf("Nhận"))),
  match_type: "literal",
};
const trace = { ...hit, mode: "private_modal", prompted: true, hits: [hit], citations: [citation] };
const fromWire = (final_provenance, text) =>
  publicTurn({
    id: "turn1",
    state: "done",
    action: "auto",
    mode: "AUTO",
    answer: text,
    query: "Test",
    telemetry: { outcome: "answer", answer_source: "llm", final_provenance },
  });
const turn = async (book = trace, text = answer) => {
  const provenance = { textbook298: book };
  await checkCitations(provenance, text);
  return fromWire(provenance, text);
};
test("Qwen private run anchors the verified UTF-16 match to its cited page", async () => {
  const t = await turn(),
    ev = annotate(t);
  assert.equal(ev.sources.length, 1);
  assert.equal(ev.links.length, 1);
  assert.equal(ev.links[0].text, "Nhận định đã khớp với đoạn mẫu.");
  assert.deepEqual(ev.sources[0].book.spans, [{ pdf: 75, printed: 74 }]);
  assert.equal(assess(t, ev).law, false);
  assert.equal(annotate(publicTurn(t)).markdown, ev.markdown);
  assert.match(ev.markdown, /#cite-turn1-1/);
});
test("no source from retrieval alone, invalid hashes, invented pages or invalid intervals", async () => {
  for (const edit of [
    { prompted: false },
    { mode: "catalog" },
    { citations: [] },
    { hits: [] },
    { source_sha256: "f".repeat(64) },
    { hits: [hit, hit] },
  ])
    assert.equal(annotate(await turn({ ...trace, ...edit })).sources.length, 0);
  for (const change of [
    { answer_start: 1 },
    { answer_end: 1000 },
    { answer_end: -1 },
    { answer_start: answer.length },
    { sha256: "0".repeat(64) },
    { prompt_sha256: undefined },
    { chapter_title: "Chương khác" },
    { section: "2.1.2" },
    { doc_id: "wrong" },
    { spans: [] },
    { spans: [{ pdf: 75, printed: 75 }] },
    { spans: [{ pdf: 0, printed: null }] },
    { is_current_law: true },
    { page_verified: true },
  ])
    assert.equal(
      annotate(await turn({ ...trace, citations: [{ ...citation, ...change }] })).sources.length,
      0,
    );
});
test("discard OCR and storage locations, no source links inside code or math", async () => {
  const secret = {
    content: "DO NOT STORE",
    image_path: "DO NOT STORE",
    source_url: "DO NOT STORE",
  };
  const book = {
    ...trace,
    hits: [{ ...hit, ...secret }],
    citations: [{ ...citation, ...secret }],
    ...secret,
  };
  const saved = await turn(book);
  assert.equal(annotate(saved).links.length, 1);
  assert.ok(!JSON.stringify(saved).includes("DO NOT STORE"));
  for (const delimiter of ["\u0060", "$", "$$"]) {
    const text = delimiter + answer + delimiter;
    assert.equal(
      annotate(
        await turn(
          {
            ...trace,
            citations: [
              {
                ...citation,
                answer_start: citation.answer_start + delimiter.length,
                answer_end: answer.length + delimiter.length,
              },
            ],
          },
          text,
        ),
      ).sources.length,
      0,
    );
  }
});

test("cited line bounds must fit the retrieved region on the same page", async () => {
  const page = { pdf: 75, printed: 74, x0: 20, y0: 100, x1: 180, y1: 200 };
  const inner = { ...page, x0: 30, y0: 130, y1: 150 };
  const hits = [{ ...hit, spans: [page] }];
  const source = async (span) =>
    annotate(await turn({ ...trace, hits, citations: [{ ...citation, spans: [span] }] }));
  assert.deepEqual((await source(inner)).sources[0].book.spans, [inner]);
  assert.equal((await source({ ...inner, y0: 90 })).links.length, 0);
  assert.equal((await source({ ...inner, x1: 181 })).links.length, 0);
});

test("links are checked again after JSON transport and apply only to the exact answer", async () => {
  const saved = JSON.parse(JSON.stringify({ textbook298: trace }));
  assert.equal(annotate(fromWire(saved, answer)).links.length, 0);
  await checkCitations(saved, answer);
  const recovered = fromWire(saved, answer);
  assert.equal(annotate(recovered).links.length, 1);
  assert.equal(annotate({ ...recovered, answer: answer + " Nội dung khác." }).links.length, 0);
  assert.equal(annotate({ ...recovered, state: "failed" }).links.length, 0);
});

test("admin can distinguish the published study guide from OCR retrieval", () => {
  const file = readFileSync(new URL("../src/views/learning.json", import.meta.url));
  const { chapters } = JSON.parse(file);
  const guide = {
    source_id: "textbook_2023", source_sha256: pdfDigest, corpus_sha256: digest(file),
    mode: "catalog", chapters: chapters.length, pages: 298, chunks: 0, pending: 0,
    study_sections: chapters.flatMap(c => c.sections).length, rag_enabled: false,
  };
  assert.equal(catalogKind(guide), "guide");
  for (const patch of [
    { source_id: "unrelated" }, { source_sha256: "0".repeat(64) },
    { corpus_sha256: "0".repeat(64) }, { mode: "offline" }, { mode: "private_modal" },
    { study_sections: undefined }, { study_sections: 184 }, { study_sections: "185" },
    { rag_enabled: true }, { rag_enabled: undefined }, { pending: 1 },
    { chunks: 1 }, { pending: -1 }, { chapters: 6 }, { pages: 297 },
  ]) assert.equal(catalogKind({ ...guide, ...patch }), undefined);
  const corpus = { ...guide, corpus_sha256: "3".repeat(64), chunks: 1348, pending: 1323 };
  delete corpus.study_sections;
  delete corpus.rag_enabled;
  assert.equal(catalogKind(corpus), "corpus");
  assert.equal(catalogKind({ ...corpus, pending: 1349 }), undefined);
  assert.equal(catalogKind({ ...corpus, chunks: 0, pending: 0 }), undefined);
});
