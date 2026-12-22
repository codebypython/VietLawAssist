import { test } from "node:test";
import assert from "node:assert/strict";
import { legalUpdate, sharedLegalUpdate, dateClarification } from "../src/context/legal-update.ts";

const update = {
  legal_checked_through: "2025-08-20",
  legal_update_notice: "Kho luật được cập nhật theo nguồn chính thức của Việt Nam đến ngày 20/08/2025.",
};

test("keeps the API's current corpus notice only with a valid check date", () => {
  assert.deepEqual(legalUpdate(update), update);
  assert.deepEqual(legalUpdate({ legal_update_notice: update.legal_update_notice }), {});
  assert.deepEqual(legalUpdate({ ...update, legal_checked_through: "2025-02-29" }), {});
  assert.equal(legalUpdate({ ...update, legal_update_notice: "" }).legal_update_notice, undefined);
  assert.equal(legalUpdate({ ...update, legal_update_notice: "\n" }).legal_update_notice, undefined);
  assert.equal(legalUpdate({ ...update, legal_update_notice: { text: "Sai kiểu" } }).legal_update_notice, undefined);
});

test("shows one shared notice for exact lookups only when the displayed documents agree", () => {
  assert.deepEqual(sharedLegalUpdate([update]), update);
  assert.deepEqual(sharedLegalUpdate([update, { ...update }]), update);
  assert.deepEqual(sharedLegalUpdate([]), {});
  assert.deepEqual(sharedLegalUpdate([update, {}]), {});
  assert.deepEqual(sharedLegalUpdate([update, { ...update, legal_checked_through: "2025-08-21" }]), {});
  assert.deepEqual(sharedLegalUpdate([update, { ...update, legal_update_notice: "Nội dung khác." }]), {});
});

test("shows a date clarification only for an explicit request to clarify", () => {
  const message_vi = "Có hai mốc ngày. Vui lòng tách từng hành vi.";
  const decision = { reason: "ABSTAIN_EVENT_DATE", should_abstain: true, message_vi };
  assert.equal(dateClarification(decision), message_vi);
  assert.equal(dateClarification(undefined), undefined);
  assert.equal(dateClarification({ ...decision, should_abstain: false }), undefined);
  assert.equal(dateClarification({ ...decision, reason: "ABSTAIN_EMPTY_RESULTS" }), undefined);
  for (const value of [null, {}, "\n", "x".repeat(321), "Cần \u202Emốc ngày"]) {
    assert.equal(dateClarification({ ...decision, message_vi: value }), undefined);
  }
});
