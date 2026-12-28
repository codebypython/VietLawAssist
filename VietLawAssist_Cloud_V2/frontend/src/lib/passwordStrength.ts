export interface PasswordStrengthResult {
  level: "weak" | "medium" | "strong";
  score: 0 | 1 | 2 | 3 | 4;
  label: string;
  hints: string[];
}

/**
 * Advisory-only password strength estimator.
 * Never blocks valid >= 6 char passwords and never echoes the raw password.
 */
export function evaluatePasswordStrength(pw: string): PasswordStrengthResult {
  const s = typeof pw === "string" ? pw : "";
  if (!s) {
    return {
      level: "weak",
      score: 0,
      label: "Chưa nhập",
      hints: ["Tối thiểu 6 ký tự."],
    };
  }

  let points = 0;
  const hints: string[] = [];

  if (s.length >= 6) points += 1;
  else hints.push("Nên dùng ít nhất 6 ký tự.");

  if (s.length >= 10) points += 1;
  else hints.push("Dùng từ 10 ký tự trở lên để an toàn hơn.");

  const hasLower = /[a-z]/.test(s);
  const hasUpper = /[A-Z]/.test(s);
  const hasDigit = /[0-9]/.test(s);
  const hasSymbol = /[^A-Za-z0-9]/.test(s);

  if (hasLower && hasUpper) points += 1;
  else hints.push("Kết hợp chữ hoa và chữ thường.");

  if (hasDigit && hasSymbol) points += 1;
  else if (hasDigit || hasSymbol) {
    points += 0.5;
    hints.push(hasDigit ? "Thêm ký tự đặc biệt (vd: @, #, !)." : "Thêm chữ số.");
  } else {
    hints.push("Thêm chữ số và ký tự đặc biệt.");
  }

  const clamped = Math.max(0, Math.min(4, Math.floor(points))) as 0 | 1 | 2 | 3 | 4;
  if (clamped <= 1) {
    return { level: "weak", score: clamped, label: "Yếu", hints };
  }
  if (clamped <= 2) {
    return { level: "medium", score: clamped, label: "Trung bình", hints };
  }
  return { level: "strong", score: clamped, label: "Mạnh", hints };
}
