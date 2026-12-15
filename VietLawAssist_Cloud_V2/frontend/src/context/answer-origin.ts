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

export function sourceMismatch(t: Turn) {
  const left = t.telemetry?.answer_source;
  const right = t.provenance?.answer_source;
  return Boolean(left && right && left !== right);
}

// A completed request may deliver a reading list without a solution.
export function evidenceOnly(t: Turn) {
  const outcome = t.telemetry?.outcome;
  return (
    t.state === "done" &&
    !!t.answer &&
    (!outcome || outcome === "answer" || outcome === "fallback") &&
    !sourceMismatch(t) &&
    (t.telemetry?.answer_source || t.provenance?.answer_source) === "evidence_only"
  );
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
  const unknown = "Chưa rõ nguồn lời giải";
  if (sourceMismatch(turn)) return unknown;
  if (source === "academic_rule")
    return p?.verified_parts?.textbook_ids?.length ? "Giải thích theo học liệu" : unknown;
  if (evidenceOnly(turn)) {
    const attached = [p?.statutory_hits, p?.expanded_evidence, p?.textbook_hits].some((hits) =>
      hits?.some((h) => h.title || h.article_number || h.content?.trim()),
    );
    return attached ? "Chỉ có căn cứ tham khảo" : "Chưa có lời giải";
  }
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
  const fallback =
    m?.model_fallback === true || p?.model_fallback === true || m?.outcome === "fallback";
  if (source === "mixed" && p?.exam) {
    return "Nguồn lời giải theo từng câu, ý." + (fallback ? " Có phần dùng lời giải dự phòng." : "");
  }
  const rules = source === "symbolic" || source === "evidence_rule";
  if (fallback) {
    const code = m?.model_fallback_reason ?? p?.model_fallback_reason;
    const note = code && Object.prototype.hasOwnProperty.call(reasons, code) ? reasons[code] : "";
    const label = rules ? "Dự phòng từ bộ giải theo quy tắc" : "Lời giải dự phòng";
    return note ? label + ". " + note : label;
  }
  if (rules) return "Bộ giải theo quy tắc";
  if (m?.raw_llm_used === false || m?.model_attempted === false || p?.model_attempted === false)
    return unknown;
  if (source === "llm") return "Mô hình soạn lời giải";
  if (source === "llm_repaired") return "Mô hình soạn và hiệu chỉnh lời giải";
  return unknown;
}
