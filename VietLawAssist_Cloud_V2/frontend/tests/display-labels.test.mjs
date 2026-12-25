import test from "node:test";
import assert from "node:assert/strict";
import {
  roleLabel,
  orderStatusLabel,
  promptFormatLabel,
  visibilityLabel,
  symbolicStatusLabel,
  planLabel,
  sanitizeDisplayText,
} from "../src/lib/displayLabels.ts";

test("roleLabel maps all RBAC roles and never leaks raw identifiers", () => {
  assert.equal(roleLabel("student"), "Học viên");
  assert.equal(roleLabel("reviewer"), "Giảng viên đánh giá");
  assert.equal(roleLabel("team_member"), "Thành viên nhóm");
  assert.equal(roleLabel("super_admin"), "Quản trị viên");
  assert.equal(roleLabel("unknown_role_x"), "Học viên");
  assert.equal(roleLabel(null), "Học viên");
  assert.equal(roleLabel(undefined), "Học viên");
});

test("orderStatusLabel maps order states cleanly", () => {
  assert.equal(orderStatusLabel("PENDING"), "Đang chờ duyệt");
  assert.equal(orderStatusLabel("APPROVED"), "Đã duyệt");
  assert.equal(orderStatusLabel("REJECTED"), "Đã từ chối");
  assert.equal(orderStatusLabel("UNKNOWN_STATE"), "Đang xử lý");
  assert.equal(orderStatusLabel(undefined), "Đang xử lý");
});

test("promptFormatLabel & visibilityLabel hide internal enum keys", () => {
  assert.equal(promptFormatLabel("xml_context_4part"), "Chuẩn 4 mục (nhóm PBL6)");
  assert.equal(promptFormatLabel("vietlaw_barem"), "Chuẩn barem VietLaw");
  assert.equal(promptFormatLabel("custom_system"), "Hướng dẫn tùy chỉnh");
  assert.equal(promptFormatLabel("raw"), "Mặc định (không chỉnh sửa)");
  assert.equal(promptFormatLabel("some_future_format"), "Chuẩn barem VietLaw");

  assert.equal(visibilityLabel("pro_admin"), "Gói PRO & Quản trị");
  assert.equal(visibilityLabel("admin_only"), "Chỉ quản trị");
  assert.equal(visibilityLabel("all"), "Tất cả tài khoản");
  assert.equal(visibilityLabel("internal_only"), "Gói PRO & Quản trị");
});

test("symbolicStatusLabel & planLabel map cleanly", () => {
  assert.equal(symbolicStatusLabel("VERIFIED"), "Đã kiểm chứng số liệu");
  assert.equal(symbolicStatusLabel("CONDITIONAL"), "Kết quả có điều kiện");
  assert.equal(symbolicStatusLabel("PARTIAL_EXTRACTION"), "Xác định một phần");
  assert.equal(symbolicStatusLabel("OTHER_STATUS"), "Đã kiểm tra");

  assert.equal(planLabel("FREE"), "Miễn phí (FREE)");
  assert.equal(planLabel("PLUS"), "Nâng cao (PLUS)");
  assert.equal(planLabel("PRO"), "Chuyên sâu (PRO)");
  assert.equal(planLabel("CUSTOM_PLAN"), "Miễn phí (FREE)");
});

test("sanitizeDisplayText blocks raw snake_case/UPPER_CASE keys", () => {
  assert.equal(sanitizeDisplayText("allow_demo_seed", "Mặc định"), "Mặc định");
  assert.equal(sanitizeDisplayText("CIVIL_INHERIT", "Mặc định"), "Mặc định");
  assert.equal(sanitizeDisplayText("", "Mặc định"), "Mặc định");
  assert.equal(sanitizeDisplayText(null, "Mặc định"), "Mặc định");
  assert.equal(sanitizeDisplayText("Họ tên người hưởng", "Mặc định"), "Họ tên người hưởng");
});
