import { test } from "node:test";
import assert from "node:assert/strict";
import { apiClient } from "../src/api/client.ts";
import { publicTurn } from "../src/context/history.ts";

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
test("later provisional information cannot replace the final source or hide an invalid session", async () => {
  const last = { ...p, data: { ...p.data, answer_source: "llm" } };
  const final = {
    ...metrics,
    data: {
      ...metrics.data,
      final_provenance: {
        ...metrics.data.final_provenance,
        answer_source: "symbolic",
        model_fallback: true,
      },
    },
  };
  const r = await send([p, answer, final, last, done]);
  assert.equal(r.provenance.answer_source, "symbolic");
  assert.equal(r.provenance.model_fallback, true);
  await assert.rejects(send([p, answer, final, { ...last, data: { session_id: "sess_b" } }, done]));
});

function pendingBody(frames) {
  let controller;
  let cancellations = 0;
  const body = new ReadableStream({
    start(c) {
      controller = c;
      const data = frames
        .map((item) => "data: " + (typeof item === "string" ? item : JSON.stringify(item)) + "\n\n")
        .join("");
      c.enqueue(new TextEncoder().encode(data));
    },
    cancel() {
      cancellations++;
    },
  });
  globalThis.fetch = async () =>
    new Response(body, { headers: { "Content-Type": "text/event-stream" } });
  return {
    body,
    controller,
    cancelled: () => cancellations,
    result: apiClient.streamChat({ query: "Đề", messages: [], sessionId: null }),
  };
}

test(
  "DONE publishes immediately without aborting an HTTP response still closing",
  { timeout: 2000 },
  async () => {
    const pending = pendingBody([p, answer, metrics, done]);
    const result = await pending.result;
    assert.equal(result.answer, answer.content);
    assert.equal(pending.cancelled(), 0);
    pending.controller.enqueue(new TextEncoder().encode("data: private tail\n\n"));
    pending.controller.close();
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(pending.cancelled(), 0);
    assert.equal(pending.body.locked, false);
    assert.ok(!JSON.stringify(result).includes("private tail"));
  },
);

test(
  "a broken event cancels promptly while a stalled tail is bounded",
  { timeout: 3000 },
  async () => {
    const invalid = pendingBody([p, "{"]);
    await assert.rejects(invalid.result);
    assert.equal(invalid.cancelled(), 1);
    const stall = pendingBody([p, answer, metrics, done]);
    assert.equal((await stall.result).answer, answer.content);
    assert.equal(stall.cancelled(), 0);
    await new Promise((resolve) => setTimeout(resolve, 1250));
    assert.equal(stall.cancelled(), 1);
    assert.equal(stall.body.locked, false);
  },
);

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
test("progress is reported before commit, matches the request and cannot move backwards", async () => {
  const requestId = "f607a31a-8004-4f30-aa4e-384b2cf92c66";
  const stages = [];
  const progress = (elapsed_ms, message) => ({
    type: "progress", data: { stage: "retrieval", elapsed_ms, message, request_id: requestId },
  });
  const result = await send([
    progress(17, "Đang tìm căn cứ"), p,
    progress(1, "Đến muộn"), answer, progress(50, "Sau câu trả lời"),
    { ...metrics, data: { ...metrics.data, request_id: requestId } }, done,
  ], {
    requestId, onProgress: (value) => stages.push(value),
    onStage: (message) => stages.push(message),
  });
  assert.equal(send.body.request_id, requestId);
  assert.equal(result.telemetry.request_id, requestId);
  assert.deepEqual(stages, [
    {stage: "retrieval", elapsed_ms: 17, message: "Đang tìm căn cứ", request_id: requestId},
    "Đang nhận kết quả cuối",
  ]);
  const wrong = { ...p, data: { ...p.data, request_id: requestId.replace("f607", "e607") } };
  await assert.rejects(send([wrong, answer, metrics, done], { requestId }));
});

test("named progress frame with direct data is accepted", async () => {
  let reported;
  const data = JSON.stringify({stage: "understand", message: "Đang phân tích đề"});
  const frames = [p, answer, metrics, done].map((item) =>
    "data: " + (typeof item === "string" ? item : JSON.stringify(item)) + "\n\n",
  ).join("");
  globalThis.fetch = async () => new Response(
    "id: ready\n\nevent: progress\ndata: " + data + "\n\n" + frames,
    {headers: {"Content-Type": "text/event-stream"}},
  );
  await apiClient.streamChat({
    query: "Đề", sessionId: null, messages: [], onProgress: (progress) => {reported = progress;},
  });
  assert.equal(reported.message, "Đang phân tích đề");
});

test("terminal replay failure is explicit and omits the worker error details", async () => {
  await assert.rejects(
    send([{type: "error", code: "request_id_expired", message: "PRIVATE"}, done]),
    {code: "request_id_expired", status: 410, message: "Lượt này đã hết hạn lưu. Hãy mở bài mới."},
  );
});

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

test("retains the official update date and requested date from final provenance", async () => {
  const update = {
    as_of: "2027-12-14",
    legal_checked_through: "2026-12-14",
    legal_update_notice: "Kho luật được cập nhật theo nguồn chính thức của Việt Nam đến ngày 14/12/2026.",
  };
  const final = {
    ...metrics,
    data: { ...metrics.data, final_provenance: { ...metrics.data.final_provenance, ...update } },
  };
  const stale = { ...p, data: { ...p.data, as_of: "2026-12-01", legal_checked_through: "2026-12-01" } };
  const result = await send([p, answer, final, stale, done]);
  const turn = publicTurn({ id: "A", query: "Đề", mode: "AUTO", action: "auto", state: "done", ...result });
  for (const [key, value] of Object.entries(update)) assert.equal(turn.provenance[key], value);
});
