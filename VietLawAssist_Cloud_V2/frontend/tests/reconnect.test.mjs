import { test } from "node:test";
import assert from "node:assert/strict";
import { priorSnapshot, snapshotDelays, readWithReconnect, waitForStatus, gatewayError, withSavedReply, readHistoryWhileSaving } from "../src/context/reconnect.ts";

test("late history waits only for missing or exactly the previous completed ID", () => {
  const complete = { pending: false, state: "complete", last_turn_id: 11 };
  assert.equal(priorSnapshot(complete, 11), true);
  assert.equal(priorSnapshot({ pending: false, state: "missing", last_turn_id: null }), true);
  for (const id of [undefined, 0, 10, 12]) assert.equal(priorSnapshot(complete, id), false);
  for (const state of ["pending", "interrupted", "error", "missing"])
    assert.equal(priorSnapshot({ ...complete, state }, 11), false);
  assert.equal(priorSnapshot({ ...complete, pending: true }, 11), false);
  assert.equal(snapshotDelays.reduce((sum, n) => sum + n, 0), 7500);
});

test("only transient read failures receive another attempt", async () => {
  const signal = AbortSignal.timeout(2500);
  let count = 0;
  const read = async () => {
    if (++count === 1) throw new TypeError("fetch failed");
    return "original";
  };
  assert.equal(await readWithReconnect(read, signal, () => {}), "original");
  assert.equal(count, 2);
  for (const status of [400, 401, 403, 404, 409, 410, 413, 422, 429, 500]) {
    assert.equal(gatewayError({ status }), false);
    let attempts = 0;
    await assert.rejects(readWithReconnect(async () => {
      attempts++;
      throw Object.assign(Error("denied"), { status });
    }, signal, () => {}), /denied/);
    assert.equal(attempts, 1);
  }
  for (const status of [502, 503, 504]) assert.equal(gatewayError({ status }), true);
});

test("an offline wait is cancellable, removes listeners and issues no reads", async () => {
  const browser = new EventTarget();
  const original = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const previous = Object.getOwnPropertyDescriptor(globalThis, "window");
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { onLine: false } });
  Object.defineProperty(globalThis, "window", { configurable: true, value: browser });
  try {
    const { getEventListeners } = await import("node:events");
    const ctrl = new AbortController();
    let reads = 0;
    const pending = readWithReconnect(async () => ++reads, ctrl.signal, () => {});
    assert.equal(getEventListeners(browser, "online").length, 1);
    ctrl.abort();
    await assert.rejects(pending, { name: "AbortError" });
    assert.equal(getEventListeners(browser, "online").length, 0);
    assert.equal(getEventListeners(ctrl.signal, "abort").length, 0);
    browser.dispatchEvent(new Event("online"));
    assert.equal(reads, 0);
    await assert.rejects(waitForStatus(100,ctrl.signal), { name: "AbortError" });
  } finally {
    if (original) Object.defineProperty(globalThis, "navigator", original);
    else delete globalThis.navigator;
    if (previous) Object.defineProperty(globalThis, "window", previous);
    else delete globalThis.window;
  }
});

test("a saved, verified result releases a stuck stream and cancels only that reader", async () => {
  const ctrl = new AbortController();
  const probes = [];
  let stream;
  const result = await withSavedReply(
    ctrl.signal,
    signal => {
      stream = signal;
      return waitForStatus(1000, signal);
    },
    async (signal) => {
      probes.push(signal.aborted);
      return "confirmed";
    },
    5,
  );
  assert.deepEqual(result, { saved: "confirmed" });
  assert.equal(ctrl.signal.aborted, false);
  assert.equal(stream.aborted, true);
  assert.deepEqual(probes, [false]);
});

test("normal streams do not poll, delayed streams survive failed or unmatched history", async () => {
  const signal = new AbortController().signal;
  let checks = 0;
  const fast = await withSavedReply(signal, async () => "ok", async () => ++checks, 10);
  await waitForStatus(30, signal);
  assert.deepEqual(fast, { live: "ok" });
  assert.equal(checks, 0);
  for (const read of [async () => undefined, async () => {throw Error("unavailable");}]) {
    const settled = await withSavedReply(
      signal,
      async () => { await waitForStatus(40, signal); return "complete"; },
      async () => {checks++; return read();},
      5,
    );
    assert.deepEqual(settled, { live: "complete" });
  }
  assert.equal(checks, 2);
});

test("finishing, aborting or failing the stream cancels a concurrent history check", async () => {
  for (const mode of ["done", "abort", "fail"]) {
    const ctrl = new AbortController();
    let started;
    const ready = new Promise(resolve => (started = resolve));
    let pending;
    const result = withSavedReply(
      ctrl.signal,
      async signal => {
        await ready;
        if (mode === "abort") ctrl.abort();
        signal.throwIfAborted();
        if (mode === "fail") throw Error("lost");
        return "live";
      },
      async signal => {
        pending = signal;
        started();
        await waitForStatus(1000, signal);
        return "outdated";
      },
      1,
    );
    if (mode === "done") assert.deepEqual(await result, { live: "live" });
    else await assert.rejects(result, mode === "abort" ? { name: "AbortError" } : /lost/);
    assert.equal(pending.aborted, true);
  }
});

test("the main stream stays authoritative if a late read ignores cancellation", async () => {
  const ctrl = new AbortController();
  let finish, enter;
  const started = new Promise(resolve => (enter = resolve));
  const result = withSavedReply(ctrl.signal,
    async signal => { await started; await waitForStatus(1000, signal); },
    async () => { enter(); return new Promise(resolve => (finish = resolve)); }, 1);
  await started;
  ctrl.abort();
  finish("wrong");
  await assert.rejects(result, { name: "AbortError" });
});

test("the Portal history reader can wait for the writer without replaying other errors", async () => {
  const ctrl = new AbortController();
  const notices = [];
  let calls = 0;
  const data = await readHistoryWhileSaving(async () => {
    if (++calls < 3) throw {status:409};
    return 123;
  }, ctrl.signal, text => notices.push(text), 2);
  assert.equal(data, 123);
  assert.equal(calls, 3);
  assert.match(notices[0], /đang được lưu/);
  for (const status of [401, 403, 404, 410, 429, 500, 503]) {
    let attempts = 0;
    await assert.rejects(readHistoryWhileSaving(async () => {
      attempts++;
      throw {status};
    }, ctrl.signal, () => {}, 2), {status});
    assert.equal(attempts, 1);
  }
});

test("leaving a history view cancels its next read and a busy writer cannot loop forever", async () => {
  const ctrl = new AbortController();
  let calls = 0;
  async function busy() {calls++; throw {status:409};}
  await assert.rejects(readHistoryWhileSaving(busy, ctrl.signal, () => ctrl.abort()), {name:"AbortError"});
  assert.equal(calls, 1);
  await assert.rejects(readHistoryWhileSaving(busy, new AbortController().signal, () => {}, 126000), /Chưa mở được/);
  assert.equal(calls, 2);
});
