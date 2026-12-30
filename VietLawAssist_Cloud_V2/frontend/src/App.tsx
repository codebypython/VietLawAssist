import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { ArrowLeft, Coins, Crown, Download, LogIn, LogOut, Menu, Moon, PanelLeft, Search, ShieldCheck, Sun } from "lucide-react";
import { OpsAuthProvider, useOpsAuth } from "@/context/OpsAuthContext";
import AccountSecurityModal from "@/components/AccountSecurityModal";
import AuthWalletModal from "@/components/AuthWalletModal";
import PlanUpgradeModal from "@/components/PlanUpgradeModal";
import SubscriptionInfoPopover from "@/components/SubscriptionInfoPopover";
import { LocalBook } from "@/context/LocalBook";
import { WorkspaceSessionProvider, useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { apiClient, serviceState } from "@/api/client";
import { firstTurnHint, sessionHint } from "@/context/navigation";
import type { StatuteRequest } from "@/api/types";
import AppSidebar, { routes } from "@/components/AppSidebar";
import CommandPalette from "@/components/CommandPalette";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import ErrorBoundary from "@/components/ErrorBoundary";
import StatuteDrawer from "@/components/StatuteDrawer";
import ReasoningWorkspace from "@/views/ReasoningWorkspace";
import CurriculumHub from "@/views/CurriculumHub";
import CorpusExplorer from "@/views/CorpusExplorer";
import SystemTelemetryOps from "@/views/SystemTelemetryOps";
import { Overview, ReviewLoader } from "@/views/Overview";
import { useExampleSet } from "@/views/reasoning/ExamplePicker";
import { focusEditor } from "@/views/reasoning/constants";
const Admin = lazy(() => import("@/views/Admin"));
const OpsAdmin = lazy(() => import("@/views/OpsAdmin"));
function locationPath() {
  if (location.pathname === "/quan-tri-vl") return "/quan-tri-vl";
  if (location.pathname === "/verifiers") {
    try {
      history.replaceState(null, "", "/");
    } catch {
      /* ignore */
    }
    return "/";
  }
  if (location.pathname === "/solve" && document.getElementById("account-strip")) {
    const search = new URLSearchParams(location.search);
    if (search.has("overview") || search.has("admin")) return "/overview";
    const id = search.get("review");
    if (id && /^[1-9][0-9]{0,12}$/.test(id)) return "/review/" + id;
  }
  if (location.hash === "#system" || location.pathname === "/demo") return "/telemetry";
  return routes.find((r) => r.path === location.pathname)?.path ?? "/";
}
function Shell() {
  const {
    active,
    patch,
    create,
    download,
    warning,
    retrySave,
    profile,
    portal,
    connection,
    retryConnection,
  } = useWorkspaceSessions();
  const exampleSet = useExampleSet();
  const [resume] = useState(() =>
    portal && location.pathname === "/solve" && !location.search && !location.hash
      ? firstTurnHint(history.state)
      : undefined,
  );
  const [path, setPath] = useState(() => resume ? "/resume" : locationPath());
  const [visited, visit] = useState(new Set([path]));
  const [menu, showMenu] = useState(false);
  const [folded, fold] = useState(false);
  const [search, showSearch] = useState(false);
  const [lesson, setLesson] = useState<{ source: StatuteRequest; session: string }>();
  const [statute, open] = useState<StatuteRequest | null>(null);
  const [ready, setReady] = useState<boolean | "demand">();
  const {
    opsState,
    authModalOpen,
    authModalInitialError,
    toast,
    openAuthModal,
    closeAuthModal,
    openUpgradeModal,
    handleAuthenticated,
    refreshOps,
    logoutOps,
    dismissToast,
  } = useOpsAuth();
  const [securityOpen, setSecurityOpen] = useState(false);
  const [appearance, setAppearance] = useState<"dark" | "light" | "system">(() => {
    try {
      const saved = localStorage.getItem("vietlaw.appearance");
      if (saved === "light" || saved === "dark" || saved === "system") return saved;
    } catch {
      // Ignore storage errors
    }
    return "system";
  });
  const [night, setNight] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches);
  const dark = appearance === "system" ? night : appearance === "dark";
  useEffect(() => {
    try {
      localStorage.setItem("vietlaw.appearance", appearance);
    } catch {
      // Ignore storage errors
    }
  }, [appearance]);
  useEffect(() => {
    const query = matchMedia("(prefers-color-scheme: dark)");
    const sync = () => setNight(query.matches);
    query.addEventListener("change", sync);
    sync();
    return () => query.removeEventListener("change", sync);
  }, []);
  useEffect(() => {
    const value = dark ? "dark" : "light";
    const root = document.documentElement;
    root.classList.add("theme-switching");
    root.dataset.theme = value;
    const id = requestAnimationFrame(() =>
      requestAnimationFrame(() => root.classList.remove("theme-switching")),
    );
    return () => cancelAnimationFrame(id);
  }, [dark]);
  useEffect(() => {
    if (portal && (connection !== "online" || profile?.role === "admin")) return;
    let live = true;
    const refresh = () => {
      if (typeof document !== "undefined" && document.hidden) return;
      void apiClient
        .getHealthReady()
        .then((r) => {
          if (live) setReady(serviceState(r));
        })
        .catch(() => {
          if (live) setReady(false);
        });
    };
    void refresh();
    const timer = setInterval(refresh, 60000);
    const onVis = () => {
      if (!document.hidden) refresh();
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      live = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [connection, portal, profile]);
  const navigate = useCallback((target: string) => {
    showMenu(false);
    showSearch(false);
    open(null);
    if (target !== "/curriculum") setLesson(undefined);
    setPath(target);
    visit((prev) => new Set([...prev, target]));
    requestAnimationFrame(() => document.getElementById("content")?.focus({ preventScroll: true }));
  }, []);
  const go = useCallback(
    (target: string) => {
      if (target !== locationPath() && !(target === "/" && path === "/"))
        history.pushState(
          null,
          "",
          target === "/overview"
            ? "/solve?overview=1"
            : target.startsWith("/review/")
              ? "/solve?review=" + target.slice(8)
              : target === "/telemetry"
                ? document.getElementById("account-strip")
                  ? "/solve#system"
                  : "/#system"
                : target === "/" && document.getElementById("account-strip")
                  ? "/solve"
                  : target,
        );
      navigate(target);
    },
    [navigate, path],
  );
  useEffect(() => {
    if (profile?.role === "admin") return;
    const pop = () => navigate(locationPath());
    function key(e: KeyboardEvent) {
      if (document.querySelector('[role="dialog"]')) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        showSearch(true);
      }
      if (e.altKey && /^[1-4]$/.test(e.key)) {
        const target = routes[+e.key - 1];
        if (target) {
          e.preventDefault();
          go(target.path);
        }
      }
      if (
        e.key === "/" &&
        !(e.target as HTMLElement)?.matches("textarea, input, select, [contenteditable]")
      ) {
        const input = document.querySelector<HTMLElement>(
          ".page:not([hidden]) :is(textarea,input:not([type=checkbox]))",
        );
        if (input) {
          e.preventDefault();
          input.focus();
        }
      }
    }
    addEventListener("popstate", pop);
    addEventListener("keydown", key);
    return () => {
      removeEventListener("popstate", pop);
      removeEventListener("keydown", key);
    };
  }, [go, navigate, profile]);
  const firstTurn = !active.recordId && active.turns.length && active.turns[0].state !== "failed"
    ? sessionHint(active.serverId)
    : undefined;
  useEffect(() => {
    if (profile?.role !== "student" || path !== "/" || !portal) return;
    const desired = active.recordId ? "/solve?review=" + active.recordId : "/solve";
    if (location.pathname + location.search === desired && firstTurnHint(history.state) === firstTurn) return;
    try {
      history.replaceState(firstTurn ? { pendingVietLaw: firstTurn } : null, "", desired);
    } catch {
      // Browsers can limit history mutations. Leave the active stream alone.
    }
  }, [profile, path, portal, active.recordId, active.id, firstTurn]);
  if (portal && connection !== "online") {
    return (
      <main className="library" id="content">
        {connection === "loading" ? (
          <p role="status">Đang mở tài khoản…</p>
        ) : connection === "expired" ? (
          <p role="alert">
            Phiên đã hết hạn.{" "}
            <a className="inline-source" href="/login">
              Đăng nhập lại
            </a>
          </p>
        ) : (
          <p role="alert">
            Chưa kết nối được.{" "}
            <button className="soft" onClick={retryConnection}>
              Kết nối lại
            </button>
          </p>
        )}
      </main>
    );
  }
  if (path === "/quan-tri-vl") {
    return (
      <ErrorBoundary>
        <Suspense fallback={<p role="status">Đang mở trang quản trị…</p>}>
          <OpsAdmin
            onBack={() => go("/")}
            dark={dark}
            onToggleTheme={() => setAppearance(dark ? "light" : "dark")}
          />
        </Suspense>
      </ErrorBoundary>
    );
  }
  if (profile?.role === "admin")
    return (
      <ErrorBoundary>
        <Suspense fallback={<p role="status">Đang mở trang quản trị…</p>}>
          <Admin />
        </Suspense>
      </ErrorBoundary>
    );
  const overview = path === "/overview" && profile;
  const review = (path.startsWith("/review/") || path === "/resume") && profile;
  function ask(text: string) {
    if (active.draft.trim()) create(text);
    else patch({ draft: text, mode: "AUTO", action: "auto" });
    go("/");
    focusEditor();
  }
  const sidebar = <AppSidebar path={path} go={go} ready={ready} />;
  return (
    <LocalBook key={profile?.username}><div className="shell">
      <a
        className="skip"
        href="#content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("content")?.focus();
        }}
      >
        Đến nội dung
      </a>
      {!folded && <div className="desktop">{sidebar}</div>}
      <Dialog open={menu} onOpenChange={showMenu}>
        <DialogContent className="sheet">
          <DialogTitle className="sr-only">Điều hướng</DialogTitle>
          <DialogDescription className="sr-only">Học tập và lịch sử</DialogDescription>
          {sidebar}
        </DialogContent>
      </Dialog>
      <div className="stage">
        <header className="bar">
          <button className="icon mobile" aria-label="Mở menu" onClick={() => showMenu(true)}>
            <Menu />
          </button>
          <button
            className="icon desktop"
            aria-label="Ẩn hoặc hiện thanh bên"
            aria-expanded={!folded}
            onClick={() => fold((v) => !v)}
          >
            <PanelLeft />
          </button>
          {path !== "/" && !overview && (
            <button
              className="icon"
              aria-label="Về bài đang giải"
              title="Về bài đang giải"
              onClick={() => go("/")}
            >
              <ArrowLeft />
            </button>
          )}
          <strong className="bar-title">
            {path === "/" && active.turns.length
              ? active.title
              : overview
                ? "Tổng quan"
                : review
                  ? "Bài đã lưu"
                  : routes.find((r) => r.path === path)?.name}
          </strong>
          {__MOCK__ && <span className="mock">Mô phỏng</span>}
          {opsState?.ops_enabled && (
            opsState.authenticated && opsState.user ? (
              <div className="flex items-center gap-1.5 text-xs">
                <SubscriptionInfoPopover
                  user={opsState.user}
                  onOpenUpgrade={() => openUpgradeModal(opsState.user?.plan === "FREE" ? "PLUS" : "PRO")}
                />
                <button
                  type="button"
                  className="primary small inline-flex items-center gap-1"
                  onClick={() => openUpgradeModal(opsState.user?.plan === "FREE" ? "PLUS" : "PRO")}
                >
                  <Coins size={12} /> <span className="bar-upgrade-label">Gói &amp; Nâng cấp</span>
                </button>
                <button
                  type="button"
                  className="soft small inline-flex items-center gap-1"
                  title="Quản lý tài khoản & mật khẩu"
                  onClick={() => setSecurityOpen(true)}
                >
                  <ShieldCheck size={12} /> Tài khoản
                </button>
                <button
                  type="button"
                  className="icon"
                  title="Đăng xuất"
                  aria-label="Đăng xuất"
                  onClick={() => void logoutOps()}
                >
                  <LogOut size={15} />
                </button>
              </div>
            ) : (
              <div className="flex items-center gap-1.5 text-xs">
                <button
                  type="button"
                  className="soft inline-flex items-center gap-1 text-xs"
                  onClick={() => openUpgradeModal(null)}
                >
                  <Crown size={13} /> Bảng giá
                </button>
                <button
                  type="button"
                  className="soft inline-flex items-center gap-1 text-xs"
                  onClick={openAuthModal}
                >
                  <LogIn size={13} /> Đăng nhập / Đăng ký
                </button>
              </div>
            )
          )}
          <button
            className="quiet find"
            aria-keyshortcuts="Control+K Meta+K"
            onClick={() => showSearch(true)}
          >
            <Search />
            <span className="find-label">Tìm nhanh</span> <kbd>Ctrl K</kbd>
          </button>
          {path === "/" && (
            <button
              className="icon"
              title="Tải bản sao bài làm"
              aria-label="Tải bản sao bài làm"
              onClick={download}
            >
              <Download />
            </button>
          )}
          <button
            className="icon"
            aria-label={dark ? "Giao diện sáng" : "Giao diện tối"}
            title="Đổi giao diện · Nhấp đúp để theo hệ thống"
            onDoubleClick={() => setAppearance("system")}
            onClick={() => setAppearance(dark ? "light" : "dark")}
          >
            {dark ? <Sun /> : <Moon />}
          </button>
        </header>
        {toast && (
          <div className="callout flex items-center justify-between gap-2 text-sm" role="status">
            <span>{toast}</span>
            <button type="button" className="quiet small" onClick={dismissToast}>
              Đóng
            </button>
          </div>
        )}
        {warning && (
          <div className="callout" role="alert">
            {warning}{" "}
            {retrySave && (
              <button className="quiet" onClick={retrySave}>
                Lưu lại
              </button>
            )}
          </div>
        )}
        <main id="content" tabIndex={-1}>
          {overview && (
            <div className="page">
              <ErrorBoundary>
                <Overview go={go} exampleSet={exampleSet} />
              </ErrorBoundary>
            </div>
          )}
          {review && (
            <div className="page">
              <ErrorBoundary>
                <ReviewLoader
                  id={path === "/resume" && resume ? resume : Number(path.slice(8))}
                  back={() => go("/overview")}
                  done={() => navigate("/")}
                />
              </ErrorBoundary>
            </div>
          )}
          <div
            className="page"
            hidden={
              path !== "/" && !(!profile && (path === "/overview" || path.startsWith("/review/")))
            }
          >
            <ErrorBoundary>
              <ReasoningWorkspace open={open} exampleSet={exampleSet} />
            </ErrorBoundary>
          </div>
          {visited.has("/corpus") && (
            <div className="page" hidden={path !== "/corpus"}>
              <ErrorBoundary>
                <CorpusExplorer open={open} ask={ask} />
              </ErrorBoundary>
            </div>
          )}
          {visited.has("/curriculum") && (
            <div className="page" hidden={path !== "/curriculum"}>
              <ErrorBoundary>
                <CurriculumHub
                  ask={ask}
                  user={profile?.username}
                  active={path === "/curriculum"}
                  source={lesson?.session === active.id ? lesson.source.book : undefined}
                  returnToAnswer={() => {
                    const href = lesson?.source.returnHref;
                    go("/");
                    if (href) requestAnimationFrame(() => {
                      const target = document.querySelector<HTMLElement>('.answer-body a[href="' + href + '"]');
                      target?.focus({ preventScroll: true });
                      target?.scrollIntoView({ block: "center" });
                    });
                  }}
                />
              </ErrorBoundary>
            </div>
          )}
          {path === "/telemetry" && (
            <div className="page">
              <ErrorBoundary>
                <SystemTelemetryOps setReady={setReady} />
              </ErrorBoundary>
            </div>
          )}
        </main>
      </div>
      {search && <CommandPalette go={go} close={() => showSearch(false)} />}
      {statute && (
        <StatuteDrawer
          openLesson={() => {
            setLesson({ source: statute, session: active.id });
            go("/curriculum");
          }}
          request={statute}
          close={() => open(null)}
          ask={ask}
        />
      )}
      {opsState?.ops_enabled && (
        <>
          <AuthWalletModal
            open={authModalOpen}
            onOpenChange={(openState) => (openState ? openAuthModal() : closeAuthModal())}
            allowSelfRegister={opsState.allow_self_register}
            googleOAuthEnabled={Boolean(opsState.google_oauth_enabled)}
            initialError={authModalInitialError}
            signupBonusCredits={opsState.signup_bonus_credits}
            onAuthenticated={handleAuthenticated}
          />
          <AccountSecurityModal
            open={securityOpen}
            user={opsState.user ?? null}
            emailVerificationEnabled={Boolean(opsState.email_verification_enabled)}
            onClose={() => setSecurityOpen(false)}
            onPasswordChanged={(u) => handleAuthenticated(u, "refresh")}
            onUserUpdated={(u) => handleAuthenticated(u, "refresh")}
            onLoggedOutAll={() => refreshOps()}
            onOpenPortal={() => go("/quan-tri-vl")}
          />
          <PlanUpgradeModal />
        </>
      )}
    </div></LocalBook>
  );
}
export default function App() {
  return (
    <OpsAuthProvider>
      <WorkspaceSessionProvider>
        <Shell />
      </WorkspaceSessionProvider>
    </OpsAuthProvider>
  );
}
