import { test } from "node:test";
import assert from "node:assert/strict";
import { parseLookup, readAhead, lookupRows } from "../src/context/article-lookup.ts";

const ref = { articleNumber: 466, lawCode: "BLDS2015", clause: 1, point: undefined };
test("understand the locations used in DUT questions without treating an article like a keyword", () => {
  for (const input of [
    "Khoản 1 Điều 466 BLDS 2015",
    "Khoản 1 Điều 466 của Bộ luật Dân sự năm 2015.",
    "ĐIỀU 466 KHOẢN 1 BLDS2015",
    "khoản 1  điều 466 Bộ luật dân sự".normalize("NFD"),
  ])
    assert.deepEqual(parseLookup(input), ref, input);
  assert.deepEqual(parseLookup("Điểm đ khoản 2 Điều 12 BLHS"), {
    articleNumber: 12,
    lawCode: "BLHS2015",
    clause: 2,
    point: "đ",
  });
  assert.equal(parseLookup("35 BLLĐ 2019").lawCode, "BLLD2019");
  assert.equal(
    parseLookup("Điều 53 Luật Ban hành văn bản quy phạm pháp luật 2025").lawCode,
    "VBQPPL2025",
  );
  assert.equal(parseLookup("Điều 9").lawCode, undefined);
  assert.equal(parseLookup("12").articleNumber, 12);
  for (const input of [
    "Hiệu lực giao dịch",
    "Điều 0",
    "2501",
    "Điều 12a BLHS",
    "Điều 466 BLDS 2005",
    "Điểm b Điều 12 BLHS",
    "Điều 9 và 12 BLHS",
    "Khoản 0 Điều 1",
    "Điều 12 Luật khác",
    "Điều 12?context=riêng",
    "Điều 12 khoản 1 và 2",
  ])
    assert.equal(parseLookup(input), undefined, input);
});
test("reading before the final answer uses only unambiguous locations and carries no question text", () => {
  const q =
    "Bí mật trong đề. Xét khoản 1 Điều 466 BLDS 2015 và Điều 12 BLHS. Khoản 1 Điều 466 Bộ luật dân sự.";
  const list = readAhead(q);
  assert.deepEqual(list, [
    ref,
    { articleNumber: 12, lawCode: "BLHS2015", clause: undefined, point: undefined },
  ]);
  for (const input of [
    "Điều 9",
    "Điều 9 Luật khác",
    "Điều 9 BLHS 1999",
    "Điều 12a BLHS",
    "Điều 12 BLHS20150",
    "Điều 12 BLHST",
    "Điều 12 BLHS 2015 sửa đổi năm 2027",
  ])
    assert.deepEqual(readAhead(input), [], input);
  assert.ok(
    readAhead(Array.from({ length: 120 }, (_, i) => "Điều " + (i + 1) + " BLDS").join(", "))
      .length <= 4,
  );
});
test("same article number in two laws never defaults to the first answer or changes the selected law", () => {
  const civil = { article_number: 9, article_id: "d9", law_code: "BLDS2015" };
  const crime = { article_number: 9, article_id: "h9", law_code: "BLHS2015" };
  const both = { article: null, alternatives: [civil, crime] };
  assert.deepEqual(lookupRows(both, parseLookup("9")), [civil, crime]);
  assert.deepEqual(lookupRows(both, parseLookup("9 BLHS")), [crime]);
  assert.deepEqual(lookupRows(crime, parseLookup("9 BLHS"), "BLDS2015"), []);
  for (const data of [
    civil,
    { ...crime, article_number: 12 },
    { ...crime, article_id: "" },
    null,
    { alternatives: [null] },
    {},
  ])
    assert.deepEqual(lookupRows(data, parseLookup("9 BLHS")), []);
});
