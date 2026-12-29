export type GoogleAuthCallbackState =
  | { kind: "success"; mode: "registered" | "signed_in"; message: string }
  | { kind: "error"; code: string; message: string }
  | null;

const ERROR_MESSAGES: Record<string, string> = {
  access_denied: "Bạn đã hủy đăng nhập bằng Google.",
  google_login_disabled: "Quản trị viên đã tạm tắt tính năng đăng nhập bằng Google.",
  google_not_configured: "Đăng nhập Google chưa được cấu hình trên máy chủ.",
  register_disabled: "Quản trị viên đã tạm tắt tính năng tự đăng ký tài khoản mới.",
  register_rate_limited: "IP của bạn đã tạo quá nhiều tài khoản mới trong 1 giờ qua. Vui lòng thử lại sau.",
  account_locked: "Tài khoản này đã bị khóa bởi quản trị viên.",
  oauth_state_invalid: "Phiên xác thực Google không hợp lệ. Vui lòng thử đăng nhập lại.",
  oauth_state_expired: "Phiên đăng nhập Google đã hết hạn. Vui lòng thử lại.",
  oauth_state_mismatch: "Mã bảo mật xác thực Google không khớp. Vui lòng thử lại.",
  invalid_id_token: "Không thể xác minh thông tin tài khoản từ Google. Vui lòng thử lại.",
  invalid_nonce: "Xác thực bảo mật Google (nonce) không khớp. Vui lòng thử lại.",
  email_not_verified: "Email Google của bạn chưa được Google xác minh.",
  invalid_email: "Địa chỉ email từ tài khoản Google không hợp lệ.",
  google_exchange_failed: "Không thể kết nối máy chủ Google OAuth lúc này. Vui lòng thử lại.",
  google_auth_failed: "Đăng nhập Google không thành công. Vui lòng thử lại.",
};

export function getGoogleAuthErrorMessage(code: string): string {
  const clean = (code || "").trim();
  return ERROR_MESSAGES[clean] ?? "Đăng nhập Google không thành công. Vui lòng thử lại.";
}

export function getGoogleAuthSuccessMessage(mode: string): string {
  if (mode === "registered") {
    return "Đăng ký bằng Google thành công! Đã tạo tài khoản mới và tặng lượt hỏi miễn phí.";
  }
  return "Đăng nhập bằng Google thành công!";
}

export function parseGoogleAuthQuery(search: string): GoogleAuthCallbackState {
  const params = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
  const err = params.get("auth_error");
  if (err) {
    return {
      kind: "error",
      code: err,
      message: getGoogleAuthErrorMessage(err),
    };
  }
  const ok = params.get("auth_google");
  if (ok) {
    const mode = ok === "registered" ? "registered" : "signed_in";
    return {
      kind: "success",
      mode,
      message: getGoogleAuthSuccessMessage(mode),
    };
  }
  return null;
}

export function stripGoogleAuthParamsFromUrl(): void {
  if (typeof window === "undefined" || !window.location.search) return;
  try {
    const url = new URL(window.location.href);
    const hadParams = url.searchParams.has("auth_error") || url.searchParams.has("auth_google");
    if (!hadParams) return;
    url.searchParams.delete("auth_error");
    url.searchParams.delete("auth_google");
    const next = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(window.history.state, "", next || "/");
  } catch {
    // Ignore history restrictions
  }
}
