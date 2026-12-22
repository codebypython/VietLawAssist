import { waitForStatus } from "./reconnect.ts";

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

type RecordRef = { session_id: string; id: number };

function matchingRecords(key: string, rows: RecordRef[]) {
  return rows.filter((row) =>
    key.length === 32 ? sessionHint(row.session_id) === key : row.session_id === key,
  );
}

export function findAccountRecord(key: string, rows: RecordRef[]) {
  if (!sessionHint(key) && !/^[a-f0-9]{32}$/.test(key)) return;
  const matches = matchingRecords(key, rows);
  if (matches.length !== 1) return;
  const [record] = matches;
  return Number.isSafeInteger(record.id) && record.id > 0 ? record : undefined;
}

// A successful index read may precede publication of the new conversation.
// Retry absence only. Never choose between ambiguous or malformed matches.
export async function readPendingRecord(
  key: string,
  readIndex: () => Promise<RecordRef[]>,
  signal: AbortSignal,
  report: (notice: string) => void,
) {
  if (!sessionHint(key) && !/^[a-f0-9]{32}$/.test(key)) return;
  for (let attempt = 0; ; attempt++) {
    signal.throwIfAborted();
    const rows = await readIndex();
    signal.throwIfAborted();
    const matches = matchingRecords(key, rows);
    if (matches.length || attempt === 3) return findAccountRecord(key, matches);
    report("Đang chờ lịch sử cập nhật. Bạn không cần gửi lại đề");
    await waitForStatus(500 * 2 ** attempt, signal);
  }
}
