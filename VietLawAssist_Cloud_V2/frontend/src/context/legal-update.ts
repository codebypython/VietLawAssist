import type { LegalUpdate } from "../api/types";

export function legalUpdate(data: LegalUpdate): LegalUpdate {
  const day = data.legal_checked_through;
  if (typeof day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return {};
  const parsed = new Date(day);
  if (!Number.isFinite(parsed.valueOf()) || parsed.toISOString().slice(0, 10) !== day) return {};

  const notice = data.legal_update_notice;
  return {
    legal_checked_through: day,
    legal_update_notice: typeof notice === "string" && notice.trim() && notice.length <= 320 &&
      !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(notice) ? notice.trim() : undefined,
  };
}

export function sharedLegalUpdate(rows: LegalUpdate[]): LegalUpdate {
  const first = legalUpdate(rows[0] ?? {});
  if (!first.legal_update_notice) return {};
  const sameUpdate = rows.every((row) => {
    const update = legalUpdate(row);
    return update.legal_checked_through === first.legal_checked_through &&
      update.legal_update_notice === first.legal_update_notice;
  });
  return sameUpdate ? first : {};
}

export function dateClarification(value: unknown): string | undefined {
  if (!value || typeof value !== "object") return;
  const decision = value as Record<string, unknown>;
  const text = decision.message_vi;
  if (decision.reason === "ABSTAIN_EVENT_DATE" && decision.should_abstain === true &&
      typeof text === "string" && text.trim() && text.length <= 320 &&
      !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(text)) return text.trim();
}
