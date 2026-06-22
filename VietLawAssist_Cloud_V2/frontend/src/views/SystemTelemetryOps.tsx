import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Check,
  Cloud,
  Copy,
  Database,
  Download,
  Gauge,
  MessageSquarePlus,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { apiClient } from "@/api/client";
import type { HealthReadyResponse, ModelStatusResponse } from "@/api/types";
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
  onWakeModel,
  onRefreshModelStatus,
}: SystemTelemetryOpsProps) {
  const [telemetry, setTelemetry] = useState<any>(null);
  const [readyInfo, setReadyInfo] = useState<HealthReadyResponse | null>(null);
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
      const [telData, readyData] = await Promise.all([
        apiClient.getTelemetry(),
        apiClient.getHealthReady(),
      ]);
      setTelemetry(telData);
      setReadyInfo(readyData);
      setLastUpdated(new Date().toLocaleTimeString("vi-VN"));
      onRefreshModelStatus();
    } catch (err: any) {
      setError(err?.message || "Không thể kết nối tới dịch vụ telemetry FastAPI V2.");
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
      health_ready: readyInfo,
      model_status: modelStatus,
      telemetry,
    };
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `vietlaw_cloud_v2_telemetry_${Date.now()}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const isVllmReady = Boolean(telemetry?.vllm_ready ?? readyInfo?.cloud_llm?.ready);
  const sha = String(telemetry?.corpus_sha256 || readyInfo?.corpus_db?.corpus_sha256 || "");
  const dbInfo = telemetry?.database || {};
  const fb = telemetry?.feedback_summary || { total: 0, positive: 0, negative: 0 };

  const endpointUrl = String(
    telemetry?.vllm_endpoint || modelStatus?.endpoint || "http://127.0.0.1:8000/v1"
  );
  const resolvedModelName = String(
    telemetry?.vllm_model || modelStatus?.active_model || activeModel || "cloud-v2"
  );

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

  const rawLlmPct = clampPercent(Number(telemetry?.raw_llm_rate ?? 1) * 100);
  const abstainPct = clampPercent(Number(telemetry?.abstain_rate ?? 0) * 100);
  const ttftP50 = Number(telemetry?.ttft_p50_ms ?? 0);
  const fbTotal = Number(fb.total ?? 0);
  const fbPosPct = fbTotal > 0 ? clampPercent((Number(fb.positive ?? 0) / fbTotal) * 100) : 0;

  const pipelineTiers = [
    {
      step: "01",
      name: "SQLite RO",
      status: readyInfo?.corpus_db?.ok ? "IMMUTABLE" : loading ? "SYNC" : "CHECK",
      ok: Boolean(readyInfo?.corpus_db?.ok ?? telemetry),
      metric: `${dbInfo.articles_count ?? 250} điều`,
      summary: `Kho pháp điển bất biến SQLite RO (vietlaw_v2.db): ${dbInfo.articles_count ?? 250} điều luật thực định, sessions ${dbInfo.sessions_journal_mode || "wal"}.`,
    },
    {
      step: "02",
      name: "RAG V2",
      status: telemetry?.neural_models_loaded ? "BGE-M3" : "FTS5",
      ok: Boolean(telemetry),
      metric: `${dbInfo.textbook_chunks_count ?? 71} mục GT`,
      summary: `Truy xuất lai SQLite FTS5 + ${telemetry?.neural_models_loaded ? "BAAI/bge-m3 + bge-reranker-v2-m3" : "FTS5 Fast Mode"} (${dbInfo.textbook_chunks_count ?? 71} mục giáo trình).`,
    },
    {
      step: "03",
      name: "Symbolic Anchor",
      status: "FRACTION",
      ok: Boolean(telemetry),
      metric: "8 chế độ",
      summary: "Bộ giải toán tất định Fraction + Hamilton (8 chế độ Barem, sai số 0 VNĐ) neo trước khi gọi LLM.",
    },
    {
      step: "04",
      name: "Cloud LLM",
      status: isVllmReady ? "ONLINE" : "STANDBY",
      ok: isVllmReady,
      metric: `${ttftP50} ms P50`,
      summary: `Endpoint ${endpointUrl} (${resolvedModelName}): ${isVllmReady ? "Online" : "Standby"}, TTFT P50 ${ttftP50} ms.`,
    },
    {
      step: "05",
      name: "Abstain Gate",
      status: "ENFORCED",
      ok: Boolean(telemetry),
      metric: `${abstainPct}% abstain`,
      summary: `Kiểm toán trích dẫn & ngưỡng từ chối khi thiếu căn cứ (tỷ lệ abstain ${(Number(telemetry?.abstain_rate ?? 0) * 100).toFixed(1)}%).`,
    },
    {
      step: "06",
      name: "Data Flywheel",
      status: readyInfo?.sessions_db?.ok ? "WAL" : "READY",
      ok: Boolean(readyInfo?.sessions_db?.ok ?? telemetry),
      metric: `${fbTotal} phản hồi`,
      summary: `Kho phản hồi /api/v1/feedback trên sessions.db (${fbTotal} lượt: ${fb.positive} hữu ích, ${fb.negative} báo lỗi).`,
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
                QUẢN TRỊ HỆ THỐNG &amp; CLOUD V2 TELEMETRY
              </div>
              <h2 className="text-lg font-semibold text-frost-primary">
                Giám sát Cloud V2 &amp; Telemetry
              </h2>
              <p className="text-xs text-frost-secondary mt-0.5">
                Theo dõi Cloud vLLM / llama-server, corpus_sha256, /health/ready, raw_llm_rate và ttft_p50_ms.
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
              <Button disabled={loading} onClick={loadTelemetry} aria-label="Làm mới số liệu telemetry">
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

        {/* 6-Tier Cloud V2 Architecture Pipeline Strip */}
        <section
          aria-label="Chuỗi kiến trúc 6 tầng Cloud V2"
          className="frost-card p-4 space-y-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-frost-primary">
              Trạng thái chuỗi kiến trúc 6 tầng Cloud V2
            </span>
            <Badge variant={readyInfo?.ready ? "success" : "muted"}>
              {readyInfo?.ready ? "HỆ THỐNG SẴN SÀNG" : error ? "Mất kết nối" : "Đang đồng bộ"}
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

        {/* Cloud Inference Endpoint Card */}
        <section className="frost-card p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-frost-border pb-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <span
                className={`h-2.5 w-2.5 rounded-full shrink-0 ${
                  isVllmReady ? "bg-frost-success" : "bg-frost-warning"
                }`}
                aria-hidden="true"
              />
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-frost-primary">
                    Cloud LLM Endpoint (vLLM / llama-server OpenAI-Compatible)
                  </span>
                  <button
                    type="button"
                    onClick={handleCopyEndpoint}
                    aria-label={`Sao chép địa chỉ endpoint ${endpointUrl}`}
                    className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 border border-frost-border bg-frost-rail hover:border-frost-accent/50 font-mono text-[11px] text-frost-secondary hover:text-frost-primary transition-colors cursor-pointer"
                  >
                    {copiedEndpoint ? (
                      <Check className="h-3 w-3 stroke-[1.5] text-frost-success" aria-hidden="true" />
                    ) : (
                      <Copy className="h-3 w-3 stroke-[1.5] text-frost-muted" aria-hidden="true" />
                    )}
                    <span>{copiedEndpoint ? "Đã sao chép" : endpointUrl}</span>
                  </button>
                </div>
                <div className="text-xs text-frost-muted font-mono break-all mt-0.5">
                  Model: {resolvedModelName}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <Badge variant={isVllmReady ? "success" : "warning"}>
                {isVllmReady ? "vLLM / Cloud Online" : "Cloud LLM Standby"}
              </Badge>
              <Button
                size="sm"
                disabled={isModelBusy}
                onClick={() => onWakeModel("cloud-v2")}
              >
                <Cloud className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                <span>Kiểm tra Endpoint</span>
              </Button>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs text-frost-secondary">
            <div
              id="telemetry-tier-03"
              className={`frost-panel fm-glow-card fm-card-lift p-3.5 space-y-1.5 scroll-mt-6 ${
                activeTierStep === "03" ? "border-frost-accent ring-1 ring-frost-accent" : ""
              }`}
            >
              <div className="font-semibold text-frost-primary">Chính sách Nhiệt độ (Contract V2)</div>
              <div className="font-mono text-[11px] text-frost-muted">
                7 chế độ giải đề: temperature = 0.05 | FREE_CHAT: temperature = 0.40
              </div>
            </div>
            <div className="frost-panel fm-glow-card fm-card-lift p-3.5 space-y-1.5">
              <div className="font-semibold text-frost-primary">Quản trị Vòng đời Cloud GPU</div>
              <div className="text-[11px] text-frost-muted">
                Backend FastAPI chạy stateless (`--workers 1`, `ThreadPoolExecutor max_workers=2`). Bật/tắt GPU Pod qua RunPod hoặc Kaggle Runbook.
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
                  <ShieldCheck className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>/health/ready &amp; Corpus SHA256</span>
                </div>
                <Badge variant={readyInfo?.ready ? "success" : "warning"}>
                  {readyInfo?.ready ? "READY" : "CHECK"}
                </Badge>
              </div>
              <div className="space-y-1.5 font-mono text-xs tabular-nums">
                <div className="flex justify-between gap-2">
                  <span className="text-frost-muted shrink-0">corpus_sha256</span>
                  <span className="text-frost-accent truncate" title={sha}>
                    {sha ? `${sha.slice(0, 16)}...` : "N/A"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">vietlaw_v2.db</span>
                  <span>mode={dbInfo.corpus_mode || "ro"}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">sessions.db</span>
                  <span>{dbInfo.sessions_journal_mode || "wal"}</span>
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
                  <Database className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Kho Pháp điển &amp; Giáo trình V2</span>
                </div>
                <Badge variant="success">IMMUTABLE RO</Badge>
              </div>
              <div className="space-y-1.5 font-mono text-xs tabular-nums">
                <div className="flex justify-between">
                  <span className="text-frost-muted">Điều luật</span>
                  <span className="text-frost-accent">{dbInfo.articles_count ?? 250} điều</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Trích đoạn giáo trình</span>
                  <span>{dbInfo.textbook_chunks_count ?? 71} mục</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Neural Models</span>
                  <span>{telemetry.neural_models_loaded ? "BGE-M3 Loaded" : "FTS5 Fast Mode"}</span>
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
                  <Gauge className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Hiệu năng Suy luận (SLA)</span>
                </div>
                <Badge variant="accent">SSE V2</Badge>
              </div>
              <div className="space-y-2.5 font-mono text-xs tabular-nums">
                <div className="space-y-1">
                  <div className="flex justify-between">
                    <span className="text-frost-muted">raw_llm_rate</span>
                    <span className="text-frost-accent">
                      {(Number(telemetry.raw_llm_rate ?? 1) * 100).toFixed(1)}%
                    </span>
                  </div>
                  <div
                    className="h-1.5 w-full rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                    aria-hidden="true"
                  >
                    <div
                      className="h-full rounded-full bg-frost-accent transition-all"
                      style={{ width: `${rawLlmPct}%` }}
                    />
                  </div>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">ttft_p50_ms</span>
                  <span>{ttftP50} ms</span>
                </div>
                <div className="space-y-1">
                  <div className="flex justify-between">
                    <span className="text-frost-muted">abstain_rate</span>
                    <span>{(Number(telemetry.abstain_rate ?? 0) * 100).toFixed(1)}%</span>
                  </div>
                  <div
                    className="h-1.5 w-full rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                    aria-hidden="true"
                  >
                    <div
                      className="h-full rounded-full bg-frost-warning transition-all"
                      style={{ width: `${abstainPct}%` }}
                    />
                  </div>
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
                  <Activity className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Lưu lượng Phiên bản V2</span>
                </div>
                <Badge>workers=1</Badge>
              </div>
              <div className="space-y-1.5 font-mono text-xs tabular-nums">
                <div className="flex justify-between">
                  <span className="text-frost-muted">Tổng Chat</span>
                  <span>{telemetry.total_chat_requests ?? 0}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Tổng Search</span>
                  <span>{telemetry.total_search_requests ?? 0}</span>
                </div>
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
                  <MessageSquarePlus className="h-4 w-4 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Data Flywheel (/api/v1/feedback)</span>
                </div>
                <Badge>{fbTotal} lượt</Badge>
              </div>
              <div className="space-y-2.5 font-mono text-xs tabular-nums">
                <div className="flex justify-between">
                  <span className="text-frost-muted">Hữu ích (+1)</span>
                  <span className="text-frost-success">{fb.positive}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-frost-muted">Báo lỗi (-1)</span>
                  <span className="text-frost-danger">{fb.negative}</span>
                </div>
                <div className="space-y-1">
                  <div className="flex justify-between text-[11px]">
                    <span className="text-frost-muted">Tỷ lệ hài lòng</span>
                    <span className="text-frost-success">{fbPosPct}%</span>
                  </div>
                  <div
                    className="h-1.5 w-full rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                    aria-hidden="true"
                  >
                    <div
                      className="h-full rounded-full bg-frost-success transition-all"
                      style={{ width: `${fbPosPct}%` }}
                    />
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
