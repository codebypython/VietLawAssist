import { useState } from "react";
import { Clipboard, Copy, Download, Printer } from "lucide-react";
import {
  answerClipboardHtml,
  answerPlainText,
  answerSnapshot,
  prepareAnswerExport,
  printAnswer,
  suggestedWordName,
} from "./answer-document";
import { useMarkdownReady } from "./LegalMarkdownRenderer";
import "./answer-document.css";

type Action = "text" | "html" | "print" | "word";

export function AnswerActions({ rootId, copyRootId, title, originalQuestion }: {
  rootId: string;
  copyRootId?: string;
  title: string;
  originalQuestion?: string;
}) {
  const ready = useMarkdownReady();
  const [working, setWorking] = useState<Action>();
  const [notice, setNotice] = useState("");

  async function run(action: Action) {
    setNotice("");
    setWorking(action);
    try {
      if (action === "text" || action === "html") {
        const targetId = copyRootId && document.getElementById(copyRootId) ? copyRootId : rootId;
        const snapshot = answerSnapshot(targetId);
        if (action === "text") {
          await navigator.clipboard.writeText(answerPlainText(snapshot));
          setNotice("Đã sao chép văn bản.");
        } else {
          await navigator.clipboard.write([new ClipboardItem({
            "text/plain": new Blob([answerPlainText(snapshot)], { type: "text/plain" }),
            "text/html": new Blob([answerClipboardHtml(snapshot)], { type: "text/html" }),
          })]);
          setNotice("Đã sao chép có định dạng.");
        }
      } else {
        const snapshot = answerSnapshot(rootId);
        const prepared = prepareAnswerExport(snapshot, title, originalQuestion);
        if (action === "print") {
          await printAnswer(prepared.snapshot, prepared.title);
          setNotice("Chọn Lưu dưới dạng PDF trong hộp thoại in.");
        } else {
          const { answerWordFile } = await import("./answer-word");
          const file = await answerWordFile(prepared.snapshot, prepared.title);
          const url = URL.createObjectURL(file);
          const download = document.createElement("a");
          download.href = url;
          download.download = suggestedWordName(title);
          download.click();
          setTimeout(() => URL.revokeObjectURL(url), 10_000);
          setNotice("Đã tạo tài liệu Word.");
        }
      }
    } catch {
      if (action === "html" || action === "text") {
        setNotice("Trình duyệt không cho phép sao chép. Bạn có thể chọn văn bản và dùng Ctrl+C.");
      } else {
        setNotice("Chưa xuất được tài liệu. Hãy thử lại.");
      }
    } finally {
      setWorking(undefined);
    }
  }

  return (
    <div className="answer-actions" data-no-export>
      <div className="answer-action-buttons" aria-label="Sao chép và xuất tài liệu">
        <button type="button" className="quiet" disabled={!ready || !!working} onClick={() => void run("text")}>
          <Copy aria-hidden="true" /> Sao chép văn bản
        </button>
        <button type="button" className="quiet" disabled={!ready || !!working} onClick={() => void run("html")}>
          <Clipboard aria-hidden="true" /> Sao chép có định dạng
        </button>
        <button type="button" className="quiet" disabled={!ready || !!working} onClick={() => void run("print")}>
          <Printer aria-hidden="true" /> In hoặc lưu PDF
        </button>
        <button type="button" className="quiet" disabled={!ready || !!working} onClick={() => void run("word")}>
          <Download aria-hidden="true" /> Tải Word
        </button>
      </div>
      <div className="sub" role="status">
        {!ready
          ? "Có thể sao chép và xuất tài liệu sau khi định dạng xong."
          : working === "word" ? "Đang tạo tài liệu Word…" : notice}
      </div>
    </div>
  );
}
