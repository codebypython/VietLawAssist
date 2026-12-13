import type { Turn } from "./history";
import type { ModelUse } from "../api/types";

const reasons = {
  unavailable: "Mô hình chưa sẵn sàng.",
  timeout: "Mô hình phản hồi quá thời gian cho phép.",
  incomplete: "Mô hình chưa hoàn tất lời giải.",
  empty: "Mô hình không trả về nội dung.",
  rejected: "Bản nháp của mô hình không qua kiểm tra.",
};

export function modelUse(info: ModelUse) {
  const code = info.model_fallback_reason;
  return {
    model_attempted: typeof info.model_attempted === "boolean" ? info.model_attempted : undefined,
    model_fallback: typeof info.model_fallback === "boolean" ? info.model_fallback : undefined,
    model_fallback_reason:
      typeof code === "string" && Object.prototype.hasOwnProperty.call(reasons, code)
        ? code
        : undefined,
  };
}

// A model may have been asked for a draft that was discarded. Attribute only the delivered text.
export function answerOrigin(turn: Turn): string | undefined {
  const m = turn.telemetry;
  const p = turn.provenance;
  if (
    turn.state !== "done" ||
    !turn.answer ||
    (m?.outcome && !["answer", "fallback"].includes(m.outcome))
  )
    return;
  const source = m?.answer_source || p?.answer_source;
  if (
    [
      "scope_abstain",
      "model_identity",
      "scope_greeting",
      "retrieval_abstain",
      "clarification",
      "unavailable",
    ].includes(source ?? "")
  )
    return;
  const unknown = "Chưa rõ nguồn lời giải";
  const fallback =
    m?.model_fallback === true || p?.model_fallback === true || m?.outcome === "fallback";
  const rules = source === "symbolic" || source === "evidence_rule";
  const conflict = m?.answer_source && p?.answer_source && m.answer_source !== p.answer_source;
  if (fallback) {
    const code = m?.model_fallback_reason ?? p?.model_fallback_reason;
    const note = code && Object.prototype.hasOwnProperty.call(reasons, code) ? reasons[code] : "";
    const label = rules && !conflict ? "Dự phòng từ bộ giải theo quy tắc" : "Lời giải dự phòng";
    return note ? label + ". " + note : label;
  }
  if (conflict) return unknown;
  if (rules) return "Bộ giải theo quy tắc";
  if (source === "evidence_only") return "Trích từ tài liệu";
  if (m?.raw_llm_used === false || m?.model_attempted === false || p?.model_attempted === false)
    return unknown;
  if (source === "llm") return "Mô hình soạn lời giải";
  if (source === "llm_repaired") return "Mô hình soạn và hiệu chỉnh lời giải";
  return unknown;
}
