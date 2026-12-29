import { useState } from "react";
import { Download } from "lucide-react";
import handout from "../VietLaw-8-bai.html?raw";
import { DownloadConfirmDialog } from "@/components/DownloadConfirmDialog";

// The sheet is a fixed, authored resource. No account, question or API response
// enters the downloaded file. Keep it available if connectivity drops.
function downloadPractice() {
  const url = URL.createObjectURL(new Blob([handout], { type: "text/html;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "VietLaw-8-bai.html";
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export function PracticeDownload() {
  const [confirmOpen, setConfirmOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className="quiet practice-download"
        title="Phiếu HTML tương tác dùng ngoại tuyến, có gợi ý và liên kết nguồn luật"
        onClick={() => setConfirmOpen(true)}
      >
        <Download size={16} aria-hidden="true" />
        Tải 8 bài tự học
      </button>
      <DownloadConfirmDialog
        open={confirmOpen}
        onOpenChange={setConfirmOpen}
        title="Tải 8 bài tự học ngoại tuyến"
        fileName="VietLaw-8-bai.html"
        formatLabel="HTML tương tác (.html)"
        description="Gồm 8 bài tập Pháp luật Đại cương mẫu kèm gợi ý và liên kết điều luật dùng ngoại tuyến."
        scopeNote="Tệp tĩnh biên soạn sẵn, không chứa thông tin tài khoản hay lịch sử cá nhân."
        onConfirm={downloadPractice}
      />
    </>
  );
}
