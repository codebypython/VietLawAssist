import React, { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, Eraser, Sparkles, Square } from "lucide-react";
import { apiClient } from "@/api/client";
import { ARCHETYPE_MODE_OPTIONS } from "@/views/reasoning/constants";

const MAX_DROP_FILE_BYTES = 256 * 1024;

export interface QueryComposerProps {
  inputQuery: string;
  onChangeQuery: (val: string) => void;
  archetypeMode: string;
  onChangeArchetype: (val: string) => void;
  isStreaming: boolean;
  activeModel: string;
  onSubmit: () => void;
  onStopStream: () => void;
  centered?: boolean;
}

export function QueryComposer({
  inputQuery,
  onChangeQuery,
  archetypeMode,
  onChangeArchetype,
  isStreaming,
  activeModel,
  onSubmit,
  onStopStream,
  centered = false,
}: QueryComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const noteTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dragCounterRef = useRef<number>(0);

  const [ocrBusy, setOcrBusy] = useState(false);
  const [ocrNote, setOcrNote] = useState<string | null>(null);
  const [isFocused, setIsFocused] = useState(false);
  const [isDragging, setIsDragging] = useState(false);

  const showTransientNote = useCallback((msg: string) => {
    if (noteTimerRef.current) clearTimeout(noteTimerRef.current);
    setOcrNote(msg);
    noteTimerRef.current = setTimeout(() => {
      setOcrNote(null);
      noteTimerRef.current = null;
    }, 2400);
  }, []);

  useEffect(() => {
    return () => {
      if (noteTimerRef.current) clearTimeout(noteTimerRef.current);
    };
  }, []);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    const minHeight = centered ? 76 : 54;
    const nextHeight = Math.min(220, Math.max(minHeight, el.scrollHeight));
    el.style.height = `${nextHeight}px`;
  }, [inputQuery, centered]);

  const handleOcrNormalize = async () => {
    if (!inputQuery.trim() || ocrBusy) return;
    setOcrBusy(true);
    setOcrNote(null);
    try {
      const res = await apiClient.verifyPreprocess(inputQuery);
      if (res?.normalized_query) {
        onChangeQuery(res.normalized_query);
        showTransientNote(res.was_modified ? "Đã chuẩn hóa OCR" : "Văn bản đã chuẩn");
      }
    } catch (_e) {
      showTransientNote("Không thể gọi OCR");
    } finally {
      setOcrBusy(false);
    }
  };

  const handleDragEnter = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    dragCounterRef.current += 1;
    if (!isDragging) setIsDragging(true);
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (e.dataTransfer) {
      e.dataTransfer.dropEffect = "copy";
    }
  };

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    dragCounterRef.current = Math.max(0, dragCounterRef.current - 1);
    if (dragCounterRef.current === 0) {
      setIsDragging(false);
    }
  };

  const handleDropFile = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    dragCounterRef.current = 0;
    setIsDragging(false);
    const file = e.dataTransfer?.files?.[0];
    if (!file) return;
    const validExt = /\.(txt|md)$/i.test(file.name) || file.type.startsWith("text/");
    if (!validExt) {
      showTransientNote("Chỉ hỗ trợ tệp .txt hoặc .md");
      return;
    }
    if (file.size > MAX_DROP_FILE_BYTES) {
      showTransientNote("Tệp vượt quá giới hạn 256 KB");
      return;
    }
    try {
      const text = await file.text();
      onChangeQuery(text);
      showTransientNote("Đã nạp tệp đề thi");
      textareaRef.current?.focus();
    } catch (_err) {
      showTransientNote("Không thể đọc nội dung tệp");
    }
  };

  const handlePasteText = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pasted = e.clipboardData?.getData("text") || "";
    if (pasted.length >= 80) {
      showTransientNote("Đã dán đề bài — có thể bấm Chuẩn hóa OCR");
    }
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!isStreaming && inputQuery.trim()) {
          onSubmit();
        }
      }}
      className={centered ? "w-full" : "max-w-3xl mx-auto w-full"}
    >
      <div
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDropFile}
        className={`rounded-2xl border bg-frost-surface shadow-sm transition-colors p-3 space-y-2.5 fm-glow-card ${
          isDragging
            ? "border-frost-accent bg-frost-accent/5"
            : "border-frost-border focus-within:border-frost-accent/60"
        }`}
      >
        {/* Tactile 1-click Barem Mode Chips synced with 8-mode Cloud V2 archetypeMode */}
        <div
          className="flex items-center gap-1.5 overflow-x-auto pb-0.5"
          role="group"
          aria-label="Chọn nhanh dạng đề Barem"
        >
          {ARCHETYPE_MODE_OPTIONS.map((opt) => {
            const active = archetypeMode === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                aria-pressed={active}
                title={opt.label}
                onClick={() => onChangeArchetype(opt.value)}
                className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-medium border transition-colors active:scale-[0.98] cursor-pointer ${
                  active
                    ? "border-frost-accent bg-frost-accent/15 text-frost-accent"
                    : "border-frost-border bg-frost-rail text-frost-muted hover:text-frost-primary hover:border-frost-accent/40"
                }`}
              >
                {opt.shortLabel || opt.label}
              </button>
            );
          })}
        </div>

        <textarea
          id="workspace-composer-input"
          ref={textareaRef}
          aria-label="Nhập câu hỏi pháp luật hoặc bài tập tình huống"
          value={inputQuery}
          onChange={(e) => onChangeQuery(e.target.value)}
          onFocus={() => setIsFocused(true)}
          onBlur={() => setIsFocused(false)}
          onPaste={handlePasteText}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              if (!isStreaming && inputQuery.trim()) {
                onSubmit();
              }
            }
          }}
          rows={centered ? 3 : 2}
          placeholder={
            isDragging
              ? "Thả tệp .txt hoặc .md vào đây để nạp đề bài..."
              : isStreaming
              ? "Đang suy luận... Bạn vẫn có thể soạn sẵn câu hỏi tiếp theo tại đây"
              : "Hỏi lý thuyết, nhận định Đúng/Sai hoặc dán đề bài chia thừa kế, tình huống VPPL..."
          }
          className="w-full px-1.5 py-1 bg-transparent focus:outline-none text-[16px] sm:text-sm text-frost-primary placeholder:text-frost-muted resize-none leading-relaxed overflow-y-auto"
        />

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-frost-border/60">
          <div className="flex flex-wrap items-center gap-2 min-w-0 max-w-full">
            <label htmlFor="archetype-select" className="sr-only">
              Chế độ định tuyến dạng đề
            </label>
            <select
              id="archetype-select"
              value={archetypeMode}
              onChange={(e) => onChangeArchetype(e.target.value)}
              className="max-w-[230px] sm:max-w-[260px] truncate rounded-full px-2.5 py-1 bg-frost-rail border border-frost-border text-[11.5px] font-medium text-frost-secondary focus:border-frost-accent focus:outline-none cursor-pointer"
            >
              {ARCHETYPE_MODE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <button
              type="button"
              disabled={!inputQuery.trim() || ocrBusy}
              onClick={handleOcrNormalize}
              title="Sửa lỗi dính chữ 'đ' và mở rộng từ viết tắt pháp lý qua /api/v1/verify/preprocess"
              className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium border border-frost-border bg-frost-rail text-frost-secondary hover:border-frost-accent hover:text-frost-primary disabled:opacity-40 active:scale-[0.98] cursor-pointer transition-colors"
            >
              <Sparkles className="h-3 w-3 stroke-[1.5] text-frost-accent" aria-hidden="true" />
              <span>{ocrBusy ? "Đang sửa OCR..." : "Chuẩn hóa OCR"}</span>
            </button>

            {inputQuery.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  onChangeQuery("");
                  setOcrNote(null);
                  textareaRef.current?.focus();
                }}
                aria-label="Xóa nội dung ô nhập"
                className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium border border-frost-border bg-frost-surface text-frost-muted hover:text-frost-danger hover:border-frost-danger/40 active:scale-[0.98] cursor-pointer transition-colors"
              >
                <Eraser className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                <span>Xóa</span>
              </button>
            )}

            {ocrNote && (
              <span className="text-[11px] font-medium text-frost-accent">{ocrNote}</span>
            )}
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            {!inputQuery && !isFocused && (
              <span className="hidden sm:inline-flex items-center gap-1 text-[10.5px] text-frost-muted">
                <span>Nhấn</span>
                <kbd className="fm-kbd">/</kbd>
                <span>nhập nhanh</span>
              </span>
            )}
            <span className="hidden md:inline-flex items-center gap-1 text-[10.5px] text-frost-muted">
              <kbd className="fm-kbd">Enter</kbd>
              <span>gửi</span>
              <span aria-hidden="true">•</span>
              <kbd className="fm-kbd">Shift+Enter</kbd>
              <span>xuống dòng</span>
            </span>

            <span className="font-mono text-[10.5px] text-frost-muted tabular-nums truncate max-w-[240px]">
              {inputQuery.length} ký tự • 250 điều luật • {activeModel || "Cloud V2"}
            </span>

            {isStreaming ? (
              <button
                type="button"
                onClick={onStopStream}
                aria-label="Dừng stream câu trả lời"
                className="h-8 w-8 rounded-full bg-frost-elevated border border-frost-border text-frost-primary flex items-center justify-center hover:border-frost-accent active:scale-[0.98] cursor-pointer"
              >
                <Square className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
              </button>
            ) : (
              <button
                type="submit"
                disabled={!inputQuery.trim()}
                aria-label="Gửi câu hỏi và giải đề"
                className="h-8 w-8 rounded-full bg-frost-accent text-frost-surface flex items-center justify-center hover:opacity-90 disabled:opacity-35 disabled:cursor-not-allowed active:scale-[0.98] cursor-pointer transition-opacity"
              >
                <ArrowUp className="h-4 w-4 stroke-[2]" aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      </div>
    </form>
  );
}
