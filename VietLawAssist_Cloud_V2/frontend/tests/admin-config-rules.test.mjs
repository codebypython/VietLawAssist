import { test } from "node:test";
import assert from "node:assert/strict";
import {
  buildCleanConfigPatch,
  validateOpsConfigDraft,
} from "../src/views/ops-admin/AdminConfigRules.ts";

test("validateOpsConfigDraft catches out-of-range and cross-field errors", () => {
  const valid = validateOpsConfigDraft({
    per_min_session: 6,
    per_hour_session: 30,
    per_hour_ip: 120,
    global_day_limit: 300,
    enable_7b_worker: true,
    enable_14b_worker: true,
  });
  assert.equal(valid.isValid, true);

  const badRange = validateOpsConfigDraft({ gpu_7b_scaledown_window: 30, signup_bonus_credits: 999 });
  assert.equal(badRange.isValid, false);
  assert.ok(badRange.fieldErrors.gpu_7b_scaledown_window);
  assert.ok(badRange.fieldErrors.signup_bonus_credits);

  const badCross = validateOpsConfigDraft({ free_min_limit: 40, free_hr_limit: 10 });
  assert.equal(badCross.isValid, false);
  assert.ok(badCross.crossErrors.some((e) => e.includes("FREE")));

  const noWorkers = validateOpsConfigDraft({ enable_7b_worker: false, enable_14b_worker: false });
  assert.equal(noWorkers.isValid, false);
  assert.ok(noWorkers.crossErrors.some((e) => e.includes("mô hình nền")));
});

test("buildCleanConfigPatch strips internal timestamp keys and NaN", () => {
  const patch = buildCleanConfigPatch({
    per_min_session: 8,
    maintenance_mode: true,
    demo_mode_until: 123456,
    gpu_7b_scaledown_window: Number.NaN,
  });
  assert.deepEqual(patch, { per_min_session: 8, maintenance_mode: true });
});
