import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  Info,
  Menu,
  Moon,
  PanelRight,
  Search,
  ShieldCheck,
  Sun,
  X,
} from "lucide-react";
import { apiClient, subscribeQuota } from "@/api/client";
import type { ModelStatusResponse, QuotaSnapshot, StatuteRequest, ThemeMode } from "@/api/types";
import AppSidebar from "@/components/AppSidebar";
import CommandPalette from "@/components/CommandPalette";
import CursorAura from "@/components/CursorAura";
import ErrorBoundary from "@/components/ErrorBoundary";
import StatuteDrawer from "@/components/StatuteDrawer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  useWorkspaceSessions,
  WorkspaceSessionProvider,
} from "@/context/WorkspaceSessionContext";
import CorpusExplorer from "@/views/CorpusExplorer";
import CurriculumHub from "@/views/CurriculumHub";
import ReasoningWorkspace from "@/views/ReasoningWorkspace";
import SymbolicVerifiersLab from "@/views/SymbolicVerifiersLab";
import SystemTelemetryOps from "@/views/SystemTelemetryOps";

const THEME_STORAGE_KEY = "vietlaw_ui_theme_v1";
const SIDEBAR_STORAGE_KEY = "vietlaw_sidebar_collapsed_v1";
const CURSOR_FX_STORAGE_KEY = "vietlaw_cursor_fx_v1";
const VALID_ROUTES = new Set(["/", "/corpus", "/curriculum", "/verifiers", "/telemetry", "/demo"]);

const ROUTE_TITLES: Record<string, string> = {
  "/": "Hỏi đáp & Giải đề Pháp luật",
  "/corpus": "Tra cứu Pháp điển & Hybrid RAG",
  "/curriculum": "Giáo trình & Barem 9 Chương",
  "/verifiers": "Phòng Kiểm chứng Tất định",
  "/telemetry": "Giám sát Hệ thống & Mô hình",
  "/demo": "Giám sát Hệ thống & Mô hình",
};

const ALT_SHORTCUT_ROUTES: Record<string, string> = {
  "1": "/",
  "2": "/corpus",
  "3": "/curriculum",
  "4": "/verifiers",
  "5": "/telemetry",
};

interface StatusBannerState {
  text: string;
  severity: "info" | "success" | "error";
}

function resolveRouteFromLocation(): string {
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  if (VALID_ROUTES.has(path)) return path;
  const hash = window.location.hash.replace(/^#/, "");
  if (VALID_ROUTES.has(hash)) return hash;
  return "/";
}

function getInitialTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch (_e) {
    // ignore storage fallback
  }
  return "light";
}

function getInitialSidebarCollapsed(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_STORAGE_KEY) === "1";
  } catch (_e) {
    return false;
  }
}

function getInitialCursorFx(): boolean {
  try {
    return localStorage.getItem(CURSOR_FX_STORAGE_KEY) !== "0";
  } catch (_e) {
    return true;
  }
}

function AppShell() {
  const [currentRoute, setCurrentRoute] = useState<string>(resolveRouteFromLocation);
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(getInitialSidebarCollapsed);
  const [cursorFxEnabled, setCursorFxEnabled] = useState<boolean>(getInitialCursorFx);
  const [mobileMenuOpen, setMobileMenuOpen] = useState<boolean>(false);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState<boolean>(false);
  const [activeModel, setActiveModel] = useState<string>("3b");
  const [modelStatus, setModelStatus] = useState<ModelStatusResponse | null>(null);
  const [isModelBusy, setIsModelBusy] = useState<boolean>(false);
  const [statusBanner, setStatusBanner] = useState<StatusBannerState | null>(null);
  const [quotaInfo, setQuotaInfo] = useState<QuotaSnapshot>({
    limit: 30,
    remaining: 30,
    resetSeconds: 0,
    updatedAt: null,
  });
  const [statuteRequest, setStatuteRequest] = useState<StatuteRequest | null>(null);
  const [pendingCloud7bConfirm, setPendingCloud7bConfirm] = useState<boolean>(false);
  const [showRightXray, setShowRightXray] = useState<boolean>(false);
  const [councilMode, setCouncilMode] = useState<boolean>(false);

  const { activeSession, createSession, setInputQuery, exportSession } = useWorkspaceSessions();

  useEffect(() => {
    const root = document.documentElement;
    root.classList.add("theme-switching");
    if (theme === "dark") {
      root.setAttribute("data-theme", "dark");
    } else {
      root.removeAttribute("data-theme");
    }
    void root.offsetHeight;
    let raf1 = 0;
    let raf2 = 0;
    raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => {
        root.classList.remove("theme-switching");
      });
    });
    try {
      localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch (_e) {
      // ignore
    }
    return () => {
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
      root.classList.remove("theme-switching");
    };
  }, [theme]);

  useEffect(() => {
    try {
      localStorage.setItem(SIDEBAR_STORAGE_KEY, sidebarCollapsed ? "1" : "0");
    } catch (_e) {
      // ignore
    }
  }, [sidebarCollapsed]);

  useEffect(() => {
    try {
      localStorage.setItem(CURSOR_FX_STORAGE_KEY, cursorFxEnabled ? "1" : "0");
    } catch (_e) {
      // ignore
    }
  }, [cursorFxEnabled]);

  useEffect(() => {
    if (!showRightXray && councilMode) {
      setCouncilMode(false);
    }
  }, [showRightXray, councilMode]);

  useEffect(() => {
    if (!statusBanner) return;
    const timer = setTimeout(() => setStatusBanner(null), 5000);
    return () => clearTimeout(timer);
  }, [statusBanner]);

  useEffect(() => {
    const unsub = subscribeQuota((q) => setQuotaInfo(q));
    return unsub;
  }, []);

  useEffect(() => {
    const onPopState = () => setCurrentRoute(resolveRouteFromLocation());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigateTo = useCallback((route: string) => {
    const target = VALID_ROUTES.has(route) ? route : "/";
    setCurrentRoute(target);
    if (window.location.pathname !== target) {
      window.history.pushState({}, "", target);
    }
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandPaletteOpen((prev) => !prev);
        return;
      }
      if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
        const lowerKey = e.key.toLowerCase();
        if (lowerKey === "x" && currentRoute === "/") {
          e.preventDefault();
          setShowRightXray((v) => !v);
          return;
        }
        const route = ALT_SHORTCUT_ROUTES[e.key];
        if (route) {
          e.preventDefault();
          navigateTo(route);
          return;
        }
      }
      if (!e.ctrlKey && !e.metaKey && !e.altKey && e.key === "/") {
        const activeEl = document.activeElement as HTMLElement | null;
        const tag = activeEl?.tagName || "";
        const isTypingTarget =
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          Boolean(activeEl?.isContentEditable);
        const hasOpenDialog = Boolean(document.querySelector('[role="dialog"]'));
        if (!isTypingTarget && !hasOpenDialog) {
          const selectors = [
            "#workspace-composer-input",
            "#rag-query-input",
            "#curriculum-search-input",
            "#inh-input",
          ];
          for (const sel of selectors) {
            const target = document.querySelector<HTMLElement>(sel);
            if (target) {
              e.preventDefault();
              target.focus();
              break;
            }
          }
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [currentRoute, navigateTo]);

  const refreshModelStatus = useCallback(async () => {
    try {
      const data = await apiClient.getModelStatus();
      setModelStatus(data);
      if (data?.active_model) {
        setActiveModel(data.active_model);
      }
    } catch (_e) {
      // backend may still be starting
    }
  }, []);

  useEffect(() => {
    refreshModelStatus();
    const timer = setInterval(refreshModelStatus, 20000);
    return () => clearInterval(timer);
  }, [refreshModelStatus]);

  const executeSelectModel = async (targetModel: string) => {
    if (isModelBusy) return;
    setIsModelBusy(true);
    setStatusBanner({
      text: `Đang chuyển đổi cấu hình mô hình sang ${targetModel.toUpperCase()}...`,
      severity: "info",
    });
    try {
      const res = await apiClient.switchModel(targetModel);
      setActiveModel(res.active_model || targetModel);
      await refreshModelStatus();
      setStatusBanner({ text: res.message, severity: "success" });
    } catch (err: any) {
      setStatusBanner({
        text: `Không thể chuyển sang ${targetModel.toUpperCase()}: ${err.message}`,
        severity: "error",
      });
    } finally {
      setIsModelBusy(false);
    }
  };

  const handleSelectModel = (targetModel: string) => {
    if (isModelBusy) return;
    const target = (targetModel || "3b").toLowerCase();
    const rawActive = (modelStatus?.active_model || activeModel || "3b").toLowerCase();
    const resolvedActive = rawActive.includes("7b") ? "7b" : "3b";
    const serverOnline = modelStatus == null ? true : Boolean(modelStatus?.is_server_online);

    if (target === "3b" && resolvedActive === "3b" && serverOnline) {
      return;
    }
    if (target === "7b") {
      if (resolvedActive === "7b" && serverOnline) {
        return;
      }
      setPendingCloud7bConfirm(true);
      return;
    }
    executeSelectModel(target);
  };

  const handleWakeModel = async (targetModel = "3b") => {
    if (isModelBusy) return;
    setIsModelBusy(true);
    setStatusBanner({
      text: `Đang khởi chạy tiến trình llama-server (${targetModel.toUpperCase()})...`,
      severity: "info",
    });
    try {
      const res = await apiClient.wakeModel(targetModel);
      await refreshModelStatus();
      setStatusBanner({ text: res.message, severity: "success" });
    } catch (err: any) {
      setStatusBanner({
        text: `Khởi động mô hình gặp lỗi: ${err.message}`,
        severity: "error",
      });
    } finally {
      setIsModelBusy(false);
    }
  };

  const handleStopModel = async () => {
    if (isModelBusy) return;
    setIsModelBusy(true);
    try {
      const res = await apiClient.stopModel();
      await refreshModelStatus();
      const stoppedPort = modelStatus?.active_port || 8088;
      setStatusBanner({
        text:
          res?.stopped !== false
            ? "Đã dừng tiến trình llama-server cục bộ. Bộ giải Tất định & Pháp điển vẫn hoạt động."
            : `Tiến trình tại cổng ${stoppedPort} vẫn đang trực tuyến.`,
        severity: "info",
      });
    } catch (err: any) {
      setStatusBanner({
        text: `Không thể dừng tiến trình: ${err.message}`,
        severity: "error",
      });
    } finally {
      setIsModelBusy(false);
    }
  };

  const handleSendToWorkspace = useCallback(
    (promptText: string) => {
      setInputQuery(promptText);
      navigateTo("/");
    },
    [navigateTo, setInputQuery]
  );

  const handleToggleCouncilMode = () => {
    setCouncilMode((prev) => {
      const next = !prev;
      setShowRightXray(next);
      return next;
    });
  };

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  const pageTitle =
    currentRoute === "/"
      ? activeSession?.title || ROUTE_TITLES["/"]
      : ROUTE_TITLES[currentRoute] || "VietLawAssist";

  const rawActive = (modelStatus?.active_model || activeModel || "3b").toLowerCase();
  const resolvedActive = rawActive.includes("7b") ? "7b" : "3b";
  const isServerOnline = Boolean(modelStatus?.is_server_online);

  return (
    <div className="h-screen w-screen overflow-hidden flex bg-frost-canvas text-frost-primary">
      <CursorAura enabled={cursorFxEnabled} />
      <AppSidebar
        currentRoute={currentRoute}
        onNavigate={navigateTo}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((v) => !v)}
        mobileOpen={mobileMenuOpen}
        onMobileOpenChange={setMobileMenuOpen}
        activeModel={activeModel}
        modelStatus={modelStatus}
        isModelBusy={isModelBusy}
        onSelectModel={handleSelectModel}
        onWakeModel={handleWakeModel}
        quotaInfo={quotaInfo}
        theme={theme}
        onToggleTheme={toggleTheme}
      />

      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Global Context Topbar across all 5 routes */}
        <header className="h-12 px-4 sm:px-6 border-b border-frost-border bg-frost-surface/90 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <Button
              size="icon"
              variant="ghost"
              aria-label="Mở menu điều hướng"
              onClick={() => setMobileMenuOpen(true)}
              className="lg:hidden shrink-0"
            >
              <Menu className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
            </Button>
            <h1 className="text-sm font-medium text-frost-primary truncate">{pageTitle}</h1>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
            <Button
              size="sm"
              variant="default"
              onClick={() => setCommandPaletteOpen(true)}
              aria-label="Mở bảng lệnh nhanh Ctrl K"
              title="Mở bảng lệnh nhanh (Ctrl+K)"
              className="gap-1.5 px-2 sm:px-2.5"
            >
              <Search className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
              <span className="hidden md:inline">Tìm nhanh</span>
              <kbd className="fm-kbd hidden sm:inline-flex">Ctrl K</kbd>
            </Button>

            <button
              type="button"
              onClick={() => navigateTo("/telemetry")}
              title={
                isServerOnline
                  ? `GGUF ${resolvedActive.toUpperCase()} đang trực tuyến (cổng ${modelStatus?.active_port || 8088})`
                  : `GGUF ${resolvedActive.toUpperCase()} đang chờ — bấm để quản trị mô hình`
              }
              aria-label={`Trạng thái mô hình ${resolvedActive.toUpperCase()}`}
              className="hidden sm:inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 border border-frost-border bg-frost-rail hover:border-frost-accent/50 text-[11px] font-mono text-frost-secondary transition-colors cursor-pointer"
            >
              <span
                className={`h-2 w-2 rounded-full shrink-0 ${
                  isServerOnline ? "bg-frost-success" : "bg-frost-muted"
                }`}
                aria-hidden="true"
              />
              <span className="font-semibold text-frost-primary">
                {resolvedActive.toUpperCase()}
              </span>
            </button>

            <Button
              size="icon"
              variant="ghost"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Chuyển sang giao diện Sáng" : "Chuyển sang giao diện Tối"}
              title={theme === "dark" ? "Giao diện Sáng" : "Giao diện Tối"}
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
              )}
            </Button>

            {currentRoute === "/" && (
              <>
                <Button
                  size="sm"
                  variant={councilMode ? "primary" : "ghost"}
                  onClick={handleToggleCouncilMode}
                  aria-pressed={councilMode}
                  title="Tự động mở X-Ray minh bạch khi trình bày trước Hội đồng"
                  className="hidden sm:inline-flex"
                >
                  <ShieldCheck className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span className="hidden sm:inline">Chế độ Hội đồng</span>
                </Button>
                <Button
                  size="sm"
                  variant={showRightXray ? "primary" : "default"}
                  onClick={() => setShowRightXray((v) => !v)}
                  aria-label={showRightXray ? "Ẩn bảng X-Ray" : "Mở bảng X-Ray"}
                >
                  <PanelRight className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>X-Ray</span>
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  onClick={() => exportSession(activeModel)}
                  aria-label="Xuất phiên làm việc JSON"
                  title="Xuất phiên làm việc JSON"
                  className="hidden sm:inline-flex"
                >
                  <Download className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
                </Button>
              </>
            )}
          </div>
        </header>

        <ErrorBoundary>
          {currentRoute === "/corpus" ? (
            <CorpusExplorer
              onOpenStatute={setStatuteRequest}
              onSendToWorkspace={handleSendToWorkspace}
            />
          ) : currentRoute === "/curriculum" ? (
            <CurriculumHub
              onOpenStatute={setStatuteRequest}
              onSendToWorkspace={handleSendToWorkspace}
            />
          ) : currentRoute === "/verifiers" ? (
            <SymbolicVerifiersLab
              onOpenStatute={setStatuteRequest}
              onSendToWorkspace={handleSendToWorkspace}
            />
          ) : currentRoute === "/telemetry" || currentRoute === "/demo" ? (
            <SystemTelemetryOps
              activeModel={activeModel}
              modelStatus={modelStatus}
              isModelBusy={isModelBusy}
              onSelectModel={handleSelectModel}
              onWakeModel={handleWakeModel}
              onStopModel={handleStopModel}
              onRefreshModelStatus={refreshModelStatus}
            />
          ) : (
            <ReasoningWorkspace
              activeModel={activeModel}
              showRightXray={showRightXray}
              onSetShowRightXray={setShowRightXray}
              onOpenStatute={setStatuteRequest}
              onTelemetryCompleted={refreshModelStatus}
            />
          )}
        </ErrorBoundary>
      </div>

      {/* Auto-dismissing Floating Status Toast */}
      {statusBanner && (
        <div
          role="status"
          aria-live="polite"
          className={`fm-toast-in fixed bottom-4 right-4 z-40 max-w-md frost-card rounded-xl shadow-frost-md px-4 py-2.5 flex items-center justify-between gap-3 text-xs text-frost-primary ${
            statusBanner.severity === "error"
              ? "border-frost-danger/50"
              : statusBanner.severity === "success"
              ? "border-frost-success/50"
              : "border-frost-border"
          }`}
        >
          <div className="flex items-center gap-2 min-w-0">
            {statusBanner.severity === "error" ? (
              <AlertCircle className="h-4 w-4 stroke-[1.5] text-frost-danger shrink-0" aria-hidden="true" />
            ) : statusBanner.severity === "success" ? (
              <CheckCircle2 className="h-4 w-4 stroke-[1.5] text-frost-success shrink-0" aria-hidden="true" />
            ) : (
              <Info className="h-4 w-4 stroke-[1.5] text-frost-accent shrink-0" aria-hidden="true" />
            )}
            <span className="break-words">{statusBanner.text}</span>
          </div>
          <button
            type="button"
            aria-label="Ẩn thông báo trạng thái"
            onClick={() => setStatusBanner(null)}
            className="text-frost-muted hover:text-frost-primary p-0.5 cursor-pointer shrink-0"
          >
            <X className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
          </button>
        </div>
      )}

      <CommandPalette
        open={commandPaletteOpen}
        onOpenChange={setCommandPaletteOpen}
        currentRoute={currentRoute}
        theme={theme}
        activeModel={activeModel}
        showRightXray={showRightXray}
        cursorFxEnabled={cursorFxEnabled}
        onNavigate={navigateTo}
        onCreateSession={createSession}
        onSelectTemplateQuery={(q) => setInputQuery(q)}
        onOpenStatute={setStatuteRequest}
        onToggleTheme={toggleTheme}
        onToggleXray={() => setShowRightXray((v) => !v)}
        onToggleCursorFx={() => setCursorFxEnabled((v) => !v)}
        onSelectModel={handleSelectModel}
      />

      <StatuteDrawer
        request={statuteRequest}
        onClose={() => setStatuteRequest(null)}
        onAskAboutStatute={handleSendToWorkspace}
      />

      <Dialog open={pendingCloud7bConfirm} onOpenChange={setPendingCloud7bConfirm}>
        <DialogContent>
          <div className="space-y-4">
            <div className="border-b border-frost-border pb-3 pr-6">
              <Badge variant="accent" className="mb-2">
                Chính sách vận hành 3B Local &amp; 7B Cloud
              </Badge>
              <DialogTitle>Xác nhận chuyển cấu hình mô hình</DialogTitle>
              <DialogDescription className="mt-1">
                So sánh tài nguyên trước khi kích hoạt mô hình 7B trên máy trạm cục bộ.
              </DialogDescription>
            </div>

            <div className="space-y-3 text-xs text-frost-secondary leading-relaxed">
              <p>
                Hệ thống ưu tiên vận hành mặc định với{" "}
                <strong className="text-frost-primary">
                  Qwen2.5-3B-VietLaw (Q4_K_M, ~1.93 GB)
                </strong>{" "}
                để bảo đảm tốc độ cao (~63 tokens/s trên CUDA GPU hoặc ~14 tokens/s trên CPU) và ổn định bộ nhớ.
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="frost-panel p-3 space-y-1">
                  <div className="text-[11px] font-semibold text-frost-primary">
                    3B Tiêu chuẩn (Khuyên dùng)
                  </div>
                  <div className="font-mono text-xs text-frost-accent">~2.5 GB RAM • Nạp 3.5s</div>
                  <div className="text-[11px] text-frost-muted">
                    Kết hợp AST Sandbox + Citation Guardrail đạt độ chính xác số học 100%.
                  </div>
                </div>
                <div className="frost-panel p-3 space-y-1">
                  <div className="text-[11px] font-semibold text-frost-primary">
                    7B Native LoRA (Cloud)
                  </div>
                  <div className="font-mono text-xs text-frost-primary">~6.0 GB RAM / GPU</div>
                  <div className="text-[11px] text-frost-muted">
                    Trạng thái: {modelStatus?.available_models?.["7b"]?.status || "Ready"} (
                    {modelStatus?.available_models?.["7b"]?.file_name || "4.68 GB + LoRA"}).
                  </div>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2.5 pt-2 border-t border-frost-border">
              <Button variant="default" onClick={() => setPendingCloud7bConfirm(false)}>
                Giữ mô hình 3B ổn định
              </Button>
              <Button
                variant="primary"
                disabled={isModelBusy || !modelStatus?.available_models?.["7b"]?.file_exists}
                onClick={() => {
                  setPendingCloud7bConfirm(false);
                  executeSelectModel("7b");
                }}
              >
                {isModelBusy ? "Đang chuyển mô hình..." : "Chuyển sang 7B trên máy này"}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export default function App() {
  return (
    <WorkspaceSessionProvider>
      <AppShell />
    </WorkspaceSessionProvider>
  );
}
