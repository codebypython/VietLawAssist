import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { opsApi, type AuthMeResponse, type ModelMode, type OpsUser, type PlanId } from "@/api/ops";
import { parseGoogleAuthQuery, stripGoogleAuthParamsFromUrl } from "@/lib/googleAuthMessages";

const SYNC_KEY = "vietlaw_ops_sync";

interface OpsAuthContextValue {
  opsState: AuthMeResponse | null;
  authModalOpen: boolean;
  authModalInitialError: string;
  upgradeModalOpen: boolean;
  upgradeHighlightPlan: "PLUS" | "PRO" | null;
  modelMode: ModelMode;
  setModelMode: (mode: ModelMode) => void;
  compareModelKeys: string[];
  setCompareModelKeys: (keys: string[]) => void;
  toast: string;
  openAuthModal: () => void;
  closeAuthModal: () => void;
  openUpgradeModal: (highlight?: "PLUS" | "PRO" | null) => void;
  closeUpgradeModal: () => void;
  refreshOps: () => void;
  handleAuthenticated: (user: OpsUser, action: "login" | "register" | "refresh") => void;
  logoutOps: () => Promise<void>;
  dismissToast: () => void;
}

const OpsAuthContext = createContext<OpsAuthContextValue | null>(null);

export function OpsAuthProvider({ children }: { children: ReactNode }) {
  const [opsState, setOpsState] = useState<AuthMeResponse | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalInitialError, setAuthModalInitialError] = useState("");
  const [upgradeModalOpen, setUpgradeModalOpen] = useState(false);
  const [upgradeHighlightPlan, setUpgradeHighlightPlan] = useState<"PLUS" | "PRO" | null>(null);
  const [modelMode, setModelMode] = useState<ModelMode>("vietlaw-7b");
  const [compareModelKeys, setCompareModelKeys] = useState<string[]>(["vietlaw-7b", "vietlaw-14b"]);
  const [toast, setToast] = useState("");

  const syncDefaultModelFromUser = useCallback((user: OpsUser | null | undefined) => {
    const plan: PlanId = (user?.plan as PlanId) || "FREE";
    setModelMode((prev) => {
      if (plan === "FREE") return "vietlaw-7b";
      if (plan === "PLUS") return prev === "compare" ? "vietlaw-7b" : prev;
      return prev === "vietlaw-7b" && !user ? "vietlaw-14b" : prev;
    });
  }, []);

  const refreshOps = useCallback(() => {
    void opsApi.me().then((res) => {
      if (res) {
        setOpsState(res);
        syncDefaultModelFromUser(res.user);
      }
    });
  }, [syncDefaultModelFromUser]);

  useEffect(() => {
    let live = true;
    let lastFocusSyncAt = 0;
    const sync = () => {
      void opsApi.me().then((res) => {
        if (live && res) {
          setOpsState(res);
          syncDefaultModelFromUser(res.user);
        }
      });
    };
    const syncOnFocus = () => {
      const now = Date.now();
      if (now - lastFocusSyncAt < 15_000) return;
      lastFocusSyncAt = now;
      sync();
    };
    const openAuth = () => setAuthModalOpen(true);
    const openUpgrade = () => {
      setUpgradeHighlightPlan("PRO");
      setUpgradeModalOpen(true);
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === SYNC_KEY) sync();
    };
    const googleCb = parseGoogleAuthQuery(typeof window !== "undefined" ? window.location.search : "");
    if (googleCb) {
      stripGoogleAuthParamsFromUrl();
      if (googleCb.kind === "error") {
        setAuthModalInitialError(googleCb.message);
        setAuthModalOpen(true);
      } else {
        setToast(googleCb.message);
        try {
          localStorage.setItem(SYNC_KEY, String(Date.now()));
        } catch {
          // Ignore storage restrictions
        }
      }
    }
    sync();
    window.addEventListener("vietlaw:ops-refresh", sync);
    window.addEventListener("vietlaw:auth-required", openAuth);
    window.addEventListener("vietlaw:plan-upgrade", openUpgrade);
    window.addEventListener("focus", syncOnFocus);
    window.addEventListener("storage", onStorage);
    return () => {
      live = false;
      window.removeEventListener("vietlaw:ops-refresh", sync);
      window.removeEventListener("vietlaw:auth-required", openAuth);
      window.removeEventListener("vietlaw:plan-upgrade", openUpgrade);
      window.removeEventListener("focus", syncOnFocus);
      window.removeEventListener("storage", onStorage);
    };
  }, [syncDefaultModelFromUser]);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 4500);
    return () => clearTimeout(timer);
  }, [toast]);

  const handleAuthenticated = useCallback((user: OpsUser, action: "login" | "register" | "refresh") => {
    setOpsState((prev) => (prev ? { ...prev, authenticated: true, user } : prev));
    if (action !== "refresh") {
      const defaultM = (user.plan_capabilities?.default_model as ModelMode) || (user.plan === "PRO" ? "vietlaw-14b" : "vietlaw-7b");
      setModelMode(defaultM);
      setToast(
        action === "register"
          ? `Đăng ký thành công! Bạn được tặng ${user.credits} lượt hỏi (Gói ${user.plan ?? "FREE"}).`
          : `Đăng nhập thành công (${user.username} · Gói ${user.plan ?? "FREE"} · ${user.credits} lượt).`,
      );
    }
    try {
      localStorage.setItem(SYNC_KEY, String(Date.now()));
    } catch {
      // Ignore storage restrictions
    }
  }, []);

  const logoutOps = useCallback(async () => {
    await opsApi.logout().catch(() => {});
    setOpsState((prev) => (prev ? { ...prev, authenticated: false, user: null } : prev));
    setModelMode("vietlaw-7b");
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
        authModalInitialError,
        upgradeModalOpen,
        upgradeHighlightPlan,
        modelMode,
        setModelMode,
        compareModelKeys,
        setCompareModelKeys,
        toast,
        openAuthModal: () => setAuthModalOpen(true),
        closeAuthModal: () => {
          setAuthModalOpen(false);
          setAuthModalInitialError("");
        },
        openUpgradeModal: (highlight = null) => {
          setUpgradeHighlightPlan(highlight);
          setUpgradeModalOpen(true);
        },
        closeUpgradeModal: () => setUpgradeModalOpen(false),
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
      authModalInitialError: "",
      upgradeModalOpen: false,
      upgradeHighlightPlan: null,
      modelMode: "vietlaw-7b",
      setModelMode: () => {},
      compareModelKeys: ["vietlaw-7b", "vietlaw-14b"],
      setCompareModelKeys: () => {},
      toast: "",
      openAuthModal: () => {},
      closeAuthModal: () => {},
      openUpgradeModal: () => {},
      closeUpgradeModal: () => {},
      refreshOps: () => {},
      handleAuthenticated: () => {},
      logoutOps: async () => {},
      dismissToast: () => {},
    };
  }
  return ctx;
}
