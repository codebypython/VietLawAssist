import { useState } from "react";
import { hasProof, checkSession } from "@/api/session";

export function Recovery({
  id,
  known,
  recover,
  block,
}: {
  id: string;
  known?: number;
  recover: (turnId: number) => Promise<boolean>;
  block: (v: boolean) => void;
}) {
  const [text, set] = useState("");
  const [busy, wait] = useState(false);
  if (!hasProof(id)) return null;
  async function check() {
    wait(true);
    block(true);
    try {
      const r = await checkSession(id);
      if (
        r &&
        !r.pending &&
        (r.state === "interrupted" ||
          r.state === "missing" ||
          (r.state === "complete" &&
            Number.isInteger(r.last_turn_id) &&
            (r.last_turn_id ?? 0) <= (known ?? 0)))
      )
        block(false);
      if (r?.pending) set("Máy chủ vẫn đang xử lý. Hãy chờ trước khi gửi lại.");
      else if (r?.state === "interrupted")
        set("Máy chủ đã lưu câu hỏi nhưng lượt trả lời bị gián đoạn.");
      else if (r?.state === "missing") set("Máy chủ không còn phiên này. Bạn có thể mở bài mới.");
      else if (r?.state === "complete" && Number.isInteger(r.last_turn_id)) {
        if (r.last_turn_id && r.last_turn_id > (known ?? 0) && await recover(r.last_turn_id)) return;
        set(
          (r.last_turn_id ?? 0) > (known ?? 0)
            ? "Máy chủ đã lưu phản hồi mới. Gửi lại có thể tạo lượt trùng."
            : "Chưa thấy phản hồi mới trên máy chủ.",
        );
      } else set("Chưa xác nhận được trạng thái lượt.");
    } catch {
      block(true);
      set("Không đọc được trạng thái. Kiểm tra lịch sử trước khi gửi lại.");
    } finally {
      wait(false);
    }
  }
  return (
    <>
      <p>Kiểm tra trạng thái trước khi gửi tiếp.</p>
      <button className="quiet" disabled={busy} onClick={check}>
        {busy ? "Đang kiểm tra…" : "Kiểm tra lượt trên máy chủ"}
      </button>
      <p role="status">{text}</p>
      {document.getElementById("account-strip") && (
        <a href="/dashboard" className="underline">
          Xem bài đã lưu trong Tổng quan
        </a>
      )}
    </>
  );
}
