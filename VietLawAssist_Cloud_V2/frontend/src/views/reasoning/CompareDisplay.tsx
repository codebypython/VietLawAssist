import { AlertTriangle, Clock, Download, Scale, ShieldCheck, Sparkles, Zap } from "lucide-react";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import type { CompareResult, CompareSide } from "@/api/types";
import { promptFormatLabel, symbolicStatusLabel } from "@/lib/displayLabels";
import { modes } from "./constants";

function SideColumn({
  side,
  accent,
  icon,
}: {
  side: CompareSide;
  accent: "standard" | "pro" | "team" | "error";
  icon: JSX.Element;
}) {
  const borderClass =
    accent === "error"
      ? "border-rose-400/40 bg-rose-500/5"
      : accent === "pro"
        ? "border-emerald-400/40 bg-emerald-500/5"
        : accent === "team"
          ? "border-sky-400/40 bg-sky-500/5"
          : "border-white/15 bg-black/15";

  return (
    <div className={`flex flex-col rounded-xl border p-4 ${borderClass}`}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-2.5">
        <span className="inline-flex items-center gap-1.5 font-semibold text-sm">
          {icon}
          {side.model_label}
        </span>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {side.prompt_format && (
            <span className="rounded bg-white/10 px-2 py-0.5 text-[10px]">
              {promptFormatLabel(side.prompt_format)}
            </span>
          )}
          <span className="inline-flex items-center gap-1 rounded bg-white/10 px-2 py-0.5">
            <Clock size={11} /> {(side.latency_ms / 1000).toFixed(2)}s
          </span>
          <span className="inline-flex items-center gap-1 rounded bg-white/10 px-2 py-0.5">
            <ShieldCheck size={11} /> {side.verified_citations_count}/{side.total_citations_count} căn cứ
          </span>
          {side.symbolic_status && side.symbolic_status !== "NOT_APPLICABLE" && (
            <span className="rounded bg-white/10 px-2 py-0.5">{symbolicStatusLabel(side.symbolic_status)}</span>
          )}
        </div>
      </div>
      <div className="answer-body mt-3 text-sm">
        <LegalMarkdownRenderer content={side.answer || ""} />
      </div>
    </div>
  );
}

export default function CompareDisplay({ compare }: { compare: CompareResult }) {
  const sides =
    compare.results && compare.results.length >= 2
      ? compare.results
      : [compare.left_7b, compare.right_14b];

  const modeLabel = modes[compare.mode] || "Pháp luật đại cương";

  function exportMarkdownReport() {
    const lines = [
      `# Báo cáo So sánh ${sides.length} mô hình VietLawAssist`,
      `- **Câu hỏi:** ${compare.query}`,
      `- **Dạng bài nhận diện:** ${modeLabel}`,
      ``,
    ];
    sides.forEach((s, idx) => {
      lines.push(
        `## ${idx + 1}. ${s.model_label} (${(s.latency_ms / 1000).toFixed(2)}s · ${s.verified_citations_count}/${s.total_citations_count} căn cứ · ${promptFormatLabel(s.prompt_format)})`,
        s.answer || "",
        ``,
      );
    });
    const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `VietLaw-Compare-${sides.length}M-${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const gridClass = sides.length === 3 ? "grid gap-3 lg:grid-cols-3" : "grid gap-3 lg:grid-cols-2";

  return (
    <div className="mt-2 space-y-3" data-testid="ab-compare-display">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 bg-black/20 px-3 py-2 text-xs">
        <span className="inline-flex items-center gap-1.5 font-semibold">
          <Scale size={14} /> So sánh song song {sides.length} mô hình · Dạng bài: <strong>{modeLabel}</strong>
        </span>
        <button type="button" className="soft small" onClick={exportMarkdownReport}>
          <Download size={12} /> Xuất báo cáo so sánh (.md)
        </button>
      </div>
      <div className={gridClass}>
        {sides.map((side) => {
          const isErr = side.status === "error";
          const isPro = side.model_key === "vietlaw-14b";
          const isStd = side.model_key === "vietlaw-7b";
          const accent = isErr ? "error" : isPro ? "pro" : isStd ? "standard" : "team";
          const icon = isErr ? (
            <AlertTriangle size={14} />
          ) : isPro ? (
            <Sparkles size={14} />
          ) : (
            <Zap size={14} />
          );
          return <SideColumn key={side.model_key} side={side} accent={accent} icon={icon} />;
        })}
      </div>
    </div>
  );
}
