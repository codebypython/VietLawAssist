import test from "node:test";
import assert from "node:assert/strict";
import { classifyCorpusLaw } from "../src/lib/displayLabels.ts";

test("classifyCorpusLaw classifies core, historical, and supplement laws accurately", () => {
  const core = classifyCorpusLaw("BLDS2015", "Bộ luật Dân sự 2015", 268);
  assert.equal(core.tier, "core");
  assert.equal(core.tierLabel, "Văn bản trọng tâm môn PLĐC");
  assert.equal(core.countLabel, "268 điều");
  assert.equal(core.isExpired, false);

  const hist = classifyCorpusLaw("BLDS2005", "Bộ luật Dân sự 2005 (hết hiệu lực)", 12);
  assert.equal(hist.tier, "historical");
  assert.equal(hist.tierLabel, "Văn bản hết hiệu lực (đối chiếu đề cũ)");
  assert.equal(hist.countLabel, "12 điều · Hết hiệu lực");
  assert.equal(hist.isExpired, true);

  const supp = classifyCorpusLaw("LDN2020", "Luật Doanh nghiệp 2020", 8);
  assert.equal(supp.tier, "supplement");
  assert.equal(supp.tierLabel, "Điều luật trích dẫn bổ trợ đề thi");
  assert.equal(supp.countLabel, "8 điều trọng tâm");
  assert.equal(supp.isExpired, false);
});
