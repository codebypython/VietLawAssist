import test from "node:test";
import assert from "node:assert/strict";
import {
  roleLabel,
  orderStatusLabel,
  promptFormatLabel,
  visibilityLabel,
  symbolicStatusLabel,
  planLabel,
  planShortLabel,
  modeLabel,
  modelDisplayLabel,
  stripInlineMarkdown,
  formatChapterSelectLabel,
  formatLawOptionLabel,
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

test("modeLabel, planShortLabel, and formatting helpers hide technical identifiers", () => {
  assert.equal(modeLabel("FREE_CHAT"), "Hỏi đáp tự do");
  assert.equal(modeLabel("CIVIL_INHERIT"), "Chia thừa kế");
  assert.equal(modeLabel("UNKNOWN_MODE"), "Pháp luật đại cương");

  assert.equal(planShortLabel("FREE"), "Miễn phí");
  assert.equal(planShortLabel("PLUS"), "Nâng cao");
  assert.equal(planShortLabel("PRO"), "Chuyên sâu");

  assert.equal(stripInlineMarkdown("**Căn cứ pháp lý:** Theo `Điều 21`"), "Căn cứ pháp lý: Theo Điều 21");
  assert.equal(formatChapterSelectLabel(1, "Chương 1: Khái quát"), "Chương 1: Khái quát");
  assert.equal(formatChapterSelectLabel(2, "Quy phạm pháp luật"), "Chương 2 · Quy phạm pháp luật");
  assert.equal(
    formatLawOptionLabel("Bộ luật Dân sự 2015", 689),
    "Bộ luật Dân sự 2015 (689)",
  );
  assert.ok(
    formatLawOptionLabel("Luật sửa đổi bổ sung một số điều của rất nhiều bộ luật quan trọng năm 2025", 12, 30).includes("… (12)"),
  );
});

test("modelDisplayLabel standardizes the 4 VietLaw model names", () => {
  assert.equal(modelDisplayLabel("team-pbl6e-3b", "Nhóm 3B (pbl6e)"), "VietLaw 3B - beta");
  assert.equal(modelDisplayLabel("team-thanh-7b", "Nhóm 7B (Thanh)"), "VietLaw 7B - beta");
  assert.equal(modelDisplayLabel("vietlaw-7b", "VietLaw 7B Tiêu chuẩn (M4-v2)"), "VietLaw 7B - Tiêu chuẩn");
  assert.equal(modelDisplayLabel("vietlaw-14b", "VietLaw 14B Chuyên sâu (M5)"), "VietLaw 14B - Chuyên sâu");
  assert.equal(modelDisplayLabel("custom-x", "Nhóm 3B (pbl6e)"), "VietLaw 3B - beta");
  assert.equal(modelDisplayLabel("custom-y", "Mô hình riêng"), "Mô hình riêng");
});
