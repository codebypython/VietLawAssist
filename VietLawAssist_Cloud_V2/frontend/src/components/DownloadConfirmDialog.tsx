import { Download, FileText } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

export interface DownloadConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title?: string;
  fileName: string;
  formatLabel: string;
  description: string;
  scopeNote?: string;
  busy?: boolean;
  onConfirm: () => void | Promise<void>;
}

export function DownloadConfirmDialog({
  open,
  onOpenChange,
  title = "Xác nhận tải xuống tệp",
  fileName,
  formatLabel,
  description,
  scopeNote,
  busy = false,
  onConfirm,
}: DownloadConfirmDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md space-y-4">
        <div className="space-y-1">
          <DialogTitle className="flex items-center gap-2 text-base font-semibold">
            <FileText size={17} /> {title}
          </DialogTitle>
          <DialogDescription className="text-xs">
            Kiểm tra thông tin tệp trước khi lưu về máy.
          </DialogDescription>
        </div>

        <div className="space-y-2 rounded-lg border border-[var(--line)] bg-[var(--rail)] p-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[var(--sub)]">Tên tệp dự kiến</span>
            <code className="rounded bg-white px-1.5 py-0.5 font-mono text-[11px] text-slate-900 border border-[var(--line)]">
              {fileName}
            </code>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-[var(--sub)]">Định dạng</span>
            <span className="font-semibold">{formatLabel}</span>
          </div>
          <div className="border-t border-[var(--line)] pt-2 text-[var(--ink)]">
            {description}
          </div>
          {scopeNote && (
            <p className="text-[11px] text-[var(--sub)]">{scopeNote}</p>
          )}
        </div>

        <div className="flex items-center justify-end gap-2">
          <button
            type="button"
            className="quiet small"
            disabled={busy}
            onClick={() => onOpenChange(false)}
          >
            Hủy
          </button>
          <button
            type="button"
            className="primary small inline-flex items-center gap-1.5"
            disabled={busy}
            onClick={() => {
              void Promise.resolve(onConfirm()).then(() => onOpenChange(false));
            }}
          >
            <Download size={13} />
            {busy ? "Đang chuẩn bị…" : "Xác nhận tải xuống"}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
