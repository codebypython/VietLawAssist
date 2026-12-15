import { test } from "node:test";
import assert from "node:assert/strict";
import { apiClient } from "../src/api/client.ts";

function reply(t, data) {
  const urls = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    urls.push(String(url));
    return Response.json(data);
  });
  return urls;
}

test("detail keeps the issue date for historical, next-day and future editions", async (t) => {
  const item = { article_id: "BLDS2015_D644" };
  const urls = reply(t, item);
  for (const day of ["2025-03-01", "2026-12-15", "2027-01-13", "2027-12-14"]) {
    item.as_of = day;
    assert.deepEqual(await apiClient.getArticleById(item.article_id, day), item);
    assert.equal(urls.at(-1), "/api/v1/corpus/articles/BLDS2015_D644?as_of=" + day);
  }
});

test("a mismatched or missing date cannot confirm a historical citation", async (t) => {
  const item = { article_id: "BLDS2015_D644", as_of: "2026-12-15" };
  reply(t, item);
  await assert.rejects(apiClient.getArticleById(item.article_id, "2025-03-01"), /ngày áp dụng/);
  delete item.as_of;
  await assert.rejects(apiClient.getArticleById(item.article_id, "2025-03-01"), /ngày áp dụng/);
});

test("an undated lookup still works with the legacy service", async (t) => {
  const item = { article_id: "BLDS2015_D644" };
  const urls = reply(t, item);
  assert.deepEqual(await apiClient.getArticleById(item.article_id), item);
  assert.deepEqual(urls, ["/api/v1/corpus/articles/BLDS2015_D644"]);
});
