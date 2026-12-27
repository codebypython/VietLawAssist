import test from "node:test";
import assert from "node:assert/strict";
import { TtlCache } from "../src/api/cache.ts";

test("TtlCache caches values and deduplicates inflight requests", async () => {
  const cache = new TtlCache(5000, 3);
  let calls = 0;
  const loader = async () => {
    calls += 1;
    await new Promise((r) => setTimeout(r, 15));
    return { ok: true, calls };
  };

  const [a, b] = await Promise.all([
    cache.getOrLoad("k1", loader),
    cache.getOrLoad("k1", loader),
  ]);
  assert.equal(calls, 1);
  assert.deepEqual(a, { ok: true, calls: 1 });
  assert.deepEqual(b, { ok: true, calls: 1 });

  const c = await cache.getOrLoad("k1", loader);
  assert.equal(calls, 1);
  assert.deepEqual(c, { ok: true, calls: 1 });
});

test("TtlCache evicts oldest entry when maxEntries is exceeded and respects TTL", async () => {
  const cache = new TtlCache(40, 2);
  cache.set("a", 1);
  cache.set("b", 2);
  assert.equal(cache.get("a"), 1);
  cache.set("c", 3);
  // 'b' is now oldest because 'a' was refreshed
  assert.equal(cache.get("b"), undefined);
  assert.equal(cache.get("a"), 1);
  assert.equal(cache.get("c"), 3);

  await new Promise((r) => setTimeout(r, 60));
  assert.equal(cache.get("a"), undefined);
  assert.equal(cache.get("c"), undefined);
});
