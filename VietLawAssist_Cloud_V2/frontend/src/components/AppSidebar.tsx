import React, { useEffect, useMemo, useState } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import {
  Activity,
  BookOpen,
  Check,
  GraduationCap,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Pin,
  PinOff,
  Plus,
  Power,
  Scale,
  Search,
  ShieldCheck,
  Sun,
  Trash2,
  X,
} from "lucide-react";
import type { ModelStatusResponse, QuotaSnapshot, ThemeMode } from "@/api/types";
import { Button } from "@/components/ui/button";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";

interface NavItem {
  id: string;
  label: string;
  shortcut: string;
  Icon: React.ComponentType<{ className?: string }>;
}

const NAV_ITEMS: NavItem[] = [
  { id: "/", label: "Hỏi đáp & Giải đề", shortcut: "Alt+1", Icon: Scale },
  { id: "/corpus", label: "Tra cứu Pháp điển", shortcut: "Alt+2", Icon: BookOpen },
  { id: "/curriculum", label: "Giáo trình & Barem", shortcut: "Alt+3", Icon: GraduationCap },
  { id: "/verifiers", label: "Phòng Kiểm chứng", shortcut: "Alt+4", Icon: ShieldCheck },
  { id: "/telemetry", label: "Giám sát Hệ thống", shortcut: "Alt+5", Icon: Activity },
];

export interface AppSidebarProps {
  currentRoute: string;
  onNavigate: (route: string) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  mobileOpen: boolean;
  onMobileOpenChange: (open: boolean) => void;
  activeModel: string;
  modelStatus: ModelStatusResponse | null;
  isModelBusy: boolean;
  onSelectModel: (model: string) => void;
  onWakeModel: (model?: string) => void;
  quotaInfo: QuotaSnapshot;
  theme: ThemeMode;
  onToggleTheme: () => void;
}

function SidebarBody({
  currentRoute,
  onNavigate,
  collapsed,
  onToggleCollapse,
  isMobile,
  onCloseMobile,
  activeModel,
  modelStatus,
  isModelBusy,
  onSelectModel,
  onWakeModel,
  quotaInfo,
  theme,
  onToggleTheme,
}: Omit<AppSidebarProps, "mobileOpen" | "onMobileOpenChange"> & {
  isMobile: boolean;
  onCloseMobile?: () => void;
}) {
  const {
    sessions,
    activeSessionId,
    setActiveSessionId,
    setSelectedMessageId,
    createSession,
    renameSession,
    togglePinSession,
    deleteSession,
    isStreaming,
  } = useWorkspaceSessions();

  const [sessionFilter, setSessionFilter] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  useEffect(() => {
    if (!confirmDeleteId) return;
    const timer = setTimeout(() => setConfirmDeleteId(null), 3500);
    return () => clearTimeout(timer);
  }, [confirmDeleteId]);

  const isOnline = Boolean(modelStatus?.is_server_online);
  const rawActive = (modelStatus?.active_model || activeModel || "3b").toLowerCase();
  const resolvedActive = rawActive.includes("7b") ? "7b" : "3b";
  const normalizedRoute = currentRoute === "/demo" ? "/telemetry" : currentRoute;
  const isDesktopCollapsed = collapsed && !isMobile;

  const filteredSessions = useMemo(() => {
    const q = sessionFilter.trim().toLowerCase();
    const list = q
      ? sessions.filter((s) => (s.title || "").toLowerCase().includes(q))
      : sessions;
    return [...list].sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)));
  }, [sessions, sessionFilter]);

  const handleNav = (route: string) => {
    onNavigate(route);
    if (isMobile && onCloseMobile) onCloseMobile();
  };

  const commitRename = (sessionId: string) => {
    const nextTitle = editingTitle.trim();
    if (nextTitle) {
      renameSession(sessionId, nextTitle);
    }
    setEditingId(null);
  };

  return (
    <div className="flex h-full flex-col bg-frost-rail text-frost-primary select-none">
      {/* Brand & Collapse */}
      <div
        className={`h-12 border-b border-frost-border shrink-0 flex items-center ${
          isDesktopCollapsed ? "px-1.5 justify-center gap-0.5" : "px-3 justify-between"
        }`}
      >
        {isDesktopCollapsed ? (
          <>
            <button
              type="button"
              onClick={() => handleNav("/")}
              aria-label="VietLawAssist — Trang chủ"
              title="VietLawAssist Cloud V2 — ĐHBK Đà Nẵng"
              className="h-7 w-7 rounded-lg bg-frost-accent/15 border border-frost-accent/30 flex items-center justify-center shrink-0 cursor-pointer hover:border-frost-accent/60 transition-colors"
            >
              <Scale className="h-3.5 w-3.5 stroke-[1.5] text-frost-accent" aria-hidden="true" />
            </button>
            <Button
              size="icon"
              variant="ghost"
              aria-label="Mở rộng thanh bên"
              title="Mở rộng thanh bên"
              onClick={onToggleCollapse}
              className="h-7 w-7"
            >
              <PanelLeftOpen className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
            </Button>
          </>
        ) : (
          <>
            <button
              type="button"
              onClick={() => handleNav("/")}
              className="flex items-center gap-2 text-left min-w-0 cursor-pointer"
            >
              <div className="h-7 w-7 rounded-lg bg-frost-accent/15 border border-frost-accent/30 flex items-center justify-center shrink-0">
                <Scale className="h-3.5 w-3.5 stroke-[1.5] text-frost-accent" aria-hidden="true" />
              </div>
              <div className="min-w-0">
                <div className="text-xs font-semibold tracking-tight text-frost-primary truncate">
                  VietLawAssist
                </div>
                <div className="text-[10px] text-frost-muted truncate">ĐHBK Đà Nẵng • Cloud V2</div>
              </div>
            </button>

            {isMobile ? (
              <Button
                size="icon"
                variant="ghost"
                aria-label="Đóng thanh điều hướng"
                onClick={onCloseMobile}
              >
                <X className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
              </Button>
            ) : (
              <Button
                size="icon"
                variant="ghost"
                aria-label="Thu gọn thanh bên"
                title="Thu gọn thanh bên"
                onClick={onToggleCollapse}
              >
                <PanelLeftClose className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
              </Button>
            )}
          </>
        )}
      </div>

      {/* Primary New Chat CTA */}
      <div className="p-2.5 shrink-0">
        <Button
          variant="primary"
          disabled={isStreaming}
          onClick={() => {
            createSession();
            handleNav("/");
          }}
          aria-label="Phiên hỏi đáp mới"
          title={isDesktopCollapsed ? "Phiên hỏi đáp mới" : undefined}
          className={`w-full rounded-xl ${isDesktopCollapsed ? "px-0 justify-center" : "justify-start"}`}
        >
          <Plus className="h-4 w-4 stroke-[1.5] shrink-0" aria-hidden="true" />
          {!isDesktopCollapsed && <span>Phiên hỏi đáp mới</span>}
        </Button>
      </div>

      {/* 5 Modules Navigation */}
      <nav aria-label="Điều hướng phân hệ" className="px-2.5 space-y-0.5 shrink-0">
        {NAV_ITEMS.map(({ id, label, shortcut, Icon }) => {
          const isActive = normalizedRoute === id;
          return (
            <button
              key={id}
              type="button"
              aria-current={isActive ? "page" : undefined}
              title={isDesktopCollapsed ? `${label} (${shortcut})` : undefined}
              onClick={() => handleNav(id)}
              className={`relative w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs font-medium transition-all duration-150 active:scale-[0.99] cursor-pointer ${
                isDesktopCollapsed ? "justify-center px-0" : ""
              } ${
                isActive
                  ? "bg-frost-surface text-frost-primary shadow-frost-sm border border-frost-border"
                  : "text-frost-secondary hover:bg-frost-surface/60 hover:text-frost-primary border border-transparent"
              }`}
            >
              {isActive && !isDesktopCollapsed && (
                <span
                  aria-hidden="true"
                  className="absolute left-0 top-1.5 bottom-1.5 w-[2.5px] rounded-r-full bg-frost-accent"
                />
              )}
              <span className="flex items-center gap-2.5 min-w-0">
                <Icon
                  className={`h-4 w-4 stroke-[1.5] shrink-0 ${
                    isActive ? "text-frost-accent" : "text-frost-muted"
                  }`}
                  aria-hidden="true"
                />
                {!isDesktopCollapsed && <span className="truncate">{label}</span>}
              </span>
              {!isDesktopCollapsed && isActive && (
                <kbd className="fm-kbd hidden xl:inline-flex shrink-0">{shortcut}</kbd>
              )}
            </button>
          );
        })}
      </nav>

      {/* Recent Sessions History */}
      {!isDesktopCollapsed && (
        <div className="flex-1 min-h-0 flex flex-col mt-4 border-t border-frost-border">
          <div className="px-3.5 pt-3 pb-1.5 flex items-center justify-between gap-2">
            <span className="text-[11px] font-medium text-frost-muted">
              Phiên gần đây ({sessions.length}/15)
            </span>
          </div>

          {sessions.length > 2 && (
            <div className="px-2.5 pb-1.5">
              <div className="relative">
                <Search
                  className="h-3 w-3 stroke-[1.5] text-frost-muted absolute left-2.5 top-1/2 -translate-y-1/2"
                  aria-hidden="true"
                />
                <input
                  type="text"
                  value={sessionFilter}
                  onChange={(e) => setSessionFilter(e.target.value)}
                  aria-label="Tìm kiếm phiên làm việc"
                  placeholder="Lọc phiên..."
                  className="w-full pl-7 pr-6 py-1 rounded-lg bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-[11.5px] text-frost-primary placeholder:text-frost-muted"
                />
                {sessionFilter && (
                  <button
                    type="button"
                    aria-label="Xóa bộ lọc phiên"
                    onClick={() => setSessionFilter("")}
                    className="absolute right-1.5 top-1/2 -translate-y-1/2 text-frost-muted hover:text-frost-primary cursor-pointer"
                  >
                    <X className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                  </button>
                )}
              </div>
            </div>
          )}

          <div className="flex-1 overflow-y-auto px-2 pb-2 space-y-0.5">
            {filteredSessions.length === 0 ? (
              <div className="px-2.5 py-4 text-[11px] text-frost-muted text-center">
                Không có phiên khớp "{sessionFilter}".
              </div>
            ) : (
              filteredSessions.map((s) => {
                const active = s.id === activeSessionId && normalizedRoute === "/";
                const isEditing = editingId === s.id;
                const isConfirmingDelete = confirmDeleteId === s.id;
                return (
                  <div
                    key={s.id}
                    className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 transition-colors ${
                      active
                        ? "bg-frost-surface text-frost-primary border border-frost-border shadow-frost-sm"
                        : "text-frost-secondary hover:bg-frost-surface/60 border border-transparent"
                    }`}
                  >
                    {isEditing ? (
                      <div className="flex-1 flex items-center gap-1 min-w-0">
                        <input
                          type="text"
                          autoFocus
                          value={editingTitle}
                          onChange={(e) => setEditingTitle(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              commitRename(s.id);
                            } else if (e.key === "Escape") {
                              setEditingId(null);
                            }
                          }}
                          aria-label={`Nhập tên mới cho ${s.title}`}
                          className="flex-1 min-w-0 px-2 py-0.5 rounded bg-frost-canvas border border-frost-accent text-xs text-frost-primary focus:outline-none"
                        />
                        <button
                          type="button"
                          aria-label="Lưu tên phiên"
                          onClick={() => commitRename(s.id)}
                          className="p-1 rounded text-frost-success hover:bg-frost-elevated cursor-pointer shrink-0"
                        >
                          <Check className="h-3 w-3 stroke-[1.75]" aria-hidden="true" />
                        </button>
                        <button
                          type="button"
                          aria-label="Hủy đổi tên phiên"
                          onClick={() => setEditingId(null)}
                          className="p-1 rounded text-frost-muted hover:text-frost-primary cursor-pointer shrink-0"
                        >
                          <X className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                        </button>
                      </div>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => {
                            setActiveSessionId(s.id);
                            setSelectedMessageId(null);
                            handleNav("/");
                          }}
                          className="flex-1 flex items-center gap-2 text-left min-w-0 cursor-pointer"
                        >
                          {s.pinned ? (
                            <Pin
                              className="h-3.5 w-3.5 stroke-[1.5] text-frost-accent shrink-0"
                              aria-hidden="true"
                            />
                          ) : (
                            <MessageSquare
                              className="h-3.5 w-3.5 stroke-[1.5] text-frost-muted shrink-0"
                              aria-hidden="true"
                            />
                          )}
                          <span className="text-xs truncate">{s.title}</span>
                        </button>

                        {isConfirmingDelete ? (
                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              disabled={isStreaming}
                              aria-label={`Xác nhận xóa ${s.title}`}
                              onClick={() => {
                                setConfirmDeleteId(null);
                                deleteSession(s.id);
                              }}
                              className="px-1.5 py-0.5 rounded bg-frost-danger/15 text-frost-danger border border-frost-danger/40 text-[10.5px] font-medium hover:bg-frost-danger/25 cursor-pointer disabled:opacity-30"
                            >
                              Xác nhận
                            </button>
                            <button
                              type="button"
                              aria-label="Hủy xóa phiên"
                              onClick={() => setConfirmDeleteId(null)}
                              className="p-0.5 rounded text-frost-muted hover:text-frost-primary cursor-pointer"
                            >
                              <X className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                            </button>
                          </div>
                        ) : (
                          <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 focus-within:opacity-100 fm-touch-reveal transition-opacity shrink-0">
                            <button
                              type="button"
                              aria-label={s.pinned ? `Bỏ ghim ${s.title}` : `Ghim ${s.title}`}
                              title={s.pinned ? "Bỏ ghim" : "Ghim phiên"}
                              onClick={() => togglePinSession(s.id)}
                              className={`p-1 rounded cursor-pointer transition-colors ${
                                s.pinned
                                  ? "text-frost-accent hover:bg-frost-elevated"
                                  : "text-frost-muted hover:text-frost-primary hover:bg-frost-elevated"
                              }`}
                            >
                              {s.pinned ? (
                                <PinOff className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                              ) : (
                                <Pin className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                              )}
                            </button>
                            <button
                              type="button"
                              aria-label={`Đổi tên ${s.title}`}
                              title="Đổi tên phiên"
                              onClick={() => {
                                setConfirmDeleteId(null);
                                setEditingId(s.id);
                                setEditingTitle(s.title);
                              }}
                              className="p-1 rounded text-frost-muted hover:text-frost-primary hover:bg-frost-elevated cursor-pointer"
                            >
                              <Pencil className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                            </button>
                            <button
                              type="button"
                              disabled={isStreaming}
                              aria-label={`Xóa ${s.title}`}
                              title="Xóa phiên"
                              onClick={() => setConfirmDeleteId(s.id)}
                              className="p-1 rounded text-frost-muted hover:text-frost-danger hover:bg-frost-danger/10 cursor-pointer disabled:opacity-30"
                            >
                              <Trash2 className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                            </button>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {isDesktopCollapsed && <div className="flex-1" />}

      {/* Bottom Controls: Model Switcher, Quota & Theme */}
      <div className="p-2.5 border-t border-frost-border space-y-2 shrink-0">
        {!isDesktopCollapsed ? (
          <>
            <div
              className="grid grid-cols-2 gap-1 rounded-lg bg-frost-canvas p-0.5 border border-frost-border"
              role="group"
              aria-label="Chọn mô hình suy luận"
            >
              <button
                type="button"
                disabled={isModelBusy}
                aria-pressed={resolvedActive === "3b"}
                onClick={() => {
                  if (isModelBusy || (resolvedActive === "3b" && (modelStatus == null || isOnline))) return;
                  onSelectModel("3b");
                }}
                className={`rounded-md py-1 text-[11px] font-medium transition-colors cursor-pointer ${
                  resolvedActive === "3b"
                    ? "bg-frost-surface text-frost-accent shadow-frost-sm"
                    : "text-frost-muted hover:text-frost-primary"
                }`}
              >
                3B Local
              </button>
              <button
                type="button"
                disabled={isModelBusy}
                aria-pressed={resolvedActive === "7b"}
                onClick={() => {
                  if (isModelBusy || (resolvedActive === "7b" && isOnline)) return;
                  onSelectModel("7b");
                }}
                className={`rounded-md py-1 text-[11px] font-medium transition-colors cursor-pointer ${
                  resolvedActive === "7b"
                    ? "bg-frost-surface text-frost-accent shadow-frost-sm"
                    : "text-frost-muted hover:text-frost-primary"
                }`}
              >
                7B Cloud
              </button>
            </div>

            <div className="flex items-center justify-between gap-1.5 px-1">
              <div className="flex items-center gap-1.5 min-w-0">
                <span
                  className={`h-2 w-2 rounded-full shrink-0 ${
                    isOnline ? "bg-frost-success" : "bg-frost-muted"
                  }`}
                  aria-hidden="true"
                />
                {isOnline ? (
                  <span className="text-[11px] font-mono text-frost-secondary truncate tabular-nums">
                    Cloud V2 Online
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={isModelBusy}
                    onClick={() => onWakeModel("cloud-v2")}
                    className="text-[11px] font-medium text-frost-accent hover:underline cursor-pointer truncate"
                  >
                    {isModelBusy ? "Đang kiểm tra..." : "Cloud Standby"}
                  </button>
                )}
              </div>

              <div className="flex items-center gap-1.5 shrink-0">
                <span
                  className="text-[10.5px] font-mono text-frost-muted tabular-nums"
                  title="Hạn mức điều tiết RFC 6585"
                >
                  {quotaInfo?.remaining ?? 30}/{quotaInfo?.limit ?? 30}
                </span>
                <Button
                  size="icon"
                  variant="ghost"
                  onClick={onToggleTheme}
                  aria-label={theme === "dark" ? "Chuyển sang giao diện Sáng" : "Chuyển sang giao diện Tối"}
                  title={theme === "dark" ? "Giao diện Sáng" : "Giao diện Tối"}
                  className="h-7 w-7"
                >
                  {theme === "dark" ? (
                    <Sun className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  ) : (
                    <Moon className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  )}
                </Button>
              </div>
            </div>
          </>
        ) : (
          <div className="flex flex-col items-center gap-1.5">
            <button
              type="button"
              disabled={isModelBusy}
              onClick={() => onSelectModel(resolvedActive === "3b" ? "7b" : "3b")}
              aria-label={`Mô hình ${resolvedActive.toUpperCase()} — bấm để chuyển cấu hình`}
              title={`Đang chọn ${resolvedActive.toUpperCase()} — bấm để đổi`}
              className="h-7 px-2 rounded-md border border-frost-border bg-frost-surface font-mono text-[10.5px] font-semibold text-frost-accent hover:border-frost-accent/60 transition-colors cursor-pointer flex items-center gap-1"
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isOnline ? "bg-frost-success" : "bg-frost-muted"
                }`}
                aria-hidden="true"
              />
              <span>{resolvedActive.toUpperCase()}</span>
            </button>

            {!isOnline && (
              <Button
                size="icon"
                variant="ghost"
                disabled={isModelBusy}
                onClick={() => onWakeModel("cloud-v2")}
                aria-label="Kiểm tra Cloud V2"
                title="Kiểm tra Cloud V2"
                className="h-7 w-7"
              >
                <Power className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
              </Button>
            )}

            <span
              className="font-mono text-[9.5px] text-frost-muted tabular-nums"
              title="Hạn mức điều tiết RFC 6585"
            >
              {quotaInfo?.remaining ?? 30}/{quotaInfo?.limit ?? 30}
            </span>

            <Button
              size="icon"
              variant="ghost"
              onClick={onToggleTheme}
              aria-label={theme === "dark" ? "Chuyển sang giao diện Sáng" : "Chuyển sang giao diện Tối"}
              title={theme === "dark" ? "Giao diện Sáng" : "Giao diện Tối"}
              className="h-7 w-7"
            >
              {theme === "dark" ? (
                <Sun className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
              ) : (
                <Moon className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
              )}
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}

export default function AppSidebar(props: AppSidebarProps) {
  const desktopWidth = props.collapsed ? "w-16" : "w-[260px]";

  return (
    <>
      {/* Desktop Collapsible Sidebar */}
      <aside
        aria-label="Thanh điều hướng chính"
        className={`hidden lg:flex shrink-0 border-r border-frost-border transition-[width] duration-200 overflow-hidden ${desktopWidth}`}
      >
        <div className="w-full h-full">
          <SidebarBody {...props} isMobile={false} />
        </div>
      </aside>

      {/* Mobile Drawer Sheet */}
      <DialogPrimitive.Root open={props.mobileOpen} onOpenChange={props.onMobileOpenChange}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-frost-canvas/80 backdrop-blur-[1px] lg:hidden" />
          <DialogPrimitive.Content
            aria-describedby={undefined}
            aria-label="Menu điều hướng di động"
            className="fm-drawer-left fixed inset-y-0 left-0 z-50 w-[272px] border-r border-frost-border bg-frost-rail focus:outline-none lg:hidden"
          >
            <DialogPrimitive.Title className="sr-only">Menu điều hướng VietLawAssist</DialogPrimitive.Title>
            <SidebarBody
              {...props}
              isMobile={true}
              onCloseMobile={() => props.onMobileOpenChange(false)}
            />
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>
    </>
  );
}
