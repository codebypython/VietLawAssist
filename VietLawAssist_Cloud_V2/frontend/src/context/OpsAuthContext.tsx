import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { opsApi, type AuthMeResponse, type OpsUser } from "@/api/ops";

const SYNC_KEY = "vietlaw_ops_sync";

interface OpsAuthContextValue {
  opsState: AuthMeResponse | null;
  authModalOpen: boolean;
  toast: string;
  openAuthModal: () => void;
  closeAuthModal: () => void;
  refreshOps: () => void;
  handleAuthenticated: (user: OpsUser, action: "login" | "register") => void;
  logoutOps: () => Promise<void>;
  dismissToast: () => void;
}

const OpsAuthContext = createContext<OpsAuthContextValue | null>(null);

export function OpsAuthProvider({ children }: { children: ReactNode }) {
  const [opsState, setOpsState] = useState<AuthMeResponse | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [toast, setToast] = useState("");

  const refreshOps = useCallback(() => {
    void opsApi.me().then((res) => {
      if (res) setOpsState(res);
    });
  }, []);

  useEffect(() => {
    let live = true;
    const sync = () => {
      void opsApi.me().then((res) => {
        if (live && res) setOpsState(res);
      });
    };
    const openAuth = () => setAuthModalOpen(true);
    const onStorage = (e: StorageEvent) => {
      if (e.key === SYNC_KEY) sync();
    };
    sync();
    window.addEventListener("vietlaw:ops-refresh", sync);
    window.addEventListener("vietlaw:auth-required", openAuth);
    window.addEventListener("focus", sync);
    window.addEventListener("storage", onStorage);
    return () => {
      live = false;
      window.removeEventListener("vietlaw:ops-refresh", sync);
      window.removeEventListener("vietlaw:auth-required", openAuth);
      window.removeEventListener("focus", sync);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 4500);
    return () => clearTimeout(timer);
  }, [toast]);

  const handleAuthenticated = useCallback((user: OpsUser, action: "login" | "register") => {
    setOpsState((prev) => (prev ? { ...prev, authenticated: true, user } : prev));
    setToast(
      action === "register"
        ? `Đăng ký thành công! Bạn được tặng ${user.credits} lượt hỏi.`
        : `Đăng nhập thành công (${user.username} · ${user.credits} lượt).`,
    );
    try {
      localStorage.setItem(SYNC_KEY, String(Date.now()));
    } catch {
      // Ignore storage restrictions
    }
  }, []);

  const logoutOps = useCallback(async () => {
    await opsApi.logout().catch(() => {});
    setOpsState((prev) => (prev ? { ...prev, authenticated: false, user: null } : prev));
    setToast("Đã đăng xuất tài khoản.");
    try {
      localStorage.setItem(SYNC_KEY, String(Date.now()));
    } catch {
      // Ignore storage restrictions
    }
  }, []);

  return (
    <OpsAuthContext.Provider
      value={{
        opsState,
        authModalOpen,
        toast,
        openAuthModal: () => setAuthModalOpen(true),
        closeAuthModal: () => setAuthModalOpen(false),
        refreshOps,
        handleAuthenticated,
        logoutOps,
        dismissToast: () => setToast(""),
      }}
    >
      {children}
    </OpsAuthContext.Provider>
  );
}

export function useOpsAuth(): OpsAuthContextValue {
  const ctx = useContext(OpsAuthContext);
  if (!ctx) {
    return {
      opsState: null,
      authModalOpen: false,
      toast: "",
      openAuthModal: () => {},
      closeAuthModal: () => {},
      refreshOps: () => {},
      handleAuthenticated: () => {},
      logoutOps: async () => {},
      dismissToast: () => {},
    };
  }
  return ctx;
}
