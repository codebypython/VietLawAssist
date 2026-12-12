import { test } from "node:test";
import assert from "node:assert/strict";
import { apiClient } from "../src/api/client.ts";

const p = { type: "provenance", data: { session_id: "sess_a", mode: "AUTO" } };
const a = { type: "symbolic_anchor", status: "CONDITIONAL", verdict: "Có điều kiện" };
const answer = { type: "answer", content: "**Kết luận**\n1.500.000 ₫" };
const metrics = {
  type: "telemetry",
  data: {
    turn_id: 5,
    outcome: "answer",
    mode: "TRUE_FALSE",
    final_provenance: { session_id: "sess_a", verified_parts: { source_ids: ["test"] } },
  },
};
const done = "[DONE]";
function send(frames, opts = {}, type = "text/event-stream", status = 200) {
  const buf = new TextEncoder().encode(
    frames
      .map((f) => "data: " + (typeof f === "string" ? f : JSON.stringify(f)) + "\r\n\r\n")
      .join(""),
  );
  globalThis.fetch = async (_, init) => {
    send.body = JSON.parse(init.body);
    return new Response(
      new ReadableStream({
        start(c) {
          for (const byte of buf) c.enqueue(Uint8Array.of(byte));
          c.close();
        },
      }),
      { status, headers: { "Content-Type": type, "Retry-After": "4" } },
    );
  };
  return apiClient.streamChat({
    query: "Đề",
    messages: [],
    sessionId: null,
    inheritanceCaseAction: "continue",
    ...opts,
  });
}
test("UTF-8 across chunks, anchor first, final provenance wins, request preserved", async () => {
  const r = await send([a, p, { type: "think", content: "PRIVATE" }, answer, metrics, done]);
  assert.equal(send.body.inheritance_case_action, "continue");
  assert.equal(send.body.session_id, null);
  assert.equal(send.body.stream, true);
  assert.equal(r.answer, answer.content);
  assert.equal(r.anchor.status, "CONDITIONAL");
  assert.deepEqual(r.provenance.verified_parts.source_ids, ["test"]);
  assert.ok(!JSON.stringify(r).includes("PRIVATE"));
});
for (const [name, frames] of Object.entries({
  malformed: [p, "{", answer, metrics, done],
  missingDone: [p, answer, metrics],
  missingAnswer: [p, metrics, done],
  missingTelemetry: [p, answer, done],
  duplicate: [p, answer, answer, metrics, done],
  invalid: [p, { type: "answer", content: 42 }, metrics, done],
  wrongSession: [
    p,
    answer,
    { ...metrics, data: { ...metrics.data, final_provenance: { session_id: "other" } } },
    done,
  ],
})) {
  test(name, () => assert.rejects(send(frames)));
}
test("HTML is never a valid response", async () => {
  await assert.rejects(send([p, answer, metrics, done], {}, "text/html"));
  globalThis.fetch = async () =>
    new Response("<body/>", { headers: { "content-type": "text/html" } });
  await assert.rejects(apiClient.getHealth());
});
test("SSE error followed by fallback stays an error, no private error details", async () => {
  const r = await send([
    p,
    { type: "error", code: "LLM_FAILURE", message: "PRIVATE", retryable: true },
    answer,
    metrics,
    done,
  ]);
  assert.equal(r.error.retryable, true);
  assert.equal(r.answer, answer.content);
  assert.ok(!JSON.stringify(r).includes("PRIVATE"));
});
test("HTTP 429 status and retry delay preserved", () =>
  assert.rejects(send([], {}, "text/plain", 429), { status: 429, retryAfter: "4" }));
test("timeout interrupts fetch", async () => {
  globalThis.fetch = (_, init) =>
    new Promise((_, reject) =>
      init.signal.addEventListener("abort", () => reject(init.signal.reason)),
    );
  await assert.rejects(
    apiClient.streamChat({
      query: "q",
      messages: [],
      sessionId: null,
      timeoutMs: 10,
      signal: AbortSignal.timeout(1000),
    }),
    /thời gian/i,
  );
});
