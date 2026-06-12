import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  BookOpen,
  FileText,
  GraduationCap,
  Moon,
  PanelRight,
  Plus,
  Scale,
  Search,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";
import type { StatuteRequest, ThemeMode } from "@/api/types";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { CANONICAL_TEMPLATES } from "@/views/reasoning/constants";

export interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  currentRoute: string;
  theme: ThemeMode;
  activeModel: string;
  showRightXray: boolean;
  cursorFxEnabled?: boolean;
  onNavigate: (route: string) => void;
  onCreateSession: () => void;
  onSelectTemplateQuery: (query: string) => void;
  onOpenStatute: (req: StatuteRequest) => void;
  onToggleTheme: () => void;
  onToggleXray: () => void;
  onToggleCursorFx?: () => void;
  onSelectModel: (model: string) => void;
}

interface PaletteCommand {
  id: string;
  group: "Phân hệ" | "Đề mẫu Barem" | "Tra cứu nhanh Điều luật" | "Thao tác hệ thống";
  title: string;
  subtitle: string;
  keywords: string;
  shortcut?: string;
  Icon: React.ComponentType<{ className?: string }>;
  onSelect: () => void;
}

const QUICK_STATUTES: Array<{
  id: string;
  title: string;
  subtitle: string;
  articleNumber: number;
  lawCode: string;
}> = [
  {
    id: "st_644",
    title: "Điều 644 BLDS 2015",
    subtitle: "Người thừa kế không phụ thuộc vào nội dung của di chúc (2/3 suất)",
    articleNumber: 644,
    lawCode: "BLDS2015",
  },
  {
    id: "st_12",
    title: "Điều 12 BLHS 2015",
    subtitle: "Tuổi chịu trách nhiệm hình sự (đủ 14 đến dưới 16, đủ 16 trở lên)",
    articleNumber: 12,
    lawCode: "BLHS2015",
  },
  {
    id: "st_134",
    title: "Điều 134 BLHS 2015",
    subtitle: "Tội cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác",
    articleNumber: 134,
    lawCode: "BLHS2015",
  },
  {
    id: "st_32_hp",
    title: "Điều 32 Hiến pháp 2013",
    subtitle: "Quyền sở hữu tư nhân và quyền thừa kế được pháp luật bảo hộ",
    articleNumber: 32,
    lawCode: "HP2013",
  },
];

function normalizeSearchText(raw: string): string {
  return (raw || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase()
    .trim();
}

export default function CommandPalette({
  open,
  onOpenChange,
  currentRoute,
  theme,
  activeModel,
  showRightXray,
  cursorFxEnabled = true,
  onNavigate,
  onCreateSession,
  onSelectTemplateQuery,
  onOpenStatute,
  onToggleTheme,
  onToggleXray,
  onToggleCursorFx,
  onSelectModel,
}: CommandPaletteProps) {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIndex(0);
      const timer = setTimeout(() => {
        inputRef.current?.focus();
      }, 20);
      return () => clearTimeout(timer);
    }
  }, [open]);

  const commands = useMemo<PaletteCommand[]>(() => {
    const resolvedModel = (activeModel || "3b").toLowerCase().includes("7b") ? "7b" : "3b";
    const routeCommands: PaletteCommand[] = [
      {
        id: "nav_workspace",
        group: "Phân hệ",
        title: "Hỏi đáp & Giải đề",
        subtitle: "Bàn làm việc Neuro-Symbolic V2 & X-Ray minh bạch",
        keywords: "hoi dap giai de workspace chat /",
        shortcut: "Alt+1",
        Icon: Scale,
        onSelect: () => onNavigate("/"),
      },
      {
        id: "nav_corpus",
        group: "Phân hệ",
        title: "Tra cứu Pháp điển",
        subtitle: "Tìm kiếm lai FTS5 + BGE-M3 + Reranker V2 và duyệt văn bản luật",
        keywords: "phap dien corpus rag fts5 bge-m3 dieu luat",
        shortcut: "Alt+2",
        Icon: BookOpen,
        onSelect: () => onNavigate("/corpus"),
      },
      {
        id: "nav_curriculum",
        group: "Phân hệ",
        title: "Giáo trình & Barem",
        subtitle: "9 chương Giáo trình Pháp luật Đại cương & khung Barem 10 điểm",
        keywords: "giao trinh barem 9 chuong curriculum docs",
        shortcut: "Alt+3",
        Icon: GraduationCap,
        onSelect: () => onNavigate("/curriculum"),
      },
      {
        id: "nav_verifiers",
        group: "Phân hệ",
        title: "Phòng Kiểm chứng",
        subtitle: "Python AST Thừa kế V2, Tuổi TNHS, Guardrail và Sửa OCR",
        keywords: "phong kiem chung ast thua ke tuoi tnhs guardrail ocr",
        shortcut: "Alt+4",
        Icon: ShieldCheck,
        onSelect: () => onNavigate("/verifiers"),
      },
      {
        id: "nav_telemetry",
        group: "Phân hệ",
        title: "Giám sát Hệ thống",
        subtitle: "Giám sát Cloud V2 vLLM, /health/ready, Data Flywheel và SLA",
        keywords: "giam sat telemetry cloud v2 vllm sla flywheel",
        shortcut: "Alt+5",
        Icon: Activity,
        onSelect: () => onNavigate("/telemetry"),
      },
    ];

    const templateCommands: PaletteCommand[] = CANONICAL_TEMPLATES.map((tpl) => ({
      id: `tpl_${tpl.code}`,
      group: "Đề mẫu Barem",
      title: tpl.title,
      subtitle: tpl.query,
      keywords: `de mau barem ${tpl.code} ${tpl.title} ${tpl.query}`,
      shortcut: tpl.code,
      Icon: Sparkles,
      onSelect: () => {
        onSelectTemplateQuery(tpl.query);
        onNavigate("/");
      },
    }));

    const statuteCommands: PaletteCommand[] = QUICK_STATUTES.map((st) => ({
      id: st.id,
      group: "Tra cứu nhanh Điều luật",
      title: st.title,
      subtitle: st.subtitle,
      keywords: `dieu ${st.articleNumber} ${st.lawCode} ${st.title} ${st.subtitle}`,
      shortcut: st.lawCode,
      Icon: FileText,
      onSelect: () =>
        onOpenStatute({
          articleNumber: st.articleNumber,
          lawCode: st.lawCode,
          label: st.title,
        }),
    }));

    const actionCommands: PaletteCommand[] = [
      {
        id: "act_new_session",
        group: "Thao tác hệ thống",
        title: "Phiên hỏi đáp mới",
        subtitle: "Khởi tạo phiên giải đề sạch mới trong thanh lịch sử",
        keywords: "phien moi new chat session tao moi",
        Icon: Plus,
        onSelect: () => {
          onCreateSession();
          onNavigate("/");
        },
      },
      {
        id: "act_toggle_theme",
        group: "Thao tác hệ thống",
        title: theme === "dark" ? "Chuyển sang giao diện Sáng" : "Chuyển sang giao diện Tối",
        subtitle:
          theme === "dark"
            ? "Academic Editorial Warm Light"
            : "Nordic Frost Matte Dark",
        keywords: "theme sang toi dark light giao dien",
        Icon: theme === "dark" ? Sun : Moon,
        onSelect: onToggleTheme,
      },
      {
        id: "act_toggle_xray",
        group: "Thao tác hệ thống",
        title: showRightXray ? "Ẩn bảng X-Ray suy luận" : "Mở bảng X-Ray suy luận",
        subtitle:
          currentRoute === "/"
            ? "Đóng/mở bảng truy vết 5 chặng, dữ liệu RAG & Barem"
            : "Chuyển về Bàn làm việc và bật/tắt bảng X-Ray",
        keywords: "xray bang truy vet suy luan",
        Icon: PanelRight,
        onSelect: () => {
          if (currentRoute !== "/") onNavigate("/");
          onToggleXray();
        },
      },
      {
        id: "act_toggle_cursor_fx",
        group: "Thao tác hệ thống",
        title: "Bật/Tắt hiệu ứng con trỏ tương tác",
        subtitle: cursorFxEnabled
          ? "Đang bật spotlight, viền sáng & con trỏ tùy biến"
          : "Đang tắt — bật lại hiệu ứng con trỏ tương tác",
        keywords: "cursor con tro hieu ung spotlight pointer fx glow",
        shortcut: cursorFxEnabled ? "ON" : "OFF",
        Icon: Sparkles,
        onSelect: () => onToggleCursorFx?.(),
      },
      {
        id: "act_model_3b",
        group: "Thao tác hệ thống",
        title: "Chọn mô hình 3B Local",
        subtitle:
          resolvedModel === "3b"
            ? "Đang cấu hình 3B Local Standard"
            : "Chuyển về cấu hình 3B Local ổn định bộ nhớ",
        keywords: "model 3b local gguf qwen",
        shortcut: resolvedModel === "3b" ? "ACTIVE" : undefined,
        Icon: Scale,
        onSelect: () => onSelectModel("3b"),
      },
      {
        id: "act_model_7b",
        group: "Thao tác hệ thống",
        title: "Chọn mô hình 7B Cloud",
        subtitle:
          resolvedModel === "7b"
            ? "Đang cấu hình Qwen2.5-7B-Instruct-AWQ (Cloud V2)"
            : "Mở hộp thoại xác nhận chuyển sang Cloud V2 (Qwen2.5-7B-Instruct-AWQ)",
        keywords: "model 7b cloud v2 awq qwen",
        shortcut: resolvedModel === "7b" ? "ACTIVE" : undefined,
        Icon: Scale,
        onSelect: () => onSelectModel("7b"),
      },
    ];

    return [...routeCommands, ...templateCommands, ...statuteCommands, ...actionCommands];
  }, [
    activeModel,
    currentRoute,
    cursorFxEnabled,
    onCreateSession,
    onNavigate,
    onOpenStatute,
    onSelectModel,
    onSelectTemplateQuery,
    onToggleCursorFx,
    onToggleTheme,
    onToggleXray,
    showRightXray,
    theme,
  ]);

  const filtered = useMemo(() => {
    const norm = normalizeSearchText(query);
    if (!norm) return commands;
    const terms = norm.split(/\s+/).filter(Boolean);
    return commands.filter((cmd) => {
      const haystack = normalizeSearchText(`${cmd.group} ${cmd.title} ${cmd.subtitle} ${cmd.keywords}`);
      return terms.every((t) => haystack.includes(t));
    });
  }, [commands, query]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  useEffect(() => {
    const el = itemRefs.current[activeIndex];
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ block: "nearest" });
    }
  }, [activeIndex]);

  const executeItem = (cmd: PaletteCommand | undefined) => {
    if (!cmd) return;
    onOpenChange(false);
    cmd.onSelect();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (filtered.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((prev) => (prev + 1) % filtered.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((prev) => (prev - 1 + filtered.length) % filtered.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      executeItem(filtered[activeIndex] || filtered[0]);
    }
  };

  const grouped = useMemo(() => {
    const order: Array<PaletteCommand["group"]> = [
      "Phân hệ",
      "Đề mẫu Barem",
      "Tra cứu nhanh Điều luật",
      "Thao tác hệ thống",
    ];
    let runningIdx = 0;
    return order
      .map((group) => {
        const items = filtered
          .filter((c) => c.group === group)
          .map((item) => {
            const idx = runningIdx;
            runningIdx += 1;
            return { item, idx };
          });
        return { group, items };
      })
      .filter((g) => g.items.length > 0);
  }, [filtered]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        aria-label="Bảng lệnh điều khiển nhanh"
        className="p-0 overflow-hidden max-w-2xl gap-0"
      >
        <DialogTitle className="sr-only">Bảng lệnh điều khiển nhanh VietLawAssist</DialogTitle>
        <DialogDescription className="sr-only">
          Tìm kiếm phân hệ, nạp đề mẫu Barem, mở nhanh điều luật và chuyển đổi cấu hình.
        </DialogDescription>

        <div className="flex items-center gap-2.5 px-4 py-3 pr-12 border-b border-frost-border bg-frost-rail">
          <Search className="h-4 w-4 stroke-[1.5] text-frost-muted shrink-0" aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
            aria-label="Tìm phân hệ, đề mẫu, điều luật hoặc thao tác"
            placeholder="Tìm phân hệ, đề mẫu Barem, Điều 644, Điều 12, chuyển giao diện..."
            className="w-full bg-transparent text-sm text-frost-primary placeholder:text-frost-muted focus:outline-none"
          />
        </div>

        <div
          role="listbox"
          aria-label="Danh sách lệnh khả dụng"
          className="max-h-[380px] overflow-y-auto p-2 space-y-3"
        >
          {filtered.length === 0 ? (
            <div className="py-10 px-4 text-center space-y-1">
              <div className="text-xs font-medium text-frost-primary">
                Không có kết quả khớp với "{query}"
              </div>
              <div className="text-[11px] text-frost-muted">
                Thử gõ: thừa kế, Điều 644, Điều 12, giáo trình, kiểm chứng hoặc tối.
              </div>
            </div>
          ) : (
            grouped.map(({ group, items }) => (
              <div key={group} className="space-y-1">
                <div className="px-2.5 pt-1 pb-0.5">
                  <span className="fm-eyebrow">{group}</span>
                </div>
                {items.map(({ item, idx }) => {
                  const isActive = idx === activeIndex;
                  const Icon = item.Icon;
                  return (
                    <button
                      key={item.id}
                      ref={(el) => {
                        itemRefs.current[idx] = el;
                      }}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      onMouseEnter={() => setActiveIndex(idx)}
                      onClick={() => executeItem(item)}
                      className={`w-full flex items-center justify-between gap-3 rounded-xl px-3 py-2 text-left transition-colors cursor-pointer border ${
                        isActive
                          ? "bg-frost-accent/10 border-frost-accent/40 text-frost-primary"
                          : "bg-transparent border-transparent text-frost-secondary hover:bg-frost-elevated/70"
                      }`}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div
                          className={`h-7 w-7 rounded-lg border flex items-center justify-center shrink-0 ${
                            isActive
                              ? "border-frost-accent/40 bg-frost-surface text-frost-accent"
                              : "border-frost-border bg-frost-rail text-frost-muted"
                          }`}
                        >
                          <Icon className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                        </div>
                        <div className="min-w-0">
                          <div className="text-xs font-medium text-frost-primary truncate">
                            {item.title}
                          </div>
                          <div className="text-[11px] text-frost-muted truncate">
                            {item.subtitle}
                          </div>
                        </div>
                      </div>
                      {item.shortcut && (
                        <kbd className="fm-kbd shrink-0">{item.shortcut}</kbd>
                      )}
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>

        <div className="px-4 py-2 border-t border-frost-border bg-frost-rail flex flex-wrap items-center justify-between gap-2 text-[11px] text-frost-muted">
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <kbd className="fm-kbd">Up</kbd>
              <kbd className="fm-kbd">Down</kbd>
              <span>di chuyển</span>
            </span>
            <span className="inline-flex items-center gap-1">
              <kbd className="fm-kbd">Enter</kbd>
              <span>thực thi</span>
            </span>
            <span className="inline-flex items-center gap-1">
              <kbd className="fm-kbd">Esc</kbd>
              <span>đóng</span>
            </span>
          </div>
          <span className="font-mono text-[10.5px] tabular-nums">{filtered.length} mục</span>
        </div>
      </DialogContent>
    </Dialog>
  );
}
