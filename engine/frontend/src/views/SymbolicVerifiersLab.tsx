import React, { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Calculator,
  Calendar,
  Check,
  Copy,
  Play,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { apiClient } from "@/api/client";
import type { StatuteRequest } from "@/api/types";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardSkeleton } from "@/components/ui/skeleton";
import { StatePanel } from "@/components/ui/state-panel";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export interface SymbolicVerifiersLabProps {
  onOpenStatute: (req: StatuteRequest) => void;
  onSendToWorkspace?: (prompt: string) => void;
}

const INHERITANCE_PRESETS = [
  {
    label: "Di chúc truất quyền + Điều 644",
    prompt:
      "Ông Minh và bà Lan là vợ chồng có khối tài sản chung 2,4 tỷ đồng. Ông Minh có tài sản riêng 400 triệu đồng và khoản nợ riêng 100 triệu đồng. Ông bà có 2 con là Tuấn (24 tuổi, khỏe mạnh) và Hà (13 tuổi). Ông Minh mất để lại di chúc hợp pháp cho Tuấn hưởng toàn bộ di sản.",
  },
  {
    label: "Vô hiệu một phần + nợ chung",
    prompt:
      "Ông Nam và bà Hoa là vợ chồng hợp pháp, có khối tài sản chung 3,6 tỷ đồng và khoản nợ chung vợ chồng 400 triệu đồng. Ông bà có 2 người con là Hùng (28 tuổi) và Linh (15 tuổi). Ông Nam mất để lại di chúc chỉ định cho Hùng hưởng 50% di sản, phần còn lại chia theo pháp luật.",
  },
];

const AGE_PRESETS = [
  {
    label: "14 tuổi 11 tháng trộm cắp",
    prompt:
      "Trần Văn An sinh ngày 25/09/2010. Ngày 20/08/2025, An thực hiện hành vi trộm cắp tài sản theo Khoản 1 Điều 173 Bộ luật Hình sự 2015 (khung hình phạt đến 03 năm tù, tội ít nghiêm trọng). Hỏi An có phải chịu trách nhiệm hình sự không?",
  },
  {
    label: "15 tuổi cố ý gây thương tích K2 Đ134",
    prompt:
      "Lê Văn Đức sinh ngày 20/08/2009. Ngày 15/08/2025, Đức thực hiện hành vi cố ý gây thương tích theo Khoản 2 Điều 134 Bộ luật Hình sự 2015 (khung hình phạt từ 02 năm đến 06 năm tù, thuộc loại tội phạm nghiêm trọng). Hỏi Đức có phải chịu trách nhiệm hình sự không?",
  },
  {
    label: "16 tuổi mọi tội phạm",
    prompt:
      "Phạm Minh Khang sinh ngày 10/05/2009. Ngày 20/05/2025, Khang thực hiện hành vi trộm cắp tài sản theo Khoản 1 Điều 173 Bộ luật Hình sự 2015 (tội ít nghiêm trọng). Hỏi Khang có phải chịu trách nhiệm hình sự không?",
  },
];

const GUARDRAIL_PRESETS = [
  {
    label: "Điều luật ma + Nghị định ngoài CSDL",
    query: "Xác định trách nhiệm pháp lý khi vượt đèn đỏ và gây thương tích.",
    text: "Áp dụng Điều 15 Nghị định 168/2024/NĐ-CP để xử phạt vi phạm giao thông, đồng thời căn cứ Điều 134 Bộ luật Hình sự 2015 và Điều 999 Bộ luật Dân sự 2015 để truy cứu trách nhiệm.",
  },
  {
    label: "Trùng số Điều 32 HP vs BLHS",
    query: "Quyền bất khả xâm phạm về đời sống riêng tư và các hình phạt chính.",
    text: "Theo Điều 32 Hiến pháp năm 2013, công dân có quyền bất khả xâm phạm về đời sống riêng tư; đồng thời đối chiếu Điều 32 Bộ luật Hình sự 2015 về hệ thống hình phạt chính.",
  },
];

const PREPROCESS_PRESETS = [
  {
    label: "Lỗi dính chữ 'đ' + viết tắt",
    prompt:
      "Nhậnđ ịnh đúng hay sai (2,0 điểm): Mọi qhxh đều là qhpl và mọi vppl đều phải chịu tnpl theo vbqppl.",
  },
  {
    label: "Đề thi 2 phần Đúng/Sai + Tình huống",
    prompt:
      "Câu 1 (2,0 điểm): Nhậnđ ịnh đúng hay sai: Mọi qhxh đều là qhpl do nhà nước bảođ ảm thực hiện.\nCâu 2 (3,0 điểm): Phân biệt nlhvds của người chưa thành niên theo blds.",
  },
];

function formatVndCompact(value: number): string {
  const num = Number(value);
  if (!Number.isFinite(num) || num <= 0) return "0 VNĐ";
  const fmt = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
  if (num >= 1_000_000_000) {
    return `${fmt.format(num / 1_000_000_000)} tỷ VNĐ`;
  }
  if (num >= 1_000_000) {
    return `${fmt.format(num / 1_000_000)} triệu VNĐ`;
  }
  if (num >= 1_000) {
    return `${fmt.format(num / 1_000)} nghìn VNĐ`;
  }
  return `${Math.round(num).toLocaleString("vi-VN")} VNĐ`;
}

const COMPUTED_VAR_LABELS: Array<{ key: string; label: string }> = [
  { key: "di_san", label: "Di sản thực tế (di_san)" },
  { key: "suat_luat", label: "1 suất theo luật (suat_luat)" },
  { key: "suat_644", label: "Suất 2/3 Điều 644 (suat_644)" },
  { key: "tong_trich_644", label: "Tổng trích Điều 644" },
  { key: "di_chuc_thuc_nhan", label: "Phần hưởng theo di chúc" },
  { key: "chia_theo_phap_luat", label: "Phần chia theo pháp luật" },
];

type WhatIfNumericKey = "tai_san_chung" | "tai_san_rieng" | "nghia_vu_tai_san";

const WHAT_IF_NUMERIC_FIELDS: Array<{ key: WhatIfNumericKey; label: string }> = [
  { key: "tai_san_chung", label: "Tài sản chung (VNĐ)" },
  { key: "tai_san_rieng", label: "Tài sản riêng (VNĐ)" },
  { key: "nghia_vu_tai_san", label: "Nghĩa vụ nợ (VNĐ)" },
];

const MAX_WHAT_IF_SLIDER = 10_000_000_000;
const STEP_WHAT_IF_SLIDER = 50_000_000;

export default function SymbolicVerifiersLab({
  onOpenStatute,
  onSendToWorkspace,
}: SymbolicVerifiersLabProps) {
  const [activeTool, setActiveTool] = useState<"inheritance" | "age" | "guardrail" | "preprocess">(
    "inheritance"
  );
  const [labError, setLabError] = useState<string | null>(null);
  const [copiedPal, setCopiedPal] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const [inhInput, setInhInput] = useState(INHERITANCE_PRESETS[0].prompt);
  const [inhResult, setInhResult] = useState<any>(null);
  const [inhLoading, setInhLoading] = useState(false);
  const [whatIfSlots, setWhatIfSlots] = useState<{
    tai_san_chung: number;
    tai_san_rieng: number;
    nghia_vu_tai_san: number;
    co_di_chuc: boolean;
  } | null>(null);

  const [ageInput, setAgeInput] = useState(AGE_PRESETS[1].prompt);
  const [ageResult, setAgeResult] = useState<any>(null);
  const [ageLoading, setAgeLoading] = useState(false);

  const [guardInputText, setGuardInputText] = useState(
    "Do mâu thuẫn cá nhân, A dùng dao đâm B tử vong tại chỗ với lỗi cố ý trực tiếp. Hành vi của A cấu thành tội phạm theo Điều 128 Bộ luật Hình sự 2015 và đồng thời vi phạm Điều 999 Bộ luật Dân sự 2015."
  );
  const [guardInputQuery, setGuardInputQuery] = useState(
    "A dùng dao đâm B tử vong tại chỗ. Xác định tội danh và điều luật áp dụng."
  );
  const [guardResult, setGuardResult] = useState<any>(null);
  const [guardLoading, setGuardLoading] = useState(false);

  const [prepInput, setPrepInput] = useState(PREPROCESS_PRESETS[1].prompt);
  const [prepResult, setPrepResult] = useState<any>(null);
  const [prepLoading, setPrepLoading] = useState(false);

  const runInheritance = async (
    e?: React.FormEvent,
    slotsOverride?: typeof whatIfSlots,
    queryOverride?: string
  ) => {
    if (e) e.preventDefault();
    setInhLoading(true);
    setLabError(null);
    const targetQuery = queryOverride !== undefined ? queryOverride : inhInput;
    try {
      const res = await apiClient.verifyInheritance(targetQuery, slotsOverride || null);
      setInhResult(res);
      if (res?.slots && !slotsOverride) {
        setWhatIfSlots({
          tai_san_chung: Number(res.slots.tai_san_chung || 0),
          tai_san_rieng: Number(res.slots.tai_san_rieng || 0),
          nghia_vu_tai_san: Number(res.slots.nghia_vu_tai_san || 0),
          co_di_chuc: Boolean(res.slots.co_di_chuc),
        });
      }
    } catch (err: any) {
      setLabError(err?.message || "Không thể thực thi bộ kiểm chứng thừa kế AST.");
    } finally {
      setInhLoading(false);
    }
  };

  const runAge = async (e?: React.FormEvent, queryOverride?: string) => {
    if (e) e.preventDefault();
    setAgeLoading(true);
    setLabError(null);
    const targetQuery = queryOverride !== undefined ? queryOverride : ageInput;
    try {
      const res = await apiClient.verifyCriminalAge(targetQuery);
      setAgeResult(res);
    } catch (err: any) {
      setLabError(err?.message || "Không thể thực thi bộ tính tuổi chịu TNHS.");
    } finally {
      setAgeLoading(false);
    }
  };

  const runGuardrail = async (
    e?: React.FormEvent,
    queryOverride?: string,
    textOverride?: string
  ) => {
    if (e) e.preventDefault();
    setGuardLoading(true);
    setLabError(null);
    const targetQuery = queryOverride !== undefined ? queryOverride : guardInputQuery;
    const targetText = textOverride !== undefined ? textOverride : guardInputText;
    try {
      const res = await apiClient.verifyGuardrail({
        text: targetText,
        query: targetQuery,
        archetype: "SITUATION_VPPL",
      });
      setGuardResult(res);
    } catch (err: any) {
      setLabError(err?.message || "Không thể thực thi kiểm toán Citation Guardrail.");
    } finally {
      setGuardLoading(false);
    }
  };

  const runPreprocess = async (e?: React.FormEvent, queryOverride?: string) => {
    if (e) e.preventDefault();
    setPrepLoading(true);
    setLabError(null);
    const targetQuery = queryOverride !== undefined ? queryOverride : prepInput;
    try {
      const res = await apiClient.verifyPreprocess(targetQuery);
      setPrepResult(res);
    } catch (err: any) {
      setLabError(err?.message || "Không thể thực thi bộ tiền xử lý OCR.");
    } finally {
      setPrepLoading(false);
    }
  };

  const retryActiveTool = () => {
    if (activeTool === "inheritance") runInheritance();
    else if (activeTool === "age") runAge();
    else if (activeTool === "guardrail") runGuardrail();
    else runPreprocess();
  };

  const handleTextareaShortcut = (
    e: React.KeyboardEvent<HTMLTextAreaElement>,
    runner: () => void
  ) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      runner();
    }
  };

  const updateWhatIfNumeric = (key: WhatIfNumericKey, nextVal: number) => {
    const safeVal = Number.isFinite(nextVal) ? Math.max(0, nextVal) : 0;
    setWhatIfSlots((p) => (p ? { ...p, [key]: safeVal } : p));
  };

  const handleCopyPalCode = async () => {
    const code = inhResult?.pal_code;
    if (!code) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(code);
      }
      setCopiedPal(true);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => setCopiedPal(false), 1800);
    } catch (_e) {
      // ignore clipboard errors
    }
  };

  const renderQuantifierBadges = (flags: any) => {
    if (!flags) return null;
    const activeFlags: Array<{ label: string; variant: "accent" | "warning" | "muted" }> = [];
    if (flags.has_universal_quantifier) {
      activeFlags.push({
        label: "Lượng từ phổ quát (Mọi / Tất cả / Luôn)",
        variant: "warning",
      });
    }
    if (flags.has_restrictive_quantifier) {
      activeFlags.push({
        label: "Lượng từ hạn định (Chỉ / Duy nhất)",
        variant: "accent",
      });
    }
    if (flags.has_negation) {
      activeFlags.push({
        label: "Phủ định (Không / Chưa / Chẳng)",
        variant: "warning",
      });
    }
    if (flags.has_possibility) {
      activeFlags.push({
        label: "Khả năng (Có thể / Đôi khi)",
        variant: "muted",
      });
    }
    const matched: string[] = Array.isArray(flags.matched_quantifiers)
      ? flags.matched_quantifiers
      : [];

    if (activeFlags.length === 0 && matched.length === 0) {
      return (
        <span className="text-xs text-frost-muted">
          Không phát hiện lượng từ phổ quát hay phủ định đặc biệt.
        </span>
      );
    }

    return (
      <div className="space-y-2">
        <div className="flex flex-wrap gap-1.5">
          {activeFlags.map((item) => (
            <Badge key={item.label} variant={item.variant}>
              {item.label}
            </Badge>
          ))}
        </div>
        {matched.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono text-frost-secondary">
            <span className="text-frost-muted">Từ khóa khớp:</span>
            {matched.map((tok, i) => (
              <span
                key={`${tok}_${i}`}
                className="px-2 py-0.5 rounded bg-frost-rail border border-frost-border"
              >
                {tok}
              </span>
            ))}
          </div>
        )}
      </div>
    );
  };

  const expandedAbbreviations: Array<{ abbr: string; expansion: string }> = Array.isArray(
    prepResult?.expanded_abbreviations
  )
    ? prepResult.expanded_abbreviations
    : [];

  return (
    <main className="flex-1 overflow-y-auto bg-frost-canvas">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 py-6 space-y-5">
        <Tabs
          value={activeTool}
          onValueChange={(v) => {
            setLabError(null);
            setActiveTool(v as any);
          }}
        >
          <div className="fm-fx-field relative overflow-hidden rounded-2xl border border-frost-border bg-frost-surface p-5 sm:p-6">
            <div className="fm-arch-grid pointer-events-none absolute inset-0" aria-hidden="true" />
            <div className="fm-fx-spotlight" aria-hidden="true" />
            <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
              <div>
                <div className="fm-eyebrow text-[11px] font-mono uppercase tracking-wider text-frost-muted mb-1">
                  NEURO-SYMBOLIC VERIFIERS
                </div>
                <h2 className="text-lg font-semibold text-frost-primary">
                  Phòng Kiểm chứng Tất định
                </h2>
                <p className="text-xs text-frost-secondary mt-0.5">
                  Động cơ tính toán độc lập không ảo giác: Python AST Thừa kế, Tuổi TNHS, Citation
                  Guardrail và OCR.
                </p>
              </div>

              <TabsList aria-label="Công cụ kiểm chứng tất định" className="flex-wrap">
                <TabsTrigger value="inheritance">
                  <Calculator className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Thừa kế AST</span>
                </TabsTrigger>
                <TabsTrigger value="age">
                  <Calendar className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Độ tuổi TNHS</span>
                </TabsTrigger>
                <TabsTrigger value="guardrail">
                  <ShieldAlert className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Guardrail</span>
                </TabsTrigger>
                <TabsTrigger value="preprocess">
                  <Sparkles className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Sửa OCR</span>
                </TabsTrigger>
              </TabsList>
            </div>
          </div>

          {labError && (
            <div className="mt-4">
              <StatePanel
                variant="error"
                title="Lỗi thực thi kiểm chứng"
                description={labError}
                actionLabel="Thử chạy lại"
                onAction={retryActiveTool}
              />
            </div>
          )}

          {/* TAB 1: INHERITANCE + WHAT-IF */}
          <TabsContent value="inheritance" className="mt-5">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <div className="lg:col-span-5 space-y-4">
                <form
                  onSubmit={(e) => runInheritance(e)}
                  className="frost-card fm-glow-card p-5 space-y-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <label htmlFor="inh-input" className="text-xs font-semibold text-frost-primary">
                      Đề bài chia di sản thừa kế
                    </label>
                    <Badge variant="accent">Python AST Sandbox</Badge>
                  </div>

                  {/* Preset Edge-Case Chips */}
                  <div className="flex flex-wrap gap-1.5">
                    {INHERITANCE_PRESETS.map((preset) => (
                      <button
                        key={preset.label}
                        type="button"
                        onClick={() => {
                          setInhInput(preset.prompt);
                          runInheritance(undefined, null, preset.prompt);
                        }}
                        className="rounded-full px-2.5 py-1 text-[11px] border border-frost-border bg-frost-rail text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-colors cursor-pointer"
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>

                  <textarea
                    id="inh-input"
                    rows={5}
                    value={inhInput}
                    onChange={(e) => setInhInput(e.target.value)}
                    onKeyDown={(e) => handleTextareaShortcut(e, () => runInheritance())}
                    className="w-full p-3 rounded-xl bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-sm text-frost-primary leading-relaxed"
                  />
                  <div className="flex items-center justify-between gap-2 text-[11px] text-frost-muted">
                    <span>Chạy nhanh từ ô nhập</span>
                    <kbd className="fm-kbd">Ctrl+Enter</kbd>
                  </div>
                  <Button type="submit" variant="primary" disabled={inhLoading} className="w-full">
                    <Play className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                    <span>{inhLoading ? "Đang thực thi AST..." : "Chạy giải thuật 2 lượt"}</span>
                  </Button>
                </form>

                {whatIfSlots && (
                  <div className="frost-panel fm-glow-card p-5 space-y-3.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-frost-primary">
                        Mô phỏng What-If tham số
                      </span>
                      <Badge variant="muted">Deterministic Delta</Badge>
                    </div>
                    <div className="space-y-3 text-xs">
                      {WHAT_IF_NUMERIC_FIELDS.map((field) => {
                        const currentVal = whatIfSlots[field.key];
                        return (
                          <div
                            key={field.key}
                            className="p-3 rounded-xl bg-frost-rail/60 border border-frost-border space-y-2"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <label
                                htmlFor={`whatif-${field.key}`}
                                className="text-[11px] font-medium text-frost-muted"
                              >
                                {field.label}
                              </label>
                              <span className="text-[11px] font-mono text-frost-accent tabular-nums">
                                {formatVndCompact(currentVal)}
                              </span>
                            </div>
                            <input
                              id={`whatif-${field.key}`}
                              type="number"
                              value={currentVal}
                              onChange={(e) =>
                                updateWhatIfNumeric(field.key, Number(e.target.value || 0))
                              }
                              className="w-full px-2.5 py-1.5 rounded-lg bg-frost-canvas border border-frost-border font-mono text-frost-primary tabular-nums"
                            />
                            <input
                              type="range"
                              min={0}
                              max={MAX_WHAT_IF_SLIDER}
                              step={STEP_WHAT_IF_SLIDER}
                              aria-label={`Thanh trượt ${field.label}`}
                              value={Math.min(MAX_WHAT_IF_SLIDER, Math.max(0, currentVal))}
                              onChange={(e) =>
                                updateWhatIfNumeric(field.key, Number(e.target.value || 0))
                              }
                              className="w-full accent-frost-accent cursor-pointer"
                            />
                            <div className="flex flex-wrap items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() =>
                                  updateWhatIfNumeric(field.key, currentVal + 100_000_000)
                                }
                                className="rounded-md px-2 py-0.5 text-[10.5px] font-mono border border-frost-border bg-frost-surface text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-colors cursor-pointer"
                              >
                                +100tr
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  updateWhatIfNumeric(field.key, currentVal + 500_000_000)
                                }
                                className="rounded-md px-2 py-0.5 text-[10.5px] font-mono border border-frost-border bg-frost-surface text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-colors cursor-pointer"
                              >
                                +500tr
                              </button>
                              <button
                                type="button"
                                onClick={() => updateWhatIfNumeric(field.key, 0)}
                                className="rounded-md px-2 py-0.5 text-[10.5px] font-mono border border-frost-border bg-frost-surface text-frost-muted hover:border-frost-accent hover:text-frost-primary transition-colors cursor-pointer"
                              >
                                Đặt 0
                              </button>
                            </div>
                          </div>
                        );
                      })}

                      <label className="flex items-center gap-2 pt-1 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={whatIfSlots.co_di_chuc}
                          onChange={(e) =>
                            setWhatIfSlots((p) => (p ? { ...p, co_di_chuc: e.target.checked } : p))
                          }
                          className="accent-frost-accent"
                        />
                        <span className="text-xs text-frost-secondary">Có di chúc</span>
                      </label>
                    </div>
                    <Button
                      disabled={inhLoading}
                      onClick={() => runInheritance(undefined, whatIfSlots)}
                      className="w-full"
                    >
                      <RefreshCw className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                      <span>Tính lại theo tham số What-If</span>
                    </Button>
                  </div>
                )}
              </div>

              <div className="lg:col-span-7 space-y-4">
                {inhLoading && <CardSkeleton lines={5} />}

                {!inhLoading && !inhResult && !labError && (
                  <StatePanel
                    variant="empty"
                    title="Chưa có kết quả kiểm chứng thừa kế"
                    description="Nhấn nút chạy để bóc tách thực thể và thực thi giải thuật chia thừa kế bằng Python AST Sandbox."
                    actionLabel="Chạy mẫu thừa kế"
                    onAction={() => runInheritance()}
                  />
                )}

                {!inhLoading && inhResult && (
                  <div className="frost-card fm-glow-card p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-frost-border">
                      <Badge
                        variant={inhResult.estate_conservation?.is_conserved ? "success" : "warning"}
                      >
                        {inhResult.estate_conservation?.is_conserved
                          ? "Bảo toàn di sản 100% (Sai số 0 VNĐ)"
                          : "Cần kiểm tra lại cân đối"}
                      </Badge>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-frost-muted tabular-nums">
                          {inhResult.ast_latency_ms} ms
                        </span>
                        {onSendToWorkspace && (
                          <Button
                            size="sm"
                            variant="primary"
                            onClick={() => onSendToWorkspace(inhInput)}
                          >
                            <span>Đưa sang Bàn làm việc</span>
                            <ArrowUpRight className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                          </Button>
                        )}
                      </div>
                    </div>

                    <Tabs defaultValue="solution">
                      <TabsList>
                        <TabsTrigger value="solution">Lời giải chuẩn Barem</TabsTrigger>
                        <TabsTrigger value="proof">Bằng chứng Python AST</TabsTrigger>
                      </TabsList>
                      <TabsContent value="solution" className="mt-4">
                        <LegalMarkdownRenderer
                          content={inhResult.solution_text}
                          onOpenStatute={onOpenStatute}
                        />
                      </TabsContent>
                      <TabsContent value="proof" className="mt-4 space-y-4">
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono text-xs tabular-nums">
                          <div className="p-2.5 rounded-lg bg-frost-rail border border-frost-border">
                            <span className="text-frost-muted block text-[10.5px]">
                              Tài sản chung
                            </span>
                            <span className="text-frost-primary font-medium block">
                              {Number(inhResult.slots?.tai_san_chung || 0).toLocaleString("vi-VN")} VNĐ
                            </span>
                            <span className="text-[10.5px] text-frost-accent">
                              {formatVndCompact(Number(inhResult.slots?.tai_san_chung || 0))}
                            </span>
                          </div>
                          <div className="p-2.5 rounded-lg bg-frost-rail border border-frost-border">
                            <span className="text-frost-muted block text-[10.5px]">
                              Tài sản riêng
                            </span>
                            <span className="text-frost-primary font-medium block">
                              {Number(inhResult.slots?.tai_san_rieng || 0).toLocaleString("vi-VN")} VNĐ
                            </span>
                            <span className="text-[10.5px] text-frost-accent">
                              {formatVndCompact(Number(inhResult.slots?.tai_san_rieng || 0))}
                            </span>
                          </div>
                          <div className="p-2.5 rounded-lg bg-frost-rail border border-frost-border">
                            <span className="text-frost-muted block text-[10.5px]">
                              Nghĩa vụ tài sản
                            </span>
                            <span className="text-frost-primary font-medium block">
                              {Number(inhResult.slots?.nghia_vu_tai_san || 0).toLocaleString("vi-VN")}{" "}
                              VNĐ
                            </span>
                            <span className="text-[10.5px] text-frost-warning">
                              {formatVndCompact(Number(inhResult.slots?.nghia_vu_tai_san || 0))}
                            </span>
                          </div>
                          <div className="p-2.5 rounded-lg bg-frost-rail border border-frost-border">
                            <span className="text-frost-muted block text-[10.5px]">
                              Di sản thực tế
                            </span>
                            <span className="text-frost-primary font-semibold block">
                              {Number(
                                inhResult.slots?.di_san_thuc_te ??
                                  inhResult.computed_vars?.di_san ??
                                  0
                              ).toLocaleString("vi-VN")}{" "}
                              VNĐ
                            </span>
                            <span className="text-[10.5px] text-frost-success">
                              {formatVndCompact(
                                Number(
                                  inhResult.slots?.di_san_thuc_te ??
                                    inhResult.computed_vars?.di_san ??
                                    0
                                )
                              )}
                            </span>
                          </div>
                        </div>

                        {inhResult.computed_vars && (
                          <div className="rounded-xl border border-frost-border bg-frost-rail/60 p-3.5 space-y-3">
                            <div className="text-[11px] font-mono uppercase tracking-wider text-frost-muted">
                              Biến số thực thi (computed_vars)
                            </div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 font-mono text-xs tabular-nums">
                              {COMPUTED_VAR_LABELS.filter(
                                (item) => inhResult.computed_vars[item.key] !== undefined
                              ).map((item) => {
                                const val = Number(inhResult.computed_vars[item.key] || 0);
                                return (
                                  <div
                                    key={item.key}
                                    className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-frost-surface border border-frost-border"
                                  >
                                    <span className="text-frost-muted truncate">{item.label}</span>
                                    <span className="text-frost-primary font-medium shrink-0">
                                      {val.toLocaleString("vi-VN")} VNĐ
                                    </span>
                                  </div>
                                );
                              })}
                            </div>

                            {inhResult.computed_vars.phan_chia_chi_tiet &&
                              Object.keys(inhResult.computed_vars.phan_chia_chi_tiet).length >
                                0 && (
                                <div className="space-y-1.5 pt-2 border-t border-frost-border/60">
                                  <div className="text-[11px] font-medium text-frost-muted">
                                    Phân chia chi tiết từng người thừa kế:
                                  </div>
                                  <div className="divide-y divide-frost-border/60 rounded-lg border border-frost-border bg-frost-surface">
                                    {Object.entries(
                                      inhResult.computed_vars.phan_chia_chi_tiet
                                    ).map(([person, amount]) => (
                                      <div
                                        key={person}
                                        className="flex items-center justify-between gap-2 px-3 py-1.5 font-mono text-xs tabular-nums"
                                      >
                                        <span className="font-sans text-frost-primary">
                                          {person}
                                        </span>
                                        <span className="text-frost-accent font-medium">
                                          {Number(amount || 0).toLocaleString("vi-VN")} VNĐ (
                                          {formatVndCompact(Number(amount || 0))})
                                        </span>
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              )}
                          </div>
                        )}

                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-medium text-frost-muted">
                              Mã nguồn Python AST (PAL)
                            </span>
                            <Button size="sm" onClick={handleCopyPalCode}>
                              {copiedPal ? (
                                <Check
                                  className="h-3.5 w-3.5 stroke-[1.5] text-frost-success"
                                  aria-hidden="true"
                                />
                              ) : (
                                <Copy className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                              )}
                              <span>{copiedPal ? "Đã sao chép" : "Sao chép mã AST"}</span>
                            </Button>
                          </div>
                          <pre className="p-3.5 rounded-xl bg-frost-rail border border-frost-border font-mono text-xs text-frost-secondary overflow-x-auto">
                            {inhResult.pal_code}
                          </pre>
                        </div>
                      </TabsContent>
                    </Tabs>
                  </div>
                )}
              </div>
            </div>
          </TabsContent>

          {/* TAB 2: CRIMINAL AGE */}
          <TabsContent value="age" className="mt-5">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <form
                onSubmit={(e) => runAge(e)}
                className="lg:col-span-5 frost-card fm-glow-card p-5 space-y-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <label htmlFor="age-input" className="text-xs font-semibold text-frost-primary">
                    Tình huống độ tuổi chịu TNHS
                  </label>
                  <Badge variant="accent">Điều 9 &amp; 12 BLHS</Badge>
                </div>

                {/* Preset Edge-Case Chips */}
                <div className="flex flex-wrap gap-1.5">
                  {AGE_PRESETS.map((preset) => (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() => {
                        setAgeInput(preset.prompt);
                        runAge(undefined, preset.prompt);
                      }}
                      className="rounded-full px-2.5 py-1 text-[11px] border border-frost-border bg-frost-rail text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-colors cursor-pointer"
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>

                <textarea
                  id="age-input"
                  rows={5}
                  value={ageInput}
                  onChange={(e) => setAgeInput(e.target.value)}
                  onKeyDown={(e) => handleTextareaShortcut(e, () => runAge())}
                  className="w-full p-3 rounded-xl bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-sm text-frost-primary leading-relaxed"
                />
                <div className="flex items-center justify-between gap-2 text-[11px] text-frost-muted">
                  <span>Chạy nhanh từ ô nhập</span>
                  <kbd className="fm-kbd">Ctrl+Enter</kbd>
                </div>
                <Button type="submit" variant="primary" disabled={ageLoading} className="w-full">
                  <Play className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>{ageLoading ? "Đang đối chiếu..." : "Tính tuổi & đối chiếu Điều 12"}</span>
                </Button>
              </form>

              <div className="lg:col-span-7">
                {ageLoading && <CardSkeleton lines={4} />}
                {!ageLoading && !ageResult && !labError && (
                  <StatePanel
                    variant="empty"
                    title="Chưa có kết quả đối chiếu độ tuổi"
                    description="Nhấn nút để tính chính xác số ngày tuổi và đối chiếu danh mục 21 tội danh tại Khoản 2 Điều 12 BLHS."
                    actionLabel="Chạy mẫu tuổi TNHS"
                    onAction={() => runAge()}
                  />
                )}
                {!ageLoading && ageResult && (
                  <div className="frost-card fm-glow-card p-5 space-y-4">
                    <div className="p-3.5 rounded-xl bg-frost-accent/10 border border-frost-accent/30 flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1 min-w-0 flex-1">
                        <div className="text-xs font-semibold text-frost-accent">
                          Kết luận ({ageResult.citation}) • {ageResult.age_str}
                        </div>
                        <div className="text-sm font-semibold text-frost-primary break-words">
                          {ageResult.conclusion}
                        </div>
                      </div>
                      {onSendToWorkspace && (
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => onSendToWorkspace(ageInput)}
                        >
                          <span>Đưa sang Bàn làm việc</span>
                          <ArrowUpRight className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                        </Button>
                      )}
                    </div>
                    <LegalMarkdownRenderer
                      content={ageResult.solution_text}
                      onOpenStatute={onOpenStatute}
                    />
                  </div>
                )}
              </div>
            </div>
          </TabsContent>

          {/* TAB 3: CITATION GUARDRAIL */}
          <TabsContent value="guardrail" className="mt-5">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <form
                onSubmit={(e) => runGuardrail(e)}
                className="lg:col-span-5 frost-card fm-glow-card p-5 space-y-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-frost-primary">
                    Kiểm toán trích dẫn SQLite WAL
                  </span>
                  <Badge variant="accent">Guardrail</Badge>
                </div>

                {/* Preset Edge-Case Chips */}
                <div className="flex flex-wrap gap-1.5">
                  {GUARDRAIL_PRESETS.map((preset) => (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() => {
                        setGuardInputQuery(preset.query);
                        setGuardInputText(preset.text);
                        runGuardrail(undefined, preset.query, preset.text);
                      }}
                      className="rounded-full px-2.5 py-1 text-[11px] border border-frost-border bg-frost-rail text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-colors cursor-pointer"
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>

                <div className="space-y-1">
                  <label htmlFor="guard-query" className="text-[11px] font-medium text-frost-muted">
                    Ngữ cảnh đề bài
                  </label>
                  <input
                    id="guard-query"
                    type="text"
                    value={guardInputQuery}
                    onChange={(e) => setGuardInputQuery(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg bg-frost-canvas border border-frost-border text-xs text-frost-primary"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="guard-text" className="text-[11px] font-medium text-frost-muted">
                    Văn bản cần kiểm toán
                  </label>
                  <textarea
                    id="guard-text"
                    rows={5}
                    value={guardInputText}
                    onChange={(e) => setGuardInputText(e.target.value)}
                    onKeyDown={(e) => handleTextareaShortcut(e, () => runGuardrail())}
                    className="w-full p-3 rounded-xl bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-sm text-frost-primary leading-relaxed"
                  />
                </div>
                <div className="flex items-center justify-between gap-2 text-[11px] text-frost-muted">
                  <span>Chạy nhanh từ ô nhập</span>
                  <kbd className="fm-kbd">Ctrl+Enter</kbd>
                </div>
                <Button type="submit" variant="primary" disabled={guardLoading} className="w-full">
                  <Play className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>{guardLoading ? "Đang kiểm toán..." : "Quét trích dẫn"}</span>
                </Button>
              </form>

              <div className="lg:col-span-7">
                {guardLoading && <CardSkeleton lines={4} />}
                {!guardLoading && !guardResult && !labError && (
                  <StatePanel
                    variant="empty"
                    title="Chưa có báo cáo kiểm toán trích dẫn"
                    description="Nhấn Quét trích dẫn để đối soát từng điều luật trong văn bản với CSDL law_corpus.db."
                    actionLabel="Chạy kiểm toán mẫu"
                    onAction={() => runGuardrail()}
                  />
                )}
                {!guardLoading && guardResult && (
                  <div className="frost-card fm-glow-card p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-frost-border">
                      <Badge variant={guardResult.guardrail.precision >= 1 ? "success" : "danger"}>
                        {guardResult.guardrail.status} • Độ chính xác{" "}
                        {Math.round(guardResult.guardrail.precision * 100)}%
                      </Badge>
                      {onSendToWorkspace && (
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => onSendToWorkspace(guardInputQuery)}
                        >
                          <span>Đưa sang Bàn làm việc</span>
                          <ArrowUpRight className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                        </Button>
                      )}
                    </div>
                    <div className="space-y-2">
                      {guardResult.guardrail.citations.map((c: any, idx: number) => (
                        <div
                          key={idx}
                          className="p-3 rounded-xl bg-frost-rail border border-frost-border flex flex-wrap items-center justify-between gap-2"
                        >
                          <Badge variant={c.is_verified ? "success" : "danger"}>
                            {c.is_verified ? "Xác thực" : "Cảnh báo ảo giác"}
                          </Badge>
                          <span className="font-mono text-xs text-frost-primary">{c.raw_text}</span>
                          <span className="w-full text-[11px] text-frost-muted break-words">
                            {c.details}
                          </span>
                        </div>
                      ))}
                    </div>
                    <LegalMarkdownRenderer
                      content={guardResult.audited_text}
                      onOpenStatute={onOpenStatute}
                    />
                  </div>
                )}
              </div>
            </div>
          </TabsContent>

          {/* TAB 4: OCR & PREPROCESS */}
          <TabsContent value="preprocess" className="mt-5">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <form
                onSubmit={(e) => runPreprocess(e)}
                className="lg:col-span-5 frost-card fm-glow-card p-5 space-y-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <label htmlFor="prep-input" className="text-xs font-semibold text-frost-primary">
                    Khử nhiễu OCR &amp; tách đề đa câu
                  </label>
                  <Badge variant="accent">Phonotactic Engine</Badge>
                </div>

                {/* Preset Edge-Case Chips */}
                <div className="flex flex-wrap gap-1.5">
                  {PREPROCESS_PRESETS.map((preset) => (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() => {
                        setPrepInput(preset.prompt);
                        runPreprocess(undefined, preset.prompt);
                      }}
                      className="rounded-full px-2.5 py-1 text-[11px] border border-frost-border bg-frost-rail text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-colors cursor-pointer"
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>

                <textarea
                  id="prep-input"
                  rows={5}
                  value={prepInput}
                  onChange={(e) => setPrepInput(e.target.value)}
                  onKeyDown={(e) => handleTextareaShortcut(e, () => runPreprocess())}
                  className="w-full p-3 rounded-xl bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-sm text-frost-primary leading-relaxed"
                />
                <div className="flex items-center justify-between gap-2 text-[11px] text-frost-muted">
                  <span>Chạy nhanh từ ô nhập</span>
                  <kbd className="fm-kbd">Ctrl+Enter</kbd>
                </div>
                <Button type="submit" variant="primary" disabled={prepLoading} className="w-full">
                  <Play className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>{prepLoading ? "Đang phân tích..." : "Chuẩn hóa & phân rã"}</span>
                </Button>
              </form>

              <div className="lg:col-span-7">
                {prepLoading && <CardSkeleton lines={3} />}
                {!prepLoading && !prepResult && !labError && (
                  <StatePanel
                    variant="empty"
                    title="Chưa có kết quả tiền xử lý OCR"
                    description="Nhấn Chuẩn hóa & phân rã để kiểm tra cơ chế sửa dính chữ OCR và tách đề thi đa câu."
                    actionLabel="Chạy tiền xử lý mẫu"
                    onAction={() => runPreprocess()}
                  />
                )}
                {!prepLoading && prepResult && (
                  <div className="frost-card fm-glow-card p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-frost-border">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant={prepResult.was_modified ? "accent" : "muted"}>
                          {prepResult.was_modified
                            ? "Đã sửa lỗi OCR / Chuẩn hóa"
                            : "Không có thay đổi"}
                        </Badge>
                        {prepResult.detected_archetype && (
                          <Badge>{prepResult.detected_archetype}</Badge>
                        )}
                      </div>
                      {onSendToWorkspace && (
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() =>
                            onSendToWorkspace(prepResult.normalized_query || prepInput)
                          }
                        >
                          <span>Đưa sang Bàn làm việc</span>
                          <ArrowUpRight className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                        </Button>
                      )}
                    </div>

                    <div className="space-y-1.5">
                      <div className="text-xs font-medium text-frost-muted">
                        Chuỗi sau khi khử nhiễu
                      </div>
                      <div className="p-3.5 rounded-xl bg-frost-rail border border-frost-border font-mono text-xs text-frost-primary break-words">
                        {prepResult.normalized_query}
                      </div>
                    </div>

                    {/* Expanded Abbreviations */}
                    <div className="space-y-1.5">
                      <div className="text-xs font-medium text-frost-muted">
                        Mở rộng từ viết tắt pháp lý ({expandedAbbreviations.length})
                      </div>
                      {expandedAbbreviations.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {expandedAbbreviations.map((item, idx) => (
                            <Badge key={`${item.abbr}_${idx}`} variant="accent" className="font-mono">
                              {item.abbr} -&gt; {item.expansion}
                            </Badge>
                          ))}
                        </div>
                      ) : (
                        <div className="text-xs text-frost-muted">
                          Không phát hiện từ viết tắt chuyên ngành cần mở rộng.
                        </div>
                      )}
                    </div>

                    {/* Quantifier & Polarity Flags */}
                    <div className="space-y-1.5">
                      <div className="text-xs font-medium text-frost-muted">
                        Cờ lượng từ &amp; phân cực logic
                      </div>
                      {renderQuantifierBadges(prepResult.quantifier_polarity_flags)}
                    </div>

                    <div className="space-y-2 pt-2 border-t border-frost-border/60">
                      <div className="text-xs font-medium text-frost-muted">
                        Phân rã đề thi đa câu ({prepResult.sub_questions_count} câu)
                      </div>
                      <div className="grid grid-cols-1 gap-2.5">
                        {prepResult.sub_questions.map((sq: any) => (
                          <div
                            key={sq.index}
                            className="p-3.5 rounded-xl bg-frost-rail border border-frost-border space-y-1.5"
                          >
                            <div className="flex items-center justify-between">
                              <span className="text-xs font-semibold text-frost-accent">
                                Câu #{sq.index}
                              </span>
                              <Badge>{sq.archetype}</Badge>
                            </div>
                            <div className="text-xs text-frost-primary break-words">
                              {sq.question}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </TabsContent>
        </Tabs>
      </div>
    </main>
  );
}
