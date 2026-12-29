import test from "node:test";
import assert from "node:assert/strict";
import {
  getGoogleAuthErrorMessage,
  getGoogleAuthSuccessMessage,
  parseGoogleAuthQuery,
} from "../src/lib/googleAuthMessages.ts";

test("parseGoogleAuthQuery handles registered, signed_in, and error states cleanly", () => {
  assert.equal(parseGoogleAuthQuery(""), null);
  assert.equal(parseGoogleAuthQuery("?review=12"), null);

  const reg = parseGoogleAuthQuery("?auth_google=registered");
  assert.equal(reg?.kind, "success");
  assert.equal(reg?.mode, "registered");
  assert.ok(reg?.message.includes("Google"));

  const signedIn = parseGoogleAuthQuery("?auth_google=signed_in");
  assert.equal(signedIn?.kind, "success");
  assert.equal(signedIn?.mode, "signed_in");
  assert.equal(signedIn?.message, getGoogleAuthSuccessMessage("signed_in"));

  const denied = parseGoogleAuthQuery("?auth_error=access_denied");
  assert.equal(denied?.kind, "error");
  assert.equal(denied?.code, "access_denied");
  assert.equal(denied?.message, getGoogleAuthErrorMessage("access_denied"));

  const unknown = parseGoogleAuthQuery("?auth_error=unexpected_code_xyz");
  assert.equal(unknown?.kind, "error");
  assert.equal(unknown?.message, "Đăng nhập Google không thành công. Vui lòng thử lại.");
});
