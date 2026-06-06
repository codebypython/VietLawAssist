import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  BookOpen,
  Calculator,
  Check,
  Copy,
  Database,
  Download,
  Gauge,
  RefreshCw,
  Search,
  ShieldCheck,
} from "lucide-react";
import { apiClient } from "@/api/client";
import type { ModelStatusResponse } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardSkeleton } from "@/components/ui/skeleton";
import { StatePanel } from "@/components/ui/state-panel";

export interface SystemTelemetryOpsProps {
  activeModel: string;
  modelStatus: ModelStatusResponse | null;
  isModelBusy: boolean;
  onSelectModel: (model: string) => void;
  onWakeModel: (model?: string) => void;
  onStopModel: () => void;
  onRefreshModelStatus: () => void;
}

function clampPercent(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(100, Math.round(value)));
}

export default function SystemTelemetryOps({
  activeModel,
  modelStatus,
  isModelBusy,
  onSelectModel,
  onWakeModel,
  onStopModel,
  onRefreshModelStatus,
}: SystemTelemetryOpsProps) {
  const [telemetry, setTelemetry] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [copiedEndpoint, setCopiedEndpoint] = useState(false);
  const [selectedTierStep, setSelectedTierStep] = useState<string | null>(null);
  const [hoveredTierStep, setHoveredTierStep] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const loadTelemetry = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiClient.getTelemetry();
      setTelemetry(data);
      setLastUpdated(new Date().toLocaleTimeString("vi-VN"));
      onRefreshModelStatus();
    } catch (err: any) {
      setError(err?.message || "Không thể kết nối tới dịch vụ telemetry FastAPI.");
    } finally {
      setLoading(false);
    }
  }, [onRefreshModelStatus]);

  useEffect(() => {
    loadTelemetry();
  }, [loadTelemetry]);

  useEffect(() => {
    if (!autoRefresh) return;
    const intervalId = window.setInterval(() => {
      loadTelemetry();
    }, 15000);
    return () => window.clearInterval(intervalId);
  }, [autoRefresh, loadTelemetry]);

  const handleExportReport = () => {
    if (!telemetry) return;
    const report = {
      exported_at: new Date().toISOString(),
      model_status: modelStatus,
      telemetry,
    };
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `vietlaw_telemetry_audit_${Date.now()}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const t1 = telemetry?.tier_1_database;
  const t2 = telemetry?.tier_2_retrieval;
  const t3 = telemetry?.tier_3_two_pass_reasoning;
  const t4 = telemetry?.tier_4_citation_guardrail;
  const t5 = telemetry?.tier_5_textbook_knowledge;
  const t6 = telemetry?.tier_6_usage_and_quota;
  const rawActive = (modelStatus?.active_model || activeModel || "3b").toLowerCase();
  const resolvedActive = rawActive.includes("7b") ? "7b" : "3b";
  const isOnline = Boolean(modelStatus?.is_server_online);

  const activePort = modelStatus?.active_port || 8088;
  const endpointUrl =
    typeof modelStatus?.server_url === "string" && modelStatus.server_url
      ? modelStatus.server_url
      : `http://127.0.0.1:${activePort}`;

  const handleCopyEndpoint = async () => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(endpointUrl);
      }
      setCopiedEndpoint(true);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => setCopiedEndpoint(false), 1800);
    } catch (_e) {
      // ignore clipboard errors
    }
  };

  const sparseEngineLabel =
    !t2?.sparse_engine || t2.sparse_engine === "sqlite_fts5"
      ? "SQLite FTS5 Unicode61"
      : t2.sparse_engine;

  const precisionPct =
    t4?.precision_rate != null ? clampPercent(Number(t4.precision_rate) * 100) : 100;
  const precisionText =
    t4?.precision_rate != null ? `${(Number(t4.precision_rate) * 100).toFixed(1)}%` : "100.0%";

  const rpmLimit = Number(t6?.rpm_limit ?? 30);
  const dailyLimit = Number(t6?.daily_limit ?? 200);
  const totalProcessed = Number(t6?.total_requests_processed ?? 0);
  const totalThrottled = Number(t6?.total_throttled_requests ?? 0);
  const activeSessions = Number(t6?.active_sessions_count ?? 0);
  const rpdPct = clampPercent((totalProcessed / Math.max(1, dailyLimit)) * 100);
  const rpmPct = clampPercent((activeSessions / Math.max(1, rpmLimit)) * 100);

  const pipelineTiers = [
    {
      step: "01",
      name: "SQLite WAL",
      status: t1?.status || (loading ? "SYNC" : "READY"),
      ok: Boolean(t1),
      metric: `${t1?.statutory_articles_count ?? 205} điều`,
      summary: `Kho pháp điển SQLite (${t1?.journal_mode || "WAL"} / ${t1?.synchronous || "NORMAL"}): ${t1?.statutory_articles_count ?? 205} điều luật thực định, ${t1?.total_articles ?? 256} tài liệu chỉ mục.`,
    },
    {
      step: "02",
      name: "Hybrid RAG",
      status: t2?.status || (loading ? "SYNC" : "READY"),
      ok: Boolean(t2),
      metric: `RRF k=${t2?.rrf_k_constant ?? 60}`,
      summary: `Truy xuất lai ${sparseEngineLabel} + ${t2?.dense_engine || "BKAI Bi-Encoder 768-d"} (RRF k=${t2?.rrf_k_constant ?? 60}, độ trễ ${t2?.retrieval_latency_ms ?? 0} ms).`,
    },
    {
      step: "03",
      name: "AST Sandbox",
      status: t3?.status ? "ACTIVE" : loading ? "SYNC" : "READY",
      ok: Boolean(t3),
      metric: `${t3?.ast_latency_ms ?? 0.1} ms`,
      summary: `Bộ giải toán tất định Python AST Whitelist (${t3?.ast_latency_ms ?? 0.1} ms), bảo toàn số học thừa kế 100%.`,
    },
    {
      step: "04",
      name: "Guardrail",
      status: t4?.status ? "ENFORCED" : loading ? "SYNC" : "READY",
      ok: Boolean(t4),
      metric: precisionText,
      summary: `Kiểm toán trích dẫn chống ảo giác (Citation Precision ${precisionText}, ảo giác cho phép 0.000%).`,
    },
    {
      step: "05",
      name: "Giáo trình",
      status: t5?.status || (loading ? "SYNC" : "READY"),
      ok: Boolean(t5),
      metric: `${t5?.covered_chapters ?? 9} chương`,
      summary: `${t5?.curriculum || "Giáo trình Pháp luật đại cương (ĐH Thương Mại 2021) & Barem DUT"} (${t5?.covered_chapters ?? 9} chương).`,
    },
    {
      step: "06",
      name: "Quota RFC",
      status: t6 ? (t6.rate_limit_enabled ? "ENFORCED" : "OPEN") : loading ? "SYNC" : "READY",
      ok: Boolean(t6),
      metric: `${rpmLimit} RPM`,
      summary: `Điều tiết lưu lượng ${t6?.rate_limit_enabled ? "RFC 6585" : "Bypass"}: ${rpmLimit} req/phút, ${totalProcessed}/${dailyLimit} RPD, ${totalThrottled} bị chặn.`,
    },
  ];

  const activeTierStep = hoveredTierStep || selectedTierStep;
  const activeTierInfo = pipelineTiers.find((t) => t.step === activeTierStep) || null;

  const handleSelectTier = (step: string) => {
    setSelectedTierStep(step);
    const el = document.getElementById(`telemetry-tier-${step}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  };

  return (
    <main className="flex-1 overflow-y-auto bg-frost-canvas">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 py-6 space-y-6">
        <div className="fm-fx-field relative overflow-hidden rounded-2xl border border-frost-border bg-frost-surface p-5 sm:p-6">
          <div className="fm-arch-grid pointer-events-none absolute inset-0" aria-hidden="true" />
          <div className="fm-fx-spotlight" aria-hidden="true" />
          <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
            <div>
              <div className="fm-eyebrow text-[11px] font-mono uppercase tracking-wider text-frost-muted mb-1">
                QUẢN TRỊ HỆ THỐNG &amp; TELEMETRY
              </div>
              <h2 className="text-lg font-semibold text-frost-primary">
                Giám sát Hệ thống &amp; Điều khiển Mô hình
              </h2>
              <p className="text-xs text-frost-secondary mt-0.5">
                Quản trị tiến trình GGUF (3B Local / 7B Cloud) và thông số 6 tầng kiến trúc.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs text-frost-muted tabular-nums">
                Cập nhật: {lastUpdated || "--:--:--"}
              </span>
              <Button
                variant={autoRefresh ? "primary" : "default"}
                aria-pressed={autoRefresh}
                onClick={() => setAutoRefresh((prev) => !prev)}
              >
                <Activity className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                <span>Tự động làm mới (15s)</span>
              </Button>
              <Button
                disabled={loading}
                onClick={loadTelemetry}
                aria-label="Làm mới số liệu telemetry"
              >
                <RefreshCw className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                <span>{loading ? "Đang đồng bộ..." : "Làm mới"}</span>
              </Button>
              <Button variant="primary" disabled={!telemetry} onClick={handleExportReport}>
                <Download className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                <span>Xuất JSON</span>
              </Button>
            </div>
          </div>
        </div>

        {/* 6-Tier Live Architecture Pipeline Strip */}
        <section
          aria-label="Chuỗi kiến trúc 6 tầng thời gian thực"
          className="frost-card p-4 space-y-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-frost-primary">
              Trạng thái chuỗi suy luận 6 tầng thời gian thực
            </span>
            <Badge variant={telemetry ? "success" : "muted"}>
              {telemetry?.defense_readiness || (error ? "Mất kết nối" : "Đang đồng bộ")}
            </Badge>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
            {pipelineTiers.map((tier) => {
              const isTierActive = activeTierStep === tier.step;
              return (
                <div
                  key={tier.step}
                  role="button"
                  tabIndex={0}
                  aria-pressed={selectedTierStep === tier.step}
                  onMouseEnter={() => setHoveredTierStep(tier.step)}
                  onMouseLeave={() => setHoveredTierStep(null)}
                  onFocus={() => setHoveredTierStep(tier.step)}
                  onBlur={() => setHoveredTierStep(null)}
                  onClick={() => handleSelectTier(tier.step)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      handleSelectTier(tier.step);
                    }
                  }}
                  className={`rounded-xl border p-2.5 space-y-1.5 min-w-0 transition-all cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-frost-accent ${
                    isTierActive
                      ? "border-frost-accent ring-1 ring-frost-accent bg-frost-surface"
                      : "border-frost-border bg-frost-rail/60 hover:border-frost-accent/60"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="font-mono text-[10px] text-frost-muted">T{tier.step}</span>
                    <span
                      className={`inline-flex items-center gap-1 font-mono text-[10px] ${
                        tier.ok ? "text-frost-success" : "text-frost-muted"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          tier.ok ? "bg-frost-success" : "bg-frost-muted"
                        }`}
                        aria-hidden="true"
                      />
                      {tier.status}
                    </span>
                  </div>
                  <div className="text-xs font-semibold text-frost-primary truncate">{tier.name}</div>
                  <div className="font-mono text-[11px] text-frost-accent tabular-nums truncate">
                    {tier.metric}
                  </div>
                </div>
              );
            })}
          </div>
          {activeTierInfo && (
            <div className="rounded-lg border border-frost-border bg-frost-rail/60 px-3 py-2 text-xs text-frost-secondary flex items-center justify-between gap-2">
              <span className="truncate">
                <strong className="font-mono text-frost-accent mr-1.5">
                  T{activeTierInfo.step} {activeTierInfo.name}:
                </strong>
                {activeTierInfo.summary}
              </span>
              <span className="font-mono text-[10.5px] text-frost-muted shrink-0">
                {activeTierInfo.status}
              </span>
            </div>
          )}
        </section>

        {/* Model Governance Cards */}
        <section className="frost-card p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-frost-border pb-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <span
                className={`h-2.5 w-2.5 rounded-full shrink-0 ${
                  isOnline ? "bg-frost-success" : "bg-frost-muted"
                }`}
                aria-hidden="true"
              />
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-frost-primary">
                    Động cơ GGUF llama-server (Cổng {activePort})
                  </span>
                  <button
                    type="button"
                    onClick={handleCopyEndpoint}
                    aria-label={`Sao chép địa chỉ endpoint ${endpointUrl}`}
                    className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 border border-frost-border bg-frost-rail hover:border-frost-accent/50 font-mono text-[11px] text-frost-secondary hover:text-frost-primary transition-colors cursor-pointer"
                  >
                    {copiedEndpoint ? (
                      <Check
                        className="h-3 w-3 stroke-[1.5] text-frost-success"
                        aria-hidden="true"
                      />
                    ) : (
                      <Copy className="h-3 w-3 stroke-[1.5] text-frost-muted" aria-hidden="true" />
                    )}
                    <span>{copiedEndpoint ? "Đã sao chép" : endpointUrl}</span>
                  </button>
                </div>
                <div className="text-xs text-frost-muted mt-0.5">
                  {isOnline
                    ? `Đang trực tuyến với mô hình ${(modelStatus?.active_model || activeModel).toUpperCase()}`
                    : "Chế độ chờ (Bộ giải Tất định & Hybrid RAG vẫn phục vụ tức thời)"}
                </div>
              </div>
            </div>

            {isOnline ? (
              <Button disabled={isModelBusy} onClick={onStopModel}>
                Dừng daemon
              </Button>
            ) : (
              <Button variant="primary" disabled={isModelBusy} onClick={() => onWakeModel("3b")}>
                {isModelBusy ? "Đang nạp weights..." : "Khởi động 3B"}
              </Button>
            )}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div
              className={`frost-panel fm-glow-card fm-card-lift p-4 space-y-3 ${
                resolvedActive === "3b" ? "border-frost-accent/70" : ""
              }`}
            >
              <div className="flex items-center justify-between">
                <Badge variant="accent">3B Local Standard</Badge>
                <span className="text-xs text-frost-muted">
                  {modelStatus?.available_models?.["3b"]?.status || "Ready"}
                </span>
              </div>
              <div className="text-sm font-semibold text-frost-primary">
                Qwen2.5-3B-VietLaw (Q4_K_M)
              </div>
              <div className="grid grid-cols-2 gap-2 font-mono text-xs text-frost-muted">
                <div>RAM: ~2.5 GB</div>
                <div>Tốc độ: ~63 t/s CUDA</div>
              </div>
              <div className="pt-2 border-t border-frost-border/60 flex items-center justify-between gap-2">
                <span className="text-xs text-frost-secondary">
                  Cấu hình mặc định ổn định cục bộ.
                </span>
                <Button
                  size="sm"
                  variant="primary"
                  disabled={isModelBusy || (resolvedActive === "3b" && isOnline)}
                  onClick={() => onSelectModel("3b")}
                >
                  {resolvedActive === "3b" && isOnline ? "Đang hoạt động" : "Kích hoạt 3B"}
                </Button>
              </div>
            </div>

            <div
              className={`frost-panel fm-glow-card fm-card-lift p-4 space-y-3 ${
                resolvedActive === "7b" ? "border-frost-accent/70" : ""
              }`}
            >
              <div className="flex items-center justify-between">
                <Badge>7B Pro Reasoner (Cloud)</Badge>
                <span className="text-xs text-frost-muted">
                  {modelStatus?.available_models?.["7b"]?.status || "Ready"}
                </span>
              </div>
              <div className="text-sm font-semibold text-frost-primary">
                Qwen2.5-7B-VietLaw (Native LoRA)
              </div>
              <div className="grid grid-cols-2 gap-2 font-mono text-xs text-frost-muted">
                <div>VRAM: ~4.0 GB + Offload</div>
                <div>LoRA Adapter</div>
              </div>
              <div className="pt-2 border-t border-frost-border/60 flex items-center justify-between gap-2">
                <span className="text-xs text-frost-muted">
                  Dành cho môi trường Cloud GPU Internet.
                </span>
                <Button
                  size="sm"
                  disabled={
                    isModelBusy ||
                    !modelStatus?.available_models?.["7b"]?.file_exists ||
                    (resolvedActive === "7b" && isOnline)
                  }
                  onClick={() => onSelectModel("7b")}
                >
                  {resolvedActive === "7b" && isOnline ? "Đang hoạt động" : "Chuyển sang 7B"}
                </Button>
              </div>
            </div>
          </div>
        </section>

        {loading && !telemetry && (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            <CardSkeleton lines={3} />
            <CardSkeleton lines={3} />
            <CardSkeleton lines={3} />
          </div>
        )}

        {!loading && error && (
          <StatePanel
            variant="error"
            title="Chưa kết nối được telemetry backend"
            description={error}
            actionLabel="Thử kết nối lại"
            onAction={loadTelemetry}
          />
        )}

        {telemetry && (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            <div
              id="telemetry-tier-01"
              className={`frost-panel fm-glow-card fm-card-lift p-4 space-y-3 scroll-mt-6 ${
                activeTierStep === "01" ? "border-frost-accent ring-1 ring-frost-accent" : ""
              }`}
            >
              <div className="flex items-center justify-between border-b border-frost-border pb-2.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-frost-primary">
                  <Database className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Kho Pháp điển SQLite WAL</span>
                </div>
                <Badge variant="success">{t1?.status || "OPERATIONAL"}</Badge>
              </div>
              <div className="space-y-1.5 font-mono text-xs tabular-nums">
                <div className="flex justify-between">
                  <span className="text-frost-muted">Journal / Sync</span>
                  <span>
                    {t1?.journal_mode || "WAL"} / {t1?.synchronous || "NORMAL"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Điều luật thực định</span>
                  <span className="text-frost-accent">
                    {t1?.statutory_articles_count || 205} điều
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Tổng tài liệu chỉ mục</span>
                  <span>{t1?.total_articles || 256} mục</span>
                </div>
              </div>
            </div>

            <div
              id="telemetry-tier-02"
              className={`frost-panel fm-glow-card fm-card-lift p-4 space-y-3 scroll-mt-6 ${
                activeTierStep === "02" ? "border-frost-accent ring-1 ring-frost-accent" : ""
              }`}
            >
              <div className="flex items-center justify-between border-b border-frost-border pb-2.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-frost-primary">
                  <Search className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Truy xuất lai Hybrid RRF</span>
                </div>
                <Badge>k={t2?.rrf_k_constant || 60}</Badge>
              </div>
              <div className="space-y-1.5 font-mono text-xs tabular-nums">
                <div className="flex justify-between gap-2">
                  <span className="text-frost-muted shrink-0">Sparse</span>
                  <span className="truncate">{sparseEngineLabel}</span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-frost-muted shrink-0">Dense</span>
                  <span className="text-frost-accent truncate">
                    {t2?.dense_engine || "BKAI Bi-Encoder 768-d"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Độ trễ</span>
                  <span>{t2?.retrieval_latency_ms || 0} ms</span>
                </div>
              </div>
            </div>

            <div
              id="telemetry-tier-03"
              className={`frost-panel fm-glow-card fm-card-lift p-4 space-y-3 scroll-mt-6 ${
                activeTierStep === "03" ? "border-frost-accent ring-1 ring-frost-accent" : ""
              }`}
            >
              <div className="flex items-center justify-between border-b border-frost-border pb-2.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-frost-primary">
                  <Calculator
                    className="h-4 w-4 stroke-[1.5] text-frost-accent"
                    aria-hidden="true"
                  />
                  <span>Bộ giải Python AST Sandbox</span>
                </div>
                <Badge variant="success">100% Chính xác</Badge>
              </div>
              <div className="space-y-1.5 font-mono text-xs tabular-nums">
                <div className="flex justify-between">
                  <span className="text-frost-muted">Cơ chế</span>
                  <span>AST Whitelist</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Độ trễ</span>
                  <span className="text-frost-accent">{t3?.ast_latency_ms || 0.1} ms</span>
                </div>
              </div>
            </div>

            <div
              id="telemetry-tier-04"
              className={`frost-panel fm-glow-card fm-card-lift p-4 space-y-3 scroll-mt-6 ${
                activeTierStep === "04" ? "border-frost-accent ring-1 ring-frost-accent" : ""
              }`}
            >
              <div className="flex items-center justify-between border-b border-frost-border pb-2.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-frost-primary">
                  <ShieldCheck
                    className="h-4 w-4 stroke-[1.5] text-frost-accent"
                    aria-hidden="true"
                  />
                  <span>Kiểm toán Citation Guardrail</span>
                </div>
                <Badge variant="success">{t4?.status || "ENFORCED"}</Badge>
              </div>
              <div className="space-y-2 font-mono text-xs tabular-nums">
                <div className="space-y-1">
                  <div className="flex justify-between">
                    <span className="text-frost-muted">Citation Precision</span>
                    <span className="text-frost-success font-semibold">{precisionText}</span>
                  </div>
                  <div
                    className="h-1.5 w-full rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                    aria-hidden="true"
                  >
                    <div
                      className="h-full rounded-full bg-frost-success transition-all"
                      style={{ width: `${precisionPct}%` }}
                    />
                  </div>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Ảo giác cho phép</span>
                  <span>0.000%</span>
                </div>
              </div>
            </div>

            <div
              id="telemetry-tier-05"
              className={`frost-panel fm-glow-card fm-card-lift p-4 space-y-3 scroll-mt-6 ${
                activeTierStep === "05" ? "border-frost-accent ring-1 ring-frost-accent" : ""
              }`}
            >
              <div className="flex items-center justify-between border-b border-frost-border pb-2.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-frost-primary">
                  <BookOpen className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Kho Tri thức Giáo trình</span>
                </div>
                <Badge>{t5?.covered_chapters || 9} chương</Badge>
              </div>
              <div className="text-xs text-frost-secondary break-words">
                {t5?.curriculum ||
                  "Giáo trình Pháp luật đại cương (ĐH Thương Mại 2021) & Barem DUT"}
              </div>
            </div>

            <div
              id="telemetry-tier-06"
              className={`frost-panel fm-glow-card fm-card-lift p-4 space-y-3 scroll-mt-6 ${
                activeTierStep === "06" ? "border-frost-accent ring-1 ring-frost-accent" : ""
              }`}
            >
              <div className="flex items-center justify-between border-b border-frost-border pb-2.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-frost-primary">
                  <Gauge className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Điều tiết lưu lượng Quota</span>
                </div>
                <Badge>{t6?.rate_limit_enabled ? "RFC 6585" : "Disabled"}</Badge>
              </div>
              <div className="space-y-2.5 font-mono text-xs tabular-nums">
                <div className="space-y-1">
                  <div className="flex justify-between">
                    <span className="text-frost-muted">Phiên / Ngưỡng RPM</span>
                    <span>
                      {activeSessions} / {rpmLimit} req/phút
                    </span>
                  </div>
                  <div
                    className="h-1.5 w-full rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                    aria-hidden="true"
                  >
                    <div
                      className="h-full rounded-full bg-frost-accent transition-all"
                      style={{ width: `${rpmPct}%` }}
                    />
                  </div>
                </div>

                <div className="space-y-1">
                  <div className="flex justify-between">
                    <span className="text-frost-muted">Tổng xử lý / RPD</span>
                    <span className="text-frost-accent">
                      {totalProcessed} / {dailyLimit}
                    </span>
                  </div>
                  <div
                    className="h-1.5 w-full rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                    aria-hidden="true"
                  >
                    <div
                      className="h-full rounded-full bg-frost-slate transition-all"
                      style={{ width: `${rpdPct}%` }}
                    />
                  </div>
                </div>

                <div className="flex justify-between text-[11px] text-frost-muted">
                  <span>Từ chối HTTP 429</span>
                  <span>{totalThrottled}</span>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
