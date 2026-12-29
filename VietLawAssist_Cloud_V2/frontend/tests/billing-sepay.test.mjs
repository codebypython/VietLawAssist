import test from "node:test";
import assert from "node:assert/strict";

import { approvalSourceLabel, orderStatusLabel } from "../src/lib/displayLabels.ts";
import { buildCleanConfigPatch, validateOpsConfigDraft } from "../src/views/ops-admin/AdminConfigRules.ts";

test("orderStatusLabel and approvalSourceLabel format Phase 12 SePay billing labels", () => {
  assert.equal(orderStatusLabel("EXPIRED"), "Đã hết hạn");
  assert.equal(orderStatusLabel("PENDING"), "Đang chờ duyệt");
  assert.equal(orderStatusLabel("APPROVED"), "Đã duyệt");
  assert.equal(approvalSourceLabel("sepay_webhook"), "Tự động SePay");
  assert.equal(approvalSourceLabel("sepay_test_webhook"), "Test Webhook SePay");
  assert.equal(approvalSourceLabel("admin_manual"), "Admin duyệt tay");
  assert.equal(approvalSourceLabel(null), "—");
});

test("validateOpsConfigDraft enforces order_expiry_minutes bounds (5-60) and clean patch includes Phase 12 keys", () => {
  const ok = validateOpsConfigDraft({ order_expiry_minutes: 15 });
  assert.equal(ok.isValid, true);

  const tooLow = validateOpsConfigDraft({ order_expiry_minutes: 2 });
  assert.equal(tooLow.isValid, false);
  assert.ok(tooLow.fieldErrors.order_expiry_minutes);

  const tooHigh = validateOpsConfigDraft({ order_expiry_minutes: 120 });
  assert.equal(tooHigh.isValid, false);
  assert.ok(tooHigh.fieldErrors.order_expiry_minutes);

  const patch = buildCleanConfigPatch({
    order_expiry_minutes: 20,
    allow_sepay_test_webhook: true,
  });
  assert.equal(patch.order_expiry_minutes, 20);
  assert.equal(patch.allow_sepay_test_webhook, true);
});
