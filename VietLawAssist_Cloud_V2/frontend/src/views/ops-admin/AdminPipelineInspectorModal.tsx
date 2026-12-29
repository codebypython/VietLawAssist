import { useState } from "react";
import { Activity, CheckCircle2, AlertTriangle, SkipForward, XCircle, Play } from "lucide-react";
import {
  opsApi,
  type AdminDashboardData,
  type PipelineTraceResponse,
  type PipelineTraceStep,
} from "@/api/ops";
import { useOpsAuth } from "@/context/OpsAuthContext";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import { modelDisplayLabel } from "@/lib/displayLabels";
import {
  issueCategoryLabel,
  issueSeverityMeta,
  repairStageMeta,
  repairStatusMeta,
} from "@/lib/pipelineTraceFormat";

const ARCHETYPE_OPTIONS = [
  { value: "AUTO", label: "Tự động nhận diện" },
  { value: "TRUE_FALSE", label: "Nhận định Đúng / Sai" },
  { value: "QPPL_STRUCTURE", label: "Cơ cấu Quy phạm pháp luật" },
  { value: "VPPL_ELEMENTS", label: "Cấu thành Vi phạm pháp luật" },
  { value: "CRIMINAL_AGE", label: "Tuổi chịu TNHS (Hình sự)" },
  { value: "CIVIL_INHERIT", label: "Chia di sản thừa kế" },
  { value: "FREE_CHAT", label: "Hỏi đáp tự do" },
];

function StepStatusBadge({ status }: { status: PipelineTraceStep["status"] }) {
  if (status === "ok") {
    return (
      <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#14532D] text-white border-0">
        <CheckCircle2 size={11} /> Đạt
      </span>
    );
  }
  if (status === "warning") {
    return (
      <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#92400E] text-white border-0">
        <AlertTriangle size={11} /> Lưu ý
      </span>
    );
  }
  if (status === "error") {
    return (
      <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#7F1D1D] text-white border-0">
        <XCircle size={11} /> Lỗi
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#1F2937] text-white border-0">
      <SkipForward size={11} /> Bỏ qua
    </span>
  );
}

export function AdminPipelineInspectorModal({
  open,
  onOpenChange,
  dashboard,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  dashboard: AdminDashboardData | null;
}) {
  const { opsState, refreshOps } = useOpsAuth();
  const [query, setQuery] = useState(
    "Nhận định sau đây Đúng hay Sai? Giải thích: 'Mọi hành vi trái pháp luật đều là vi phạm pháp luật.'",
  );
  const [archetypeMode, setArchetypeMode] = useState("AUTO");
  const [selectedKeys, setSelectedKeys] = useState<string[]>(["vietlaw-7b", "vietlaw-14b"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [trace, setTrace] = useState<PipelineTraceResponse | null>(null);

  const modelChoices = [
    { id: "vietlaw-7b", label: modelDisplayLabel("vietlaw-7b") },
    { id: "vietlaw-14b", label: modelDisplayLabel("vietlaw-14b") },
    ...(dashboard?.custom_models ?? [])
      .filter((m) => m.enabled)
      .map((m) => ({ id: m.id, label: modelDisplayLabel(m.id, m.label) })),
  ];

  const isBreakGlass = Boolean(dashboard?.actor?.is_break_glass);
  const estimatedCost = isBreakGlass
    ? 0
    : selectedKeys.length >= 2
      ? Number(dashboard?.config?.pro_ab_cost ?? 3)
      : selectedKeys[0] === "vietlaw-14b"
        ? Number(dashboard?.config?.pro_14b_cost ?? 1)
        : 1;

  function toggleModel(id: string) {
    setSelectedKeys((prev) => {
      if (prev.includes(id)) {
        return prev.length <= 1 ? prev : prev.filter((k) => k !== id);
      }
      if (prev.length >= 4) return prev;
      return [...prev, id];
    });
  }

  async function runTrace() {
    if (!query.trim() || selectedKeys.length === 0) return;
    setBusy(true);
    setError("");
    try {
      const res = await opsApi.runPipelineTrace({
        query: query.trim(),
        archetype_mode: archetypeMode,
        model_keys: selectedKeys,
      });
      setTrace(res);
      refreshOps();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể chạy kiểm tra luồng.");
    } finally {
      setBusy(false);
    }
  }

  const colCount = trace?.results.length ?? 1;
  const gridColsClass =
    colCount === 1
      ? "grid-cols-1"
      : colCount === 2
        ? "grid-cols-1 md:grid-cols-2"
        : colCount === 3
          ? "grid-cols-1 md:grid-cols-3"
          : "grid-cols-1 md:grid-cols-2 xl:grid-cols-4";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-[96vw] w-[1400px] h-[90vh] flex flex-col p-5">
        <div className="pr-10 space-y-1 shrink-0">
          <DialogTitle className="flex items-center gap-2 text-base font-semibold">
            <Activity size={18} /> Kiểm tra luồng xử lý từng bước (Đơn &amp; So sánh 2–4 mô hình)
          </DialogTitle>
          <DialogDescription className="text-xs">
            Theo dõi chi tiết 7 bước từ đọc đề, truy xuất RAG, bộ giải tất định, sinh LLM đến hậu kiểm trích dẫn.
          </DialogDescription>
        </div>

        {/* Input & Model Controls */}
        <div className="mt-3 shrink-0 space-y-3 rounded-xl border border-[var(--line)] bg-[var(--rail)] p-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold">Chọn mô hình ({selectedKeys.length}/4):</span>
              {modelChoices.map((m) => {
                const active = selectedKeys.includes(m.id);
                return (
                  <button
                    key={m.id}
                    type="button"
                    disabled={busy}
                    className={active ? "primary small" : "soft small"}
                    onClick={() => toggleModel(m.id)}
                  >
                    {m.label}
                  </button>
                );
              })}
            </div>
            <div className="flex items-center gap-2">
              <select
                aria-label="Dạng đề kiểm tra"
                className="field w-auto"
                value={archetypeMode}
                disabled={busy}
                onChange={(e) => setArchetypeMode(e.target.value)}
              >
                {ARCHETYPE_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
              <span className="rounded border border-[var(--line)] bg-[var(--paper)] text-[var(--ink)] px-2 py-1 font-medium">
                {isBreakGlass
                  ? "Tài khoản gốc (0 lượt)"
                  : `Phí: ${estimatedCost} lượt · Số dư: ${opsState?.user?.credits ?? "—"} lượt`}
              </span>
            </div>
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
            <textarea
              aria-label="Câu hỏi kiểm tra luồng"
              rows={2}
              className="field flex-1"
              placeholder="Nhập câu hỏi hoặc bài tập pháp luật cần kiểm tra luồng..."
              value={query}
              disabled={busy}
              onChange={(e) => setQuery(e.target.value)}
            />
            <button
              type="button"
              className="primary shrink-0 inline-flex items-center gap-1.5"
              disabled={busy || !query.trim() || selectedKeys.length === 0}
              onClick={() => void runTrace()}
            >
              <Play size={14} />
              {busy ? "Đang chạy kiểm tra…" : "Chạy kiểm tra luồng"}
            </button>
          </div>
          {error && (
            <p className="caution text-xs" role="alert">
              {error}
            </p>
          )}
        </div>

        {/* Shared Scrollable Area: Final Answers (Top) + 7-Step Execution Trace (Bottom) */}
        <div className="mt-3 flex-1 overflow-y-auto space-y-5 pr-1">
          {!trace ? (
            <div className="rounded-xl border border-[var(--line)] bg-[var(--rail)] p-6 text-center text-xs text-[var(--sub)]">
              Chọn 1 mô hình (chạy đơn) hoặc 2–4 mô hình (chạy so sánh song song), nhập câu hỏi và bấm{" "}
              <strong>Chạy kiểm tra luồng</strong> để xem kết quả và nhật ký từng bước.
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="inline-flex items-center gap-1.5 font-semibold">
                  Dạng đề nhận diện:{" "}
                  <span className="rounded bg-[#1B2A4A] px-2 py-0.5 text-[11px] font-semibold text-white border-0">
                    {trace.mode}
                  </span>{" "}
                  · Số nhánh: {trace.results.length}
                </span>
                <span>
                  Đã trừ: <strong>{trace.credits_charged} lượt</strong>
                  {trace.credits_remaining !== null && ` · Còn lại: ${trace.credits_remaining} lượt`}
                </span>
              </div>

              {/* Top: Final Outputs */}
              <div className="space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--sub)]">
                  Kết quả đầu ra cuối cùng
                </h3>
                <div className={`grid gap-3 ${gridColsClass}`}>
                  {trace.results.map((branch) => (
                    <div
                      key={branch.model_key}
                      className="rounded-xl border border-[#111111] bg-[var(--paper)] text-[var(--ink)] p-3.5 space-y-2 text-xs"
                    >
                      <div className="flex items-center justify-between gap-2 border-b border-[#111111] pb-2">
                        <span className="font-semibold text-sm">{branch.model_label}</span>
                        <span className="rounded bg-[#1F2937] px-2 py-0.5 text-[10px] font-semibold text-white border-0">
                          {branch.total_ms} ms
                        </span>
                      </div>
                      <div className="prose prose-sm max-w-none text-xs">
                        <LegalMarkdownRenderer content={branch.answer} />
                      </div>
                      {branch.citations.length > 0 && (
                        <div className="flex flex-wrap gap-1 border-t border-[#111111] pt-2">
                          {branch.citations.map((c, idx) => (
                            <span
                              key={idx}
                              className={`rounded px-1.5 py-0.5 text-[10px] font-semibold border-0 text-white ${
                                c.verified ? "bg-[#14532D]" : "bg-[#1F2937]"
                              }`}
                            >
                              {c.label}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              {/* Bottom: Step 1 -> Step 7 Aligned Columns */}
              <div className="space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--sub)]">
                  Nhật ký thực thi từng bước (Bước 1 → Bước 7)
                </h3>
                <div className={`grid gap-3 ${gridColsClass}`}>
                  {trace.results.map((branch) => (
                    <div
                      key={branch.model_key}
                      className="rounded-xl border border-[#111111] bg-[var(--rail)] p-3 space-y-2 text-xs"
                    >
                      <div className="font-semibold border-b border-[#111111] pb-1.5">
                        {branch.model_label}
                      </div>
                      {branch.steps.map((st) => (
                        <div
                          key={st.id}
                          className="rounded-lg border border-[#111111] bg-[var(--paper)] text-[var(--ink)] p-2.5 space-y-2"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold">{st.title_vi}</span>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <span className="sub">{st.latency_ms} ms</span>
                              <StepStatusBadge status={st.status} />
                            </div>
                          </div>
                          <div className="space-y-1 text-[11px] leading-relaxed">
                            <div className="flex items-start gap-1.5">
                              <span className="mt-0.5 shrink-0 rounded bg-[#1B2A4A] px-1.5 py-0.5 text-[10px] font-semibold text-white border-0">
                                Đầu vào
                              </span>
                              <span>{st.input_vi || st.summary_vi}</span>
                            </div>
                            <div className="flex items-start gap-1.5">
                              <span className="mt-0.5 shrink-0 rounded bg-[#3B0764] px-1.5 py-0.5 text-[10px] font-semibold text-white border-0">
                                Xử lý
                              </span>
                              <span>{st.process_vi || "—"}</span>
                            </div>
                            <div className="flex items-start gap-1.5">
                              <span className="mt-0.5 shrink-0 rounded bg-[#14532D] px-1.5 py-0.5 text-[10px] font-semibold text-white border-0">
                                Đầu ra
                              </span>
                              <span>{st.output_vi || st.summary_vi}</span>
                            </div>
                          </div>

                          {Array.isArray(st.detected_issues) && st.detected_issues.length > 0 && (
                            <div className="space-y-1.5 rounded-md border border-[#111111] bg-[var(--rail)] p-2 text-[11px] text-[var(--ink)]">
                              <div className="font-semibold">
                                Lỗi / cảnh báo phát hiện ({st.detected_issues.length})
                              </div>
                              {st.detected_issues.map((issue, idx) => {
                                const sev = issueSeverityMeta(issue.severity);
                                return (
                                  <div key={idx} className="space-y-1 border-t border-[#111111] pt-1.5 first:border-t-0 first:pt-0">
                                    <div className="flex flex-wrap items-center gap-1.5">
                                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${sev.badgeClass}`}>
                                        {sev.label}
                                      </span>
                                      <span className="rounded bg-[#1F2937] px-1.5 py-0.5 text-[10px] font-semibold text-white border-0">
                                        {issueCategoryLabel(issue.category)}
                                      </span>
                                      <span className="font-semibold">{issue.title_vi}</span>
                                    </div>
                                    <p className="opacity-90">{issue.detail_vi}</p>
                                    {issue.evidence_snippet && (
                                      <pre className="overflow-x-auto rounded border border-[#111111] bg-[var(--paper)] p-1.5 font-mono text-[10px] text-[var(--ink)] whitespace-pre-wrap">
                                        {issue.evidence_snippet}
                                      </pre>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}

                          {Array.isArray(st.repair_actions) && st.repair_actions.length > 0 && (
                            <div className="space-y-1.5 rounded-md border border-[#111111] bg-[var(--rail)] p-2 text-[11px] text-[var(--ink)]">
                              <div className="font-semibold">
                                Quá trình thực hiện sửa ({st.repair_actions.length} bước)
                              </div>
                              {st.repair_actions.map((act, idx) => {
                                const stg = repairStageMeta(act.stage);
                                const rstat = repairStatusMeta(act.status);
                                return (
                                  <div key={idx} className="space-y-1 border-t border-[#111111] pt-1.5 first:border-t-0 first:pt-0">
                                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                                      <div className="flex flex-wrap items-center gap-1.5">
                                        <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${stg.badgeClass}`}>
                                          {stg.label}
                                        </span>
                                        <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${rstat.badgeClass}`}>
                                          {rstat.label}
                                        </span>
                                        <span className="font-semibold">{act.title_vi}</span>
                                      </div>
                                      <span className="sub">{act.latency_ms} ms</span>
                                    </div>
                                    <p className="opacity-90">{act.detail_vi}</p>
                                    {act.prompt_instruction && (
                                      <div className="rounded border border-[#111111] bg-[var(--paper)] p-1.5 text-[10px] text-[var(--ink)]">
                                        <span className="font-semibold">Chỉ dẫn sửa: </span>
                                        {act.prompt_instruction}
                                      </div>
                                    )}
                                    {Array.isArray(act.items_affected) && act.items_affected.length > 0 && (
                                      <ul className="list-disc pl-4 text-[10px] opacity-90">
                                        {act.items_affected.map((item, j) => (
                                          <li key={j}>{item}</li>
                                        ))}
                                      </ul>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}

                          {st.post_check && (
                            <div className="space-y-1 rounded-md border border-[#111111] bg-[var(--rail)] p-2 text-[11px] text-[var(--ink)]">
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <span className="font-semibold">Tái kiểm tra sau sửa</span>
                                <span
                                  className={`rounded px-1.5 py-0.5 text-[10px] font-semibold text-white border-0 ${
                                    st.post_check.remaining_count === 0 ? "bg-[#14532D]" : "bg-[#7F1D1D]"
                                  }`}
                                >
                                  {st.post_check.remaining_count === 0
                                    ? `Đã sạch (0 còn lại)`
                                    : `Còn ${st.post_check.remaining_count} lỗi`}
                                </span>
                              </div>
                              <p className="opacity-90">{st.post_check.summary_vi}</p>
                              {st.post_check.remaining_issues.length > 0 && (
                                <ul className="list-disc pl-4 text-[10px] opacity-90">
                                  {st.post_check.remaining_issues.map((ri, idx) => (
                                    <li key={idx}>
                                      <strong>{ri.title_vi}</strong>: {ri.detail_vi}
                                    </li>
                                  ))}
                                </ul>
                              )}
                            </div>
                          )}

                          {st.before_after && (
                            <details className="text-[11px]">
                              <summary className="cursor-pointer font-semibold text-[var(--ink)]">
                                So sánh Bản nháp trước sửa ({st.before_after.before_chars} ký tự) vs Bản sau khi sửa ({st.before_after.after_chars} ký tự)
                              </summary>
                              <div className="mt-1.5 grid grid-cols-1 gap-2 lg:grid-cols-2">
                                <div>
                                  <div className="mb-0.5 inline-block rounded bg-[#7F1D1D] px-1.5 py-0.5 text-[10px] font-semibold text-white border-0">
                                    Trước khi sửa ({st.before_after.before_chars} ký tự)
                                  </div>
                                  <pre className="max-h-48 overflow-auto rounded border border-[#111111] bg-[var(--rail)] p-2 font-mono text-[10px] text-[var(--ink)] whitespace-pre-wrap">
                                    {st.before_after.before_text}
                                  </pre>
                                </div>
                                <div>
                                  <div className="mb-0.5 inline-block rounded bg-[#14532D] px-1.5 py-0.5 text-[10px] font-semibold text-white border-0">
                                    Sau khi sửa ({st.before_after.after_chars} ký tự)
                                  </div>
                                  <pre className="max-h-48 overflow-auto rounded border border-[#111111] bg-[var(--rail)] p-2 font-mono text-[10px] text-[var(--ink)] whitespace-pre-wrap">
                                    {st.before_after.after_text}
                                  </pre>
                                </div>
                              </div>
                            </details>
                          )}

                          <details className="text-[11px]">
                            <summary className="cursor-pointer font-semibold text-[var(--ink)]">
                              Xem dữ liệu chi tiết (Đầu vào / Đầu ra)
                            </summary>
                            <div className="mt-1.5 space-y-1.5">
                              <div>
                                <div className="mb-0.5 inline-block rounded bg-[#1B2A4A] px-1.5 py-0.5 text-[10px] font-semibold text-white border-0">
                                  Dữ liệu đầu vào
                                </div>
                                <pre className="max-h-40 overflow-auto rounded border border-[#111111] bg-[var(--rail)] p-2 font-mono text-[10px] text-[var(--ink)] whitespace-pre-wrap">
                                  {JSON.stringify(st.input_data ?? {}, null, 2)}
                                </pre>
                              </div>
                              <div>
                                <div className="mb-0.5 inline-block rounded bg-[#14532D] px-1.5 py-0.5 text-[10px] font-semibold text-white border-0">
                                  Dữ liệu đầu ra
                                </div>
                                <pre className="max-h-40 overflow-auto rounded border border-[#111111] bg-[var(--rail)] p-2 font-mono text-[10px] text-[var(--ink)] whitespace-pre-wrap">
                                  {JSON.stringify(st.output_data ?? st.details ?? {}, null, 2)}
                                </pre>
                              </div>
                            </div>
                          </details>
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
