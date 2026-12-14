import type { Detail } from "@/api/account";
import { fresh, localId, publicTurn, titleFrom, type Session } from "./history";

export function fromServer(data: Detail): Session {
  const session = fresh();
  session.serverId = data.session_id;
  session.recordId = data.id;
  session.expiresAt = data.expires_at;
  session.title = data.title || titleFrom(data.turns[0].query);
  session.turns = data.turns.map((row) => {
    if (typeof row.query !== "string" || (row.answer != null && typeof row.answer !== "string"))
      throw Error("Bài đã lưu thiếu dữ liệu. Hãy kiểm tra lại.");
    const telemetry = row.telemetry || {};
    const incomplete =
      !row.answer?.trim() || ["truncated", "error", "empty"].includes(telemetry.outcome || "");
    return publicTurn({
      id: localId(),
      state: incomplete ? "failed" : "done",
      action: "auto",
      mode: row.mode || telemetry.mode || "AUTO",
      query: row.query,
      requestId: row.request_id,
      answer: row.answer,
      sessionId: data.session_id,
      notice: incomplete
        ? "Lượt cũ chưa có phản hồi hoàn chỉnh. Hãy kiểm tra trước khi gửi lại."
        : undefined,
      anchor: row.symbolic_proof,
      provenance: row.provenance,
      telemetry: {
        ...telemetry,
        as_of: row.as_of ?? telemetry.as_of,
        warnings: [
          ...new Set([
            ...(Array.isArray(row.warnings) ? row.warnings : []),
            ...(Array.isArray(telemetry.warnings) ? telemetry.warnings : []),
            ...(Array.isArray(row.provenance?.warnings) ? row.provenance.warnings : []),
          ]),
        ],
      },
    });
  });
  session.mode = session.turns[session.turns.length - 1].mode;
  return session;
}
