import test from "node:test";
import assert from "node:assert/strict";
import {
  issueCategoryLabel,
  issueSeverityMeta,
  repairStageMeta,
  repairStatusMeta,
} from "../src/lib/pipelineTraceFormat.ts";

test("pipelineTraceFormat maps issue severities, categories, repair stages, and statuses with Rich Royal solid badges", () => {
  const err = issueSeverityMeta("error");
  assert.equal(err.label, "Lỗi nghiêm trọng");
  assert.ok(err.badgeClass.includes("bg-[#7F1D1D]"));
  assert.ok(err.badgeClass.includes("text-white"));
  assert.ok(err.badgeClass.includes("border-0"));

  const warn = issueSeverityMeta("warning");
  assert.equal(warn.label, "Cảnh báo");
  assert.ok(warn.badgeClass.includes("bg-[#92400E]"));
  assert.ok(warn.badgeClass.includes("border-0"));

  assert.equal(issueCategoryLabel("cjk_leak"), "Lẫn ký tự CJK");
  assert.equal(issueCategoryLabel("unverified_citation"), "Trích dẫn chưa xác minh");
  assert.equal(issueCategoryLabel("missing_barem"), "Thiếu mục barem");

  const llmStage = repairStageMeta("llm_self_repair");
  assert.equal(llmStage.label, "LLM tự sửa");
  assert.ok(llmStage.badgeClass.includes("bg-[#3B0764]"));

  const sanStage = repairStageMeta("deterministic_sanitize");
  assert.equal(sanStage.label, "Bộ lọc tất định");
  assert.ok(sanStage.badgeClass.includes("bg-[#1B2A4A]"));

  assert.equal(repairStatusMeta("applied").label, "Đã áp dụng");
  assert.ok(repairStatusMeta("applied").badgeClass.includes("bg-[#14532D]"));
  assert.equal(repairStatusMeta("rejected").label, "Bị từ chối");
  assert.equal(repairStatusMeta("error").label, "Lỗi");
  assert.equal(repairStatusMeta("noop").label, "Không đổi");
});
