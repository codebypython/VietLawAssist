// Session IDs are SHA-256 digests of random proofs. A 128-bit suffix is
// sufficient to correlate a navigation entry without persisting the ID,
// proof, username, question, or reply. It confers no access to the API.
export function sessionHint(id?: string) {
  return id && /^sess_[a-f0-9]{64}$/.test(id) ? id.slice(-32) : undefined;
}

export function firstTurnHint(state: unknown) {
  const hint = (state as { pendingVietLaw?: unknown } | null)?.pendingVietLaw;
  return typeof hint === "string" && /^[a-f0-9]{32}$/.test(hint) ? hint : undefined;
}

export function findAccountRecord(
  hint: string,
  rows: { session_id: string; id: number }[],
) {
  const matches = rows.filter((r) => sessionHint(r.session_id) === hint);
  if (matches.length !== 1) return;
  const [record] = matches;
  return Number.isSafeInteger(record.id) && record.id > 0 ? record : undefined;
}
