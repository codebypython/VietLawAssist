import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  Clock,
  Download,
  LayoutGrid,
  LoaderCircle,
  Scale,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";
import type { CompareProgress, CompareResult, CompareSide } from "@/api/types";
import { modeLabel, modelDisplayLabel, promptFormatLabel } from "@/lib/displayLabels";
import type { OpenSource } from "./CitationPanel";
import CompareStageModal, { type CompareStageCardItem } from "./CompareStageModal";
import SolutionReaderModal from "./SolutionReaderModal";

export default function CompareDisplay({
  compare,
  progress,
  autoOpen = false,
  originalQuestion,
}: {
  compare?: CompareResult;
  progress?: CompareProgress;
  autoOpen?: boolean;
  openSource?: OpenSource;
  originalQuestion?: string;
}) {
  const [stageOpen, setStageOpen] = useState(false);
  const [readerModelKey, setReaderModelKey] = useState<string | null>(null);
  const didAutoOpenRef = useRef(false);

  useEffect(() => {
    if (autoOpen && !didAutoOpenRef.current) {
      didAutoOpenRef.current = true;
      setStageOpen(true);
    }
  }, [autoOpen]);

  const query = compare?.query ?? progress?.query ?? originalQuestion ?? "";
  const mode = compare?.mode ?? progress?.mode ?? "AUTO";
  const modeText = modeLabel(mode);

  const items: CompareStageCardItem[] = useMemo(() => {
    if (compare) {
      const sides =
        compare.results && compare.results.length >= 2
          ? compare.results
          : [compare.left_7b, compare.right_14b];
      return sides.map((s) => ({
        stub: {
          model_key: s.model_key,
          model_label: s.model_label,
          prompt_format: s.prompt_format,
        },
        side: s,
      }));
    }
    if (progress) {
      return progress.branches.map((b) => ({
        stub: b,
        side: progress.sides[b.model_key],
      }));
    }
    return [];
  }, [compare, progress]);

  const completedSides = items
    .map((item) => item.side)
    .filter((s): s is CompareSide => Boolean(s));

  const selectedSide = completedSides.find((s) => s.model_key === readerModelKey) ?? null;

  function exportMarkdownReport() {
    if (!completedSides.length) return;
    const lines = [
      `# Báo cáo So sánh ${items.length} mô hình VietLawAssist`,
      `- **Câu hỏi:** ${query}`,
      `- **Dạng bài nhận diện:** ${modeText}`,
      ``,
    ];
    completedSides.forEach((s, idx) => {
      const displayName = modelDisplayLabel(s.model_key, s.model_label);
      lines.push(
        `## ${idx + 1}. ${displayName} (${(s.latency_ms / 1000).toFixed(2)}s · ${s.verified_citations_count}/${s.total_citations_count} căn cứ · ${promptFormatLabel(s.prompt_format)})`,
        s.answer || "",
        ``,
      );
    });
    const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `VietLaw-Compare-${items.length}M-${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const allDone = items.length > 0 && completedSides.length === items.length;

  return (
    <div className="compare-summary-card" data-testid="ab-compare-display">
      <div className="compare-summary-head">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-semibold text-sm">
            <Scale size={15} /> So sánh {items.length} mô hình
          </span>
          <span className="solution-mode-pill">{modeText}</span>
          {!allDone && (
            <span className="compare-tft-progress-pill">
              <LoaderCircle size={12} className="animate-spin" />
              Đã xong {completedSides.length}/{items.length}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            className="primary small"
            onClick={() => setStageOpen(true)}
          >
            <LayoutGrid size={14} /> Mở bảng so sánh kiểu thẻ ({items.length})
          </button>
          <button
            type="button"
            className="soft small"
            disabled={!completedSides.length}
            onClick={exportMarkdownReport}
          >
            <Download size={13} /> Xuất báo cáo (.md)
          </button>
        </div>
      </div>

      <div className="compare-summary-pills">
        {items.map(({ stub, side }) => {
          const isErr = side?.status === "error";
          const isPro = stub.model_key === "vietlaw-14b";
          return (
            <button
              key={stub.model_key}
              type="button"
              disabled={!side || isErr}
              className={"compare-model-pill" + (isErr ? " error" : side ? " ready" : " pending")}
              onClick={() => {
                if (side && !isErr) setReaderModelKey(stub.model_key);
              }}
              title={side && !isErr ? "Bấm để đọc toàn trang lời giải này" : undefined}
            >
              <span className="compare-model-pill-name">
                {isErr ? (
                  <AlertTriangle size={13} />
                ) : isPro ? (
                  <Sparkles size={13} />
                ) : (
                  <Zap size={13} />
                )}
                {modelDisplayLabel(stub.model_key, side?.model_label || stub.model_label)}
              </span>
              {side ? (
                <span className="compare-model-pill-stats">
                  <Clock size={11} /> {(side.latency_ms / 1000).toFixed(1)}s ·{" "}
                  <ShieldCheck size={11} /> {side.verified_citations_count}/{side.total_citations_count}
                  {!isErr && <ArrowUpRight size={12} />}
                </span>
              ) : (
                <span className="compare-model-pill-stats">
                  <LoaderCircle size={11} className="animate-spin" /> Đang xử lý…
                </span>
              )}
            </button>
          );
        })}
      </div>

      <CompareStageModal
        open={stageOpen}
        onClose={() => setStageOpen(false)}
        query={query}
        mode={mode}
        retrievalDone={compare ? true : Boolean(progress?.retrievalDone)}
        evidenceCount={progress?.evidenceCount}
        items={items}
        onSelectForReading={(key) => {
          setStageOpen(false);
          setReaderModelKey(key);
        }}
        onExportMarkdown={exportMarkdownReport}
      />

      {selectedSide && (
        <SolutionReaderModal
          open={Boolean(selectedSide)}
          onClose={() => setReaderModelKey(null)}
          onBackToCompare={() => {
            setReaderModelKey(null);
            setStageOpen(true);
          }}
          title={modelDisplayLabel(selectedSide.model_key, selectedSide.model_label)}
          mode={selectedSide.mode || mode}
          badge={`${(selectedSide.latency_ms / 1000).toFixed(2)}s · ${selectedSide.verified_citations_count}/${selectedSide.total_citations_count} căn cứ`}
          markdown={selectedSide.answer || ""}
          originalQuestion={query}
          exportTitle={`${modelDisplayLabel(selectedSide.model_key, selectedSide.model_label)} · ${query.slice(0, 80)}`}
          compareSwitchers={completedSides
            .filter((s) => s.status !== "error")
            .map((s) => ({
              key: s.model_key,
              label: modelDisplayLabel(s.model_key, s.model_label),
              active: s.model_key === selectedSide.model_key,
              onSelect: () => setReaderModelKey(s.model_key),
            }))}
        />
      )}
    </div>
  );
}
