import { test } from "node:test";
import assert from "node:assert/strict";
import { readWithReconnect, waitForStatus, gatewayError } from "../src/context/reconnect.ts";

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
