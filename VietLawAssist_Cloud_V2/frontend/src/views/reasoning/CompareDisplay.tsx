import { Clock, Download, Scale, ShieldCheck, Sparkles, Zap } from "lucide-react";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import type { CompareResult, CompareSide } from "@/api/types";

function SideColumn({
  side,
  accent,
  icon,
}: {
  side: CompareSide;
  accent: "standard" | "pro";
  icon: JSX.Element;
}) {
  return (
    <div
      className={`flex flex-col rounded-xl border p-4 ${
        accent === "pro" ? "border-emerald-400/40 bg-emerald-500/5" : "border-white/15 bg-black/15"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-2.5">
        <span className="inline-flex items-center gap-1.5 font-semibold text-sm">
          {icon}
          {side.model_label}
        </span>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="inline-flex items-center gap-1 rounded bg-white/10 px-2 py-0.5">
            <Clock size={11} /> {(side.latency_ms / 1000).toFixed(2)}s
          </span>
          <span className="inline-flex items-center gap-1 rounded bg-white/10 px-2 py-0.5">
            <ShieldCheck size={11} /> {side.verified_citations_count}/{side.total_citations_count} căn cứ
          </span>
          {side.symbolic_status && side.symbolic_status !== "NOT_APPLICABLE" && (
            <span className="rounded bg-white/10 px-2 py-0.5">{side.symbolic_status}</span>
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
  function exportMarkdownReport() {
    const md = [
      `# Báo cáo So sánh VietLaw 7B vs VietLaw 14B`,
      `- **Câu hỏi:** ${compare.query}`,
      `- **Dạng bài nhận diện:** ${compare.mode}`,
      ``,
      `## 1. ${compare.left_7b.model_label} (${(compare.left_7b.latency_ms / 1000).toFixed(2)}s · ${compare.left_7b.verified_citations_count}/${compare.left_7b.total_citations_count} căn cứ)`,
      compare.left_7b.answer,
      ``,
      `## 2. ${compare.right_14b.model_label} (${(compare.right_14b.latency_ms / 1000).toFixed(2)}s · ${compare.right_14b.verified_citations_count}/${compare.right_14b.total_citations_count} căn cứ)`,
      compare.right_14b.answer,
    ].join("\n");
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `VietLaw-AB-Compare-${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <div className="mt-2 space-y-3" data-testid="ab-compare-display">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 bg-black/20 px-3 py-2 text-xs">
        <span className="inline-flex items-center gap-1.5 font-semibold">
          <Scale size={14} /> So sánh song song 2 mô hình · Dạng bài: <code>{compare.mode}</code>
        </span>
        <button type="button" className="soft small" onClick={exportMarkdownReport}>
          <Download size={12} /> Xuất báo cáo A/B (.md)
        </button>
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <SideColumn side={compare.left_7b} accent="standard" icon={<Zap size={14} />} />
        <SideColumn side={compare.right_14b} accent="pro" icon={<Sparkles size={14} />} />
      </div>
    </div>
  );
}
