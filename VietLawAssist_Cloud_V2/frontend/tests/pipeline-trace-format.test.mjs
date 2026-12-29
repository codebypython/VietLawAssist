import test from "node:test";
import assert from "node:assert/strict";
import {
  issueCategoryLabel,
  issueSeverityMeta,
  repairStageMeta,
  repairStatusMeta,
} from "../src/lib/pipelineTraceFormat.ts";

test("pipelineTraceFormat maps issue severities, categories, repair stages, and statuses with editorial tone classes", () => {
  const err = issueSeverityMeta("error");
  assert.equal(err.label, "Lỗi nghiêm trọng");
  assert.ok(err.badgeClass.includes("tone-burgundy"));
  assert.ok(err.badgeClass.includes("border-0"));
  assert.ok(!/bg-\[#/.test(err.badgeClass));

  const warn = issueSeverityMeta("warning");
  assert.equal(warn.label, "Cảnh báo");
  assert.ok(warn.badgeClass.includes("tone-bronze"));
  assert.ok(warn.badgeClass.includes("border-0"));
  assert.ok(!/bg-\[#/.test(warn.badgeClass));

  assert.equal(issueCategoryLabel("cjk_leak"), "Lẫn ký tự CJK");
  assert.equal(issueCategoryLabel("unverified_citation"), "Trích dẫn chưa xác minh");
  assert.equal(issueCategoryLabel("missing_barem"), "Thiếu mục barem");

  const llmStage = repairStageMeta("llm_self_repair");
  assert.equal(llmStage.label, "LLM tự sửa");
  assert.ok(llmStage.badgeClass.includes("tone-plum"));
  assert.ok(llmStage.badgeClass.includes("border-0"));

  const sanStage = repairStageMeta("deterministic_sanitize");
  assert.equal(sanStage.label, "Bộ lọc tất định");
  assert.ok(sanStage.badgeClass.includes("tone-navy"));
  assert.ok(sanStage.badgeClass.includes("border-0"));

  assert.equal(repairStatusMeta("applied").label, "Đã áp dụng");
  assert.ok(repairStatusMeta("applied").badgeClass.includes("tone-emerald"));
  assert.equal(repairStatusMeta("rejected").label, "Bị từ chối");
  assert.ok(repairStatusMeta("rejected").badgeClass.includes("tone-bronze"));
  assert.equal(repairStatusMeta("error").label, "Lỗi");
  assert.ok(repairStatusMeta("error").badgeClass.includes("tone-burgundy"));
  assert.equal(repairStatusMeta("noop").label, "Không đổi");
  assert.ok(repairStatusMeta("noop").badgeClass.includes("tone-charcoal"));
  for (const cls of [
    llmStage.badgeClass,
    sanStage.badgeClass,
    repairStatusMeta("applied").badgeClass,
    repairStatusMeta("rejected").badgeClass,
    repairStatusMeta("error").badgeClass,
    repairStatusMeta("noop").badgeClass,
  ]) {
    assert.ok(!/bg-\[#/.test(cls));
    assert.ok(!/border-(rose|amber|emerald|red)-/.test(cls));
  }
});
