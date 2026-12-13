import { test } from "node:test";
import assert from "node:assert/strict";
import { idleExpiryDays } from "../src/context/retention.ts";

test("old and incomplete profiles keep the early expiration warning", () => {
  for (const idle_expiry_days of [undefined, null, "", "30", NaN, -1, 0, false, 1.5, Infinity])
    assert.equal(idleExpiryDays({ idle_expiry_days }), 7);
  assert.equal(idleExpiryDays({ storage_backend: "other" }), 7);
  assert.equal(idleExpiryDays(), 7);
});

test("only a confirmed volume with no inactivity limit suppresses the warning", () => {
  const storage_backend = "volume";
  assert.equal(idleExpiryDays({ storage_backend }), null);
  assert.equal(idleExpiryDays({ storage_backend, idle_expiry_days: null }), null);
  assert.equal(idleExpiryDays({ storage_backend, idle_expiry_days: -3 }), 7);
  assert.equal(idleExpiryDays({ storage_backend, idle_expiry_days: 4 }), 4);
  assert.equal(idleExpiryDays({ idle_expiry_days: 5 }), 5);
});
