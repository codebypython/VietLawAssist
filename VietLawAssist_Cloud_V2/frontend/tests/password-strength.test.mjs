import test from "node:test";
import assert from "node:assert/strict";
import { evaluatePasswordStrength } from "../src/lib/passwordStrength.ts";

test("evaluatePasswordStrength classifies weak, medium, and strong passwords without echoing input", () => {
  const empty = evaluatePasswordStrength("");
  assert.equal(empty.level, "weak");
  assert.equal(empty.score, 0);

  const weakSecret = "123456";
  const weak = evaluatePasswordStrength(weakSecret);
  assert.equal(weak.level, "weak");
  assert.ok(weak.score <= 1);
  assert.ok(!JSON.stringify(weak).includes(weakSecret));

  const medSecret = "Abcdef12";
  const med = evaluatePasswordStrength(medSecret);
  assert.equal(med.level, "medium");
  assert.equal(med.score, 2);
  assert.ok(!JSON.stringify(med).includes(medSecret));

  const strongSecret = "VietLaw@2026!";
  const strong = evaluatePasswordStrength(strongSecret);
  assert.equal(strong.level, "strong");
  assert.ok(strong.score >= 3);
  assert.ok(!JSON.stringify(strong).includes(strongSecret));
});
