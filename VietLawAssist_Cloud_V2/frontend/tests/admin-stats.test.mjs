import { test } from "node:test";
import assert from "node:assert/strict";
import { sourceOnlyCount } from "../src/views/admin-stats.ts";

test("the source-only count uses only the shared reporting window and preserves zero", () => {
  assert.equal(sourceOnlyCount({ requests: 3, evidence_only: 1 }), 1);
  assert.equal(sourceOnlyCount({ requests: 3, evidence_only: 3 }), 3);
  assert.equal(sourceOnlyCount({ requests: 0, evidence_only: 0 }), 0);
  assert.equal(sourceOnlyCount({ requests: 5, errors: 1, warnings: 3 }), undefined);
});

test("missing and malformed counts cannot become a misleading statistic", () => {
  for (const evidence_only of [undefined, null, -1, 1.5, 4, "2", true, {}, NaN, Infinity])
    assert.equal(sourceOnlyCount({ requests: 3, evidence_only }), undefined);
  for (const requests of [undefined, null, -1, 3.5, "3", Number.MAX_SAFE_INTEGER + 1])
    assert.equal(sourceOnlyCount({ requests, evidence_only: 0 }), undefined);
});
