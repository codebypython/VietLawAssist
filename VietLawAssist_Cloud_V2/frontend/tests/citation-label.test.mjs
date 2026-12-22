import { test } from "node:test";
import assert from "node:assert/strict";
import { friendlySourceLabel, isTextbookSourceId, shortLawName } from "../src/views/reasoning/citation-label.ts";

test("shortLawName maps common Vietnamese law names and codes", () => {
  assert.equal(shortLawName("Bộ luật Hình sự năm 2015", "BLHS2015"), "BLHS 2015");
  assert.equal(shortLawName("Bộ luật Dân sự năm 2015", "BLDS2015"), "BLDS 2015");
  assert.equal(shortLawName("Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013", "HP2013"), "Hiến pháp 2013");
  assert.equal(shortLawName("Luật Hộ tịch năm 2014", "LHT2014"), "Luật Hộ tịch 2014");
});

test("friendlySourceLabel resolves hits and fallback internal IDs to readable Vietnamese", () => {
  const hits = [
    {
      article_id: "BLHS2015_D40",
      doc_type: "article",
      law_name: "Bộ luật Hình sự năm 2015",
      law_code: "BLHS2015",
      article_number: 40,
      title: "Tử hình",
    },
    {
      doc_id: "TB_CH07_7.2_7.3",
      doc_type: "textbook",
      title: "Độ tuổi chịu Trách nhiệm hình sự (Điều 12 BLHS 2015 sđ 2017)",
    },
    {
      doc_id: "F-LEARNING:section:2.1",
      doc_type: "textbook",
      title: "Nguồn gốc Nhà nước",
    },
  ];

  assert.equal(friendlySourceLabel("BLHS2015_D40", hits), "Điều 40 BLHS 2015");
  assert.equal(friendlySourceLabel("TB_CH07_7.2_7.3", hits), "Giáo trình: Độ tuổi chịu Trách nhiệm hình sự (Điều 12 BLHS 2015…");
  assert.equal(friendlySourceLabel("F-LEARNING:section:2.1", hits), "Mục 2.1 · Nguồn gốc Nhà nước");

  // Fallbacks when not present in hits
  assert.equal(friendlySourceLabel("LHT2014_D17"), "Điều 17 Luật Hộ tịch 2014");
  assert.equal(friendlySourceLabel("HP2013_D8"), "Điều 8 Hiến pháp 2013");
  assert.equal(friendlySourceLabel("PCTN2018_D3"), "Điều 3 Luật PCTN 2018");
  assert.equal(friendlySourceLabel("TH_CH04_SEC04_LEGAL_EVENTS"), "Giáo trình Chương 4 · Mục 4");
  assert.equal(friendlySourceLabel("PR_GT_PLDC_CRIMINAL_AGE_LIABILITY"), "Giáo trình Pháp luật đại cương");
});

test("isTextbookSourceId distinguishes textbook notes from statute articles", () => {
  const hits = [
    { doc_id: "custom_tb", doc_type: "textbook", title: "Bài học" },
    { article_id: "BLDS2015_D651", doc_type: "article", article_number: 651 },
  ];
  assert.equal(isTextbookSourceId("custom_tb", hits), true);
  assert.equal(isTextbookSourceId("BLDS2015_D651", hits), false);
  assert.equal(isTextbookSourceId("TB_CH01_1.1"), true);
  assert.equal(isTextbookSourceId("BLHS2015_D12"), false);
});
