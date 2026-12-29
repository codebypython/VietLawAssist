import test from "node:test";
import assert from "node:assert/strict";
import {
  errorStatusMeta,
  formatLogTimestamp,
  formatVietnameseErrorDetail,
} from "../src/views/ops-admin/admin-log-format.ts";

test("formatLogTimestamp converts ISO timestamps to DD/MM/YYYY HH:mm", () => {
  assert.equal(formatLogTimestamp("2026-12-28T09:42:15+07:00"), "28/12/2026 09:42");
  assert.equal(formatLogTimestamp("2026-01-05 14:03:00"), "05/01/2026 14:03");
  assert.equal(formatLogTimestamp(""), "—");
});

test("formatVietnameseErrorDetail translates legacy English errors concisely", () => {
  assert.equal(
    formatVietnameseErrorDetail(500, "unhandled errors in a TaskGroup (1 sub-exception)"),
    "Lỗi xử lý đồng thời trên máy chủ",
  );
  assert.equal(
    formatVietnameseErrorDetail(504, "httpx.ReadTimeout: timed out"),
    "Hết thời gian phản hồi từ máy chủ AI",
  );
  assert.equal(
    formatVietnameseErrorDetail(503, "Connection refused by upstream worker"),
    "Không kết nối được tới máy chủ mô hình",
  );
  assert.equal(
    formatVietnameseErrorDetail(429, "Vượt quá 30 lượt/phút."),
    "Vượt quá 30 lượt/phút.",
  );
});

test("errorStatusMeta returns Vietnamese labels and editorial tone classes", () => {
  const m500 = errorStatusMeta(500);
  const m429 = errorStatusMeta(429);
  const m403 = errorStatusMeta(403);
  assert.equal(m500.label, "500 · Lỗi hệ thống");
  assert.equal(m429.label, "429 · Giới hạn tốc độ");
  assert.equal(m403.label, "403 · Từ chối quyền");
  for (const [meta, expectedTone] of [
    [m500, "tone-burgundy"],
    [m429, "tone-bronze"],
    [m403, "tone-charcoal"],
  ]) {
    assert.ok(meta.toneClass.includes(expectedTone));
    assert.ok(meta.toneClass.includes("border-0"));
    assert.ok(!/bg-\[#/.test(meta.toneClass));
    assert.ok(!/border-(rose|amber|emerald|red)-/.test(meta.toneClass));
  }
});
