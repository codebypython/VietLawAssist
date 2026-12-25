import React, { useState } from "react";
import {
  ArrowUpRight,
  Calculator,
  Calendar,
  Play,
  RefreshCw,
} from "lucide-react";
import { apiClient, describeError } from "@/api/client";
import type { HeirStatus, InheritanceCaseState, PatchOperation, StatuteRequest } from "@/api/types";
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
    label: "Trộm cắp · dưới 15 tuổi",
    prompt:
      "Trần Văn An sinh ngày 25/09/2010. Ngày 20/08/2025, An thực hiện hành vi trộm cắp tài sản theo Khoản 1 Điều 173 Bộ luật Hình sự 2015 (khung hình phạt đến 03 năm tù, tội ít nghiêm trọng). Hỏi An có phải chịu trách nhiệm hình sự không?",
  },
  {
    label: "Gây thương tích · khoản 2 Điều 134",
    prompt:
      "Lê Văn Đức sinh ngày 20/08/2009. Ngày 15/08/2025, Đức thực hiện hành vi cố ý gây thương tích theo Khoản 2 Điều 134 Bộ luật Hình sự 2015 (khung hình phạt từ 02 năm đến 06 năm tù, thuộc loại tội phạm nghiêm trọng). Hỏi Đức có phải chịu trách nhiệm hình sự không?",
  },
  {
    label: "Trộm cắp · từ đủ 16 tuổi",
    prompt:
      "Phạm Minh Khang sinh ngày 10/05/2009. Ngày 20/05/2025, Khang thực hiện hành vi trộm cắp tài sản theo Khoản 1 Điều 173 Bộ luật Hình sự 2015 (tội ít nghiêm trọng). Hỏi Khang có phải chịu trách nhiệm hình sự không?",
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
  const [activeTool, setActiveTool] = useState<"inheritance" | "age">(
    "inheritance",
  );
  const [errors, setErrors] = useState<Record<string, string | null>>({});
  const [usingOverride, setUsingOverride] = useState(false);
  const labError = errors[activeTool];
  function setLabError(message: string | null) {
    setErrors((old) => ({ ...old, [activeTool]: message }));
  }
  const [inhMode, setInhMode] = useState<"v2" | "v1">("v2");
  const [v2State, setV2State] = useState<InheritanceCaseState>({
    deceased_name: "Ông Minh",
    spouse_name: "Bà Lan",
    tai_san_chung_vnd: 2_400_000_000,
    tai_san_rieng_vnd: 400_000_000,
    no_chung_vo_chong_vnd: 0,
    no_rieng_vnd: 100_000_000,
    chi_phi_mai_tang_vnd: 0,
    has_valid_will: true,
    heirs: [
      {
        id: "spouse",
        name: "Bà Lan",
        relation: "SPOUSE",
        is_minor: false,
        is_incapable_of_work: false,
        status: "ALIVE",
        children: [],
      },
      {
        id: "child_1",
        name: "Anh Tuấn (24 tuổi)",
        relation: "CHILD",
        age: 24,
        is_minor: false,
        is_incapable_of_work: false,
        status: "ALIVE",
        will_share_fraction: "1",
        children: [],
      },
      {
        id: "child_2",
        name: "Cháu Hà (13 tuổi)",
        relation: "CHILD",
        age: 13,
        is_minor: true,
        is_incapable_of_work: false,
        status: "ALIVE",
        children: [],
      },
    ],
  });
  const [v2Patches, setV2Patches] = useState<PatchOperation[]>([]);

  const [inhInput, setInhInput] = useState(INHERITANCE_PRESETS[0].prompt);
  const [inhResult, setInhResult] = useState<Awaited<
    ReturnType<typeof apiClient.verifyInheritance>
  > | null>(null);
  const [inhLoading, setInhLoading] = useState(false);
  const [whatIfSlots, setWhatIfSlots] = useState<{
    tai_san_chung: number;
    tai_san_rieng: number;
    nghia_vu_tai_san: number;
    co_di_chuc: boolean;
  } | null>(null);

  const [ageInput, setAgeInput] = useState(AGE_PRESETS[1].prompt);
  const [ageResult, setAgeResult] = useState<Awaited<
    ReturnType<typeof apiClient.verifyCriminalAge>
  > | null>(null);
  const [ageLoading, setAgeLoading] = useState(false);

  const runInheritance = async (
    e?: React.FormEvent,
    slotsOverride?: typeof whatIfSlots,
    queryOverride?: string,
  ) => {
    if (e) e.preventDefault();
    if (inhLoading) return;
    setInhLoading(true);
    setInhResult(null);
    setLabError(null);
    const targetQuery = queryOverride !== undefined ? queryOverride : inhInput;
    const useV2 = inhMode === "v2" && !slotsOverride && queryOverride === undefined;
    try {
      const res = useV2
        ? await apiClient.verifyInheritanceV2(
            {
              ...v2State,
              heirs: v2State.heirs
                .filter((h) => v2State.spouse_name || h.relation !== "SPOUSE")
                .map((h) => (v2State.has_valid_will ? h : { ...h, will_share_fraction: null })),
            },
            v2Patches.filter((p) => v2State.spouse_name || p.target_id !== "spouse"),
          )
        : await apiClient.verifyInheritance(targetQuery, slotsOverride || null);
      if (typeof res.solution_text !== "string") throw Error("Chưa nhận được kết quả chia di sản.");
      setInhResult(res);
      setUsingOverride(Boolean(slotsOverride));
      if (!useV2 && !slotsOverride) setWhatIfSlots(null);
      if (!useV2 && res?.slots && !slotsOverride) {
        setWhatIfSlots({
          tai_san_chung: Number(res.slots.tai_san_chung || 0),
          tai_san_rieng: Number(res.slots.tai_san_rieng || 0),
          nghia_vu_tai_san: Number(res.slots.nghia_vu_tai_san || 0),
          co_di_chuc: Boolean(res.slots.co_di_chuc),
        });
      }
    } catch (err) {
      setLabError(describeError(err) || "Không thể thực thi bộ kiểm chứng thừa kế.");
    } finally {
      setInhLoading(false);
    }
  };

  const runAge = async (e?: React.FormEvent, queryOverride?: string) => {
    if (e) e.preventDefault();
    if (ageLoading) return;
    setAgeLoading(true);
    setAgeResult(null);
    setLabError(null);
    const targetQuery = queryOverride !== undefined ? queryOverride : ageInput;
    try {
      const res = await apiClient.verifyCriminalAge(targetQuery);
      if (typeof res.solution_text !== "string")
        throw Error("Chưa nhận được kết quả đối chiếu tuổi.");
      setAgeResult(res);
    } catch (err) {
      setLabError(describeError(err) || "Không thể thực thi bộ tính tuổi chịu TNHS.");
    } finally {
      setAgeLoading(false);
    }
  };

  const retryActiveTool = () => {
    if (activeTool === "inheritance") runInheritance();
    else runAge();
  };

  const handleTextareaShortcut = (
    e: React.KeyboardEvent<HTMLTextAreaElement>,
    runner: () => void,
  ) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      runner();
    }
  };

  const updateWhatIfNumeric = (key: WhatIfNumericKey, nextVal: number) => {
    const safeVal = Number.isFinite(nextVal) ? Math.max(0, nextVal) : 0;
    setInhResult(null);
    setWhatIfSlots((p) => (p ? { ...p, [key]: safeVal } : p));
  };

  const v2Res = inhResult?.v2_result || null;
  const v2Shares = v2Res ? v2Res.allocations || v2Res.shares || [] : [];
  const isEstateConserved = Boolean(
    inhResult?.estate_conservation?.is_conserved ?? v2Res?.conservation_verified,
  );

  return (
    <div>
      <div className="max-w-6xl mx-auto px-4 sm:px-6 py-6 space-y-5">
        <Tabs
          value={activeTool}
          onValueChange={(v) => {
            setActiveTool(v as typeof activeTool);
          }}
        >
          <div className="fm-fx-field relative overflow-hidden rounded-2xl border border-frost-border bg-frost-surface p-5 sm:p-6">
            <div className="fm-arch-grid pointer-events-none absolute inset-0" aria-hidden="true" />
            <div className="fm-fx-spotlight" aria-hidden="true" />
            <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
              <div>
                <div className="fm-eyebrow text-[11px] font-mono uppercase tracking-wider text-frost-muted mb-1">
                  CÔNG CỤ HỌC TẬP
                </div>
                <h2 className="text-lg font-semibold text-frost-primary">Kiểm chứng dữ kiện</h2>
                <p className="text-xs text-frost-secondary mt-0.5">
                  Kiểm tra nhanh bài toán chia thừa kế và điều kiện độ tuổi chịu trách nhiệm hình sự.
                </p>
              </div>

              <TabsList aria-label="Công cụ kiểm chứng tất định" className="flex-wrap">
                <TabsTrigger value="inheritance">
                  <Calculator className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Thừa kế</span>
                </TabsTrigger>
                <TabsTrigger value="age">
                  <Calendar className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Độ tuổi TNHS</span>
                </TabsTrigger>
              </TabsList>
            </div>
          </div>

          {labError && (
            <div className="mt-4">
              <StatePanel
                variant="error"
                title="Không thể kiểm chứng"
                description={labError}
                actionLabel="Thử chạy lại"
                onAction={retryActiveTool}
              />
            </div>
          )}

          {/* TAB 1: INHERITANCE + WHAT-IF */}
          <TabsContent value="inheritance" className="mt-5">
            <fieldset className="min-w-0" disabled={inhLoading} aria-busy={inhLoading}>
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
                <div className="lg:col-span-5 space-y-4">
                  <div className="frost-card fm-glow-card p-4 flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-frost-primary">Dạng nhập</span>
                    <div className="flex items-center gap-1.5">
                      <Button
                        size="sm"
                        variant={inhMode === "v2" ? "primary" : "ghost"}
                        disabled={inhLoading}
                        onClick={() => {
                          setInhMode("v2");
                          setInhResult(null);
                          setWhatIfSlots(null);
                        }}
                      >
                        Dữ kiện mẫu
                      </Button>
                      <Button
                        size="sm"
                        variant={inhMode === "v1" ? "primary" : "ghost"}
                        disabled={inhLoading}
                        onClick={() => {
                          setInhMode("v1");
                          setInhResult(null);
                        }}
                      >
                        Nhập đề
                      </Button>
                    </div>
                  </div>

                  {inhMode === "v2" ? (
                    <form
                      onSubmit={(e) => runInheritance(e)}
                      onChange={() => setInhResult(null)}
                      className="frost-card fm-glow-card p-5 space-y-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-frost-primary">
                          Điều chỉnh tình huống của ông Minh
                        </span>
                        <Badge variant="accent">Đồng</Badge>
                      </div>

                      <div className="grid grid-cols-2 gap-3 text-xs">
                        <label className="space-y-1">
                          <span className="text-[11px] text-frost-muted block">
                            Tài sản chung (VNĐ)
                          </span>
                          <input
                            type="number"
                            min="0"
                            value={v2State.tai_san_chung_vnd}
                            onChange={(e) =>
                              setV2State((s) => ({
                                ...s,
                                tai_san_chung_vnd: Number(e.target.value || 0),
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-frost-canvas border border-frost-border font-mono text-frost-primary tabular-nums"
                          />
                          <span className="block text-[11px] font-mono text-frost-accent tabular-nums">
                            {formatVndCompact(v2State.tai_san_chung_vnd)}
                          </span>
                        </label>
                        <label className="space-y-1">
                          <span className="text-[11px] text-frost-muted block">
                            Tài sản riêng (VNĐ)
                          </span>
                          <input
                            type="number"
                            min="0"
                            value={v2State.tai_san_rieng_vnd}
                            onChange={(e) =>
                              setV2State((s) => ({
                                ...s,
                                tai_san_rieng_vnd: Number(e.target.value || 0),
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-frost-canvas border border-frost-border font-mono text-frost-primary tabular-nums"
                          />
                          <span className="block text-[11px] font-mono text-frost-accent tabular-nums">
                            {formatVndCompact(v2State.tai_san_rieng_vnd)}
                          </span>
                        </label>
                        <label className="space-y-1">
                          <span className="text-[11px] text-frost-muted block">
                            Nợ chung vợ chồng
                          </span>
                          <input
                            type="number"
                            min="0"
                            value={v2State.no_chung_vo_chong_vnd}
                            onChange={(e) =>
                              setV2State((s) => ({
                                ...s,
                                no_chung_vo_chong_vnd: Number(e.target.value || 0),
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-frost-canvas border border-frost-border font-mono text-frost-primary tabular-nums"
                          />
                          <span className="block text-[11px] font-mono text-frost-warning tabular-nums">
                            {formatVndCompact(v2State.no_chung_vo_chong_vnd)}
                          </span>
                        </label>
                        <label className="space-y-1">
                          <span className="text-[11px] text-frost-muted block">Nợ riêng (VNĐ)</span>
                          <input
                            type="number"
                            min="0"
                            value={v2State.no_rieng_vnd}
                            onChange={(e) =>
                              setV2State((s) => ({
                                ...s,
                                no_rieng_vnd: Number(e.target.value || 0),
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-frost-canvas border border-frost-border font-mono text-frost-primary tabular-nums"
                          />
                          <span className="block text-[11px] font-mono text-frost-warning tabular-nums">
                            {formatVndCompact(v2State.no_rieng_vnd)}
                          </span>
                        </label>
                      </div>

                      <div className="flex flex-wrap items-center gap-4 text-xs pt-1">
                        <label className="flex items-center gap-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={v2State.spouse_name !== null}
                            onChange={(e) =>
                              setV2State((s) => ({
                                ...s,
                                spouse_name: e.target.checked ? "Bà Lan" : null,
                              }))
                            }
                            className="accent-frost-accent"
                          />
                          <span className="text-frost-secondary">Có vợ/chồng</span>
                        </label>
                        <label className="flex items-center gap-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={v2State.has_valid_will}
                            onChange={(e) =>
                              setV2State((s) => ({ ...s, has_valid_will: e.target.checked }))
                            }
                            className="accent-frost-accent"
                          />
                          <span className="text-frost-secondary">Có di chúc hợp pháp</span>
                        </label>
                      </div>

                      <div className="space-y-2 pt-2 border-t border-frost-border/60">
                        <div className="flex items-center justify-between">
                          <span className="text-[11px] font-semibold text-frost-muted">
                            Người thừa kế trong tình huống mẫu
                          </span>
                          {v2Patches.length > 0 && (
                            <button
                              type="button"
                              onClick={() => {
                                setV2Patches([]);
                                setInhResult(null);
                              }}
                              className="text-[11px] text-frost-accent hover:underline cursor-pointer"
                            >
                              Đặt lại
                            </button>
                          )}
                        </div>
                        {v2State.heirs
                          .filter((h) => v2State.spouse_name || h.relation !== "SPOUSE")
                          .map((heir) => {
                            const patched = v2Patches.find(
                              (p) => p.op === "UPDATE_HEIR_STATUS" && p.target_id === heir.id,
                            );
                            const currentStatus = (patched?.value as HeirStatus) || heir.status;
                            return (
                              <div
                                key={heir.id}
                                className="flex items-center justify-between gap-2 text-xs bg-frost-rail px-2.5 py-1.5 rounded-lg border border-frost-border/60"
                              >
                                <span className="text-frost-primary font-medium">
                                  {heir.name}
                                  {heir.will_share_fraction && v2State.has_valid_will
                                    ? " · hưởng theo di chúc"
                                    : ""}
                                </span>
                                <select
                                  aria-label={`Trạng thái ${heir.name}`}
                                  style={{ maxWidth: "54%" }}
                                  value={currentStatus}
                                  onChange={(e) => {
                                    const nextStatus = e.target.value as HeirStatus;
                                    setV2Patches((prev) => [
                                      ...prev.filter(
                                        (p) =>
                                          !(
                                            p.op === "UPDATE_HEIR_STATUS" && p.target_id === heir.id
                                          ),
                                      ),
                                      {
                                        op: "UPDATE_HEIR_STATUS",
                                        target_id: heir.id,
                                        value: nextStatus,
                                      },
                                    ]);
                                  }}
                                  className="rounded px-2 py-1 bg-frost-surface border border-frost-border text-[11px] font-mono text-frost-secondary"
                                >
                                  <option value="ALIVE">Còn sống</option>
                                  <option value="PREDECEASED">Chết trước</option>
                                  <option value="DISINHERITED">Bị truất quyền</option>
                                  <option value="UNWORTHY_621">Điều 621</option>
                                  <option value="DISCLAIMED_620">Từ chối nhận</option>
                                </select>
                              </div>
                            );
                          })}
                      </div>

                      <Button
                        type="submit"
                        variant="primary"
                        disabled={inhLoading}
                        className="w-full"
                      >
                        <Play className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                        <span>{inhLoading ? "Đang giải..." : "Tính phần hưởng"}</span>
                      </Button>
                    </form>
                  ) : (
                    <form
                      onSubmit={(e) => runInheritance(e)}
                      className="frost-card fm-glow-card p-5 space-y-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <label
                          htmlFor="inh-input"
                          className="text-xs font-semibold text-frost-primary"
                        >
                          Đề bài chia di sản thừa kế
                        </label>
                        <Badge variant="accent">Văn bản</Badge>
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
                        onChange={(e) => {
                          setInhResult(null);
                          setWhatIfSlots(null);
                          setInhInput(e.target.value);
                        }}
                        onKeyDown={(e) => handleTextareaShortcut(e, () => runInheritance())}
                        className="w-full p-3 rounded-xl bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-sm text-frost-primary leading-relaxed"
                      />
                      <div className="flex items-center justify-between gap-2 text-[11px] text-frost-muted">
                        <span>Chạy nhanh từ ô nhập</span>
                        <kbd className="fm-kbd">Ctrl+Enter</kbd>
                      </div>
                      <Button
                        type="submit"
                        variant="primary"
                        disabled={inhLoading}
                        className="w-full"
                      >
                        <Play className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                        <span>{inhLoading ? "Đang thực thi..." : "Kiểm tra phép chia"}</span>
                      </Button>
                    </form>
                  )}

                  {whatIfSlots && (
                    <div className="frost-panel fm-glow-card p-5 space-y-3.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-frost-primary">
                          Thử thay đổi dữ kiện
                        </span>
                        <Badge variant="muted">Tùy chọn</Badge>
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
                                <span
                                  className={`text-[11px] font-mono tabular-nums ${
                                    field.key === "nghia_vu_tai_san"
                                      ? "text-frost-warning"
                                      : "text-frost-accent"
                                  }`}
                                >
                                  {formatVndCompact(currentVal)}
                                </span>
                              </div>
                              <input
                                id={`whatif-${field.key}`}
                                type="number"
                                min="0"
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
                            onChange={(e) => {
                              setInhResult(null);
                              setWhatIfSlots((p) =>
                                p ? { ...p, co_di_chuc: e.target.checked } : p,
                              );
                            }}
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
                        <span>Tính lại với dữ kiện mới</span>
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
                      description="Điều chỉnh dữ kiện hoặc nhập đề để xem từng bước chia và kiểm tra tổng di sản."
                      actionLabel="Chạy mẫu thừa kế"
                      onAction={() => runInheritance()}
                    />
                  )}

                  {!inhLoading && inhResult && (
                    <div className="frost-card fm-glow-card p-5 space-y-4">
                      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-frost-border">
                        <Badge variant={isEstateConserved ? "success" : "warning"}>
                          {isEstateConserved
                            ? "Đã đối chiếu tổng di sản"
                            : "Cần kiểm tra lại cân đối"}
                        </Badge>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-xs text-frost-muted tabular-nums">
                            {inhResult.ast_latency_ms ?? "—"} ms
                          </span>
                          {onSendToWorkspace && inhMode === "v1" && !usingOverride && (
                            <Button
                              size="sm"
                              variant="primary"
                              onClick={() => onSendToWorkspace(inhInput)}
                            >
                              <span>Hỏi trong Giải đề</span>
                              <ArrowUpRight
                                className="h-3.5 w-3.5 stroke-[1.5]"
                                aria-hidden="true"
                              />
                            </Button>
                          )}
                        </div>
                      </div>

                      {usingOverride && (
                        <p className="callout">Kết quả theo dữ kiện đã điều chỉnh.</p>
                      )}
                      {inhResult.scope === "first_estate_only" && (
                        <p role="status" className="callout">
                          Chỉ xét lần mở thừa kế đầu tiên.
                        </p>
                      )}
                      {inhResult.estate_assumptions?.map((item, i) => (
                        <p key={i} className="callout">
                          {item}
                        </p>
                      ))}
                      <LegalMarkdownRenderer content={inhResult.solution_text} />
                      {v2Res && (
                        <details>
                          <summary>Đối chiếu số liệu</summary>
                          {v2Res.net_estate_vnd != null && (
                            <p>Di sản ròng · {v2Res.net_estate_vnd.toLocaleString("vi-VN")} đồng</p>
                          )}
                          {v2Shares.length > 0 && (
                            <div
                              className="table-scroll"
                              role="region"
                              aria-label="Phân chia theo dữ kiện"
                              tabIndex={0}
                            >
                              <table>
                                <thead>
                                  <tr>
                                    <th scope="col">Người hưởng</th>
                                    <th scope="col">Tỷ lệ</th>
                                    <th scope="col">Số tiền (đồng)</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {v2Shares.map((row, i) => (
                                    <tr key={i}>
                                      <td>{row.heir_name || row.name || row.heir_id}</td>
                                      <td>{row.exact_fraction ?? "—"}</td>
                                      <td>{row.amount_vnd?.toLocaleString("vi-VN") ?? "—"}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                          {v2Res.state_escheat_622_vnd != null && (
                            <p>
                              Phần thuộc Nhà nước ·{" "}
                              {v2Res.state_escheat_622_vnd.toLocaleString("vi-VN")} đồng
                            </p>
                          )}
                          {v2Res.citations?.map((c) => (
                            <p key={c}>{c}</p>
                          ))}
                        </details>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </fieldset>
          </TabsContent>

          {/* TAB 2: CRIMINAL AGE */}
          <TabsContent value="age" className="mt-5">
            <fieldset className="min-w-0" disabled={ageLoading} aria-busy={ageLoading}>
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
                    rows={6}
                    value={ageInput}
                    onChange={(e) => {
                      setAgeResult(null);
                      setAgeInput(e.target.value);
                    }}
                    onKeyDown={(e) => handleTextareaShortcut(e, () => runAge())}
                    className="w-full min-h-[140px] p-3 rounded-xl bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-sm text-frost-primary leading-relaxed"
                  />
                  <div className="flex items-center justify-between gap-2 text-[11px] text-frost-muted">
                    <span>Chạy nhanh từ ô nhập</span>
                    <kbd className="fm-kbd">Ctrl+Enter</kbd>
                  </div>
                  <Button type="submit" variant="primary" disabled={ageLoading} className="w-full">
                    <Play className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                    <span>
                      {ageLoading ? "Đang đối chiếu..." : "Tính tuổi & đối chiếu Điều 12"}
                    </span>
                  </Button>
                </form>

                <div className="lg:col-span-7">
                  {ageLoading && <CardSkeleton lines={4} />}
                  {!ageLoading && !ageResult && !labError && (
                    <StatePanel
                      variant="empty"
                      title="Chưa có kết quả đối chiếu độ tuổi"
                      description="Nhập ngày sinh và ngày xảy ra hành vi để xét điều kiện tuổi theo Điều 9 và Điều 12 BLHS."
                      actionLabel="Chạy mẫu tuổi TNHS"
                      onAction={() => runAge()}
                    />
                  )}
                  {!ageLoading && ageResult && (
                    <div className="frost-card fm-glow-card p-5 space-y-4">
                      <div className="p-3.5 rounded-xl bg-frost-accent/10 border border-frost-accent/30 flex flex-wrap items-start justify-between gap-3">
                        <div className="space-y-1 min-w-0 flex-1">
                          <div className="text-xs font-semibold text-frost-accent">
                            {["Điều kiện tuổi", ageResult.citation, ageResult.age_str]
                              .filter(Boolean)
                              .join(" · ")}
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
                            <span>Hỏi trong Giải đề</span>
                            <ArrowUpRight className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                          </Button>
                        )}
                      </div>
                      <LegalMarkdownRenderer content={ageResult.solution_text} />
                    </div>
                  )}
                </div>
              </div>
            </fieldset>
          </TabsContent>

        </Tabs>
      </div>
    </div>
  );
}
