import { test } from "node:test";
import assert from "node:assert/strict";
import { issueSession, checkSession } from "../src/api/session.ts";
test("status requires explicit opt-in and trusted transport", async () => {
  assert.equal(await issueSession(false, true), undefined);
  assert.equal(await issueSession(true, false), undefined);
  assert.equal(await checkSession("sess_legacy"), undefined);
});
test("session proof stays out of URLs and stored history", async () => {
  const s = await issueSession(true, true);
  assert.match(s.id, /^sess_[0-9a-f]{64}$/);
  let status = false;
  globalThis.fetch = async (url, init) => {
    const key = new Headers(init.headers).get("X-VietLaw-Session-Key");
    assert.match(key, /^[0-9a-f]{64}$/);
    assert.equal(url, "/api/v1/chat/session/" + s.id + "/status");
    assert.equal(init.redirect, "error");
    assert.ok(!JSON.stringify(s).includes(key));
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(key));
    assert.equal("sess_" + Buffer.from(bytes).toString("hex"), s.id);
    status = true;
    return Response.json({ exists: true, pending: false, last_turn_id: 2, state: "complete" });
  };
  assert.equal((await checkSession(s.id)).last_turn_id, 2);
  assert.ok(status);
});
