import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const code = readFileSync(new URL("../public/account-entry.js", import.meta.url), "utf8");
const { issue, advice } = runInNewContext(code + "\n;({issue, advice})");

test("registration uses the server's normalized name alphabet and length", () => {
  for (const name of ["Sinh_viên-02", "  SV1  ", "Kiên.DUT", "A".repeat(32), "Tư.3"]) {
    assert.equal(issue("username", name), "");
  }
  for (const name of ["", "   ", "an", "_SV1", "A".repeat(33), "sv 23", "SV@1", "a💚c"]) {
    assert.match(issue("username", name), /tên đăng nhập/i);
  }
});

test("only new credentials get new password policy and matching checks", () => {
  assert.equal(issue("current", "legacy"), "");
  assert.match(issue("current", ""), /mật khẩu/);
  for (const invalid of ["1234567", "a".repeat(129), "thử\nmật khẩu", "ab\u200bcd1234"]) {
    assert.match(issue("new", invalid), /mật khẩu/i);
  }
  for (const valid of ["A2345678", "a".repeat(128), "Mật khẩu mới", "😀".repeat(8)]) {
    assert.equal(issue("new", valid), "");
    assert.equal(issue("confirm", valid, valid), "");
    assert.match(issue("confirm", valid, valid + " "), /khớp/);
  }
  assert.match(issue("confirm", "", "12345678"), /nhập lại/);
  assert.match(issue("recovery", "   "), /khôi phục/);
});

test("warnings never echo new passwords, claim a security score, or block valid legacy choices", () => {
  assert.equal(advice(""), "");
  for (const easy of ["12345678", "password", "a".repeat(15), "        "]) {
    assert.match(advice(easy), /dễ đoán/);
    assert.equal(issue("new", easy), "");
  }
  const example = "Một dòng mẫu đủ dài 2027";
  assert.doesNotMatch(advice(example), /Một dòng|%|đảm bảo|an toàn tuyệt đối/);
  assert.doesNotMatch(code, /localStorage|sessionStorage|fetch\(|sendBeacon|XMLHttpRequest|console\.|innerHTML/);
});
