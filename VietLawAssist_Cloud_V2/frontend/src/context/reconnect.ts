import type { ApiError } from "../api/types";

export function gatewayError(error: unknown) {
  return [502, 503, 504].includes((error as ApiError)?.status ?? 0);
}

export function waitForStatus(ms: number, signal: AbortSignal, untilOnline = false) {
  return new Promise<void>((resolve, reject) => {
    signal.throwIfAborted();
    const timer = setTimeout(finish, ms);
    function finish() {
      clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      if (untilOnline) window.removeEventListener("online", finish);
      if (signal.aborted) reject(signal.reason);
      else resolve();
    }
    signal.addEventListener("abort", finish, { once: true });
    if (untilOnline) window.addEventListener("online", finish, { once: true });
  });
}

// A GET may still describe the last completed turn immediately after a
// disconnect. Spend a short, bounded retry budget only on that snapshot.
export function priorSnapshot(
  status: { pending: boolean; state: string; last_turn_id: number | null },
  priorId?: number,
) {
  if (status.pending !== false) return false;
  if (status.state === "missing") return status.last_turn_id === null;
  return status.state === "complete" && !!priorId && status.last_turn_id === priorId;
}

export const snapshotDelays = [500, 1000, 2000, 4000] as const;

// Only the signed-in Portal's conversation GETs use 409 for a busy writer.
// Keep failed mutations and other status codes out of this retry path.
export async function readHistoryWhileSaving<T>(
  get: () => Promise<T>,
  signal: AbortSignal,
  report: (message: string) => void,
  initialDelay = 1000,
  maxDelay = 8000,
): Promise<T> {
  const deadline = Date.now() + 125000;
  for (let delay = initialDelay; ; delay = Math.min(delay * 2, maxDelay)) {
    signal.throwIfAborted();
    try {
      return await get();
    } catch (error) {
      signal.throwIfAborted();
      if ((error as ApiError)?.status !== 409) throw error;
      if (Date.now() + delay > deadline)
        throw Error("Chưa mở được lịch sử. Hãy thử lại sau khi máy chủ lưu xong bài.");
      report("Bài đang được lưu. Lịch sử sẽ tự cập nhật");
      await waitForStatus(delay, signal);
    }
  }
}

// A proxy may hold an otherwise healthy response open after the Portal has
// already committed the entire turn. Keep the live reader until an independently
// verified successor is available. Neither an empty nor a failed GET wins.
export async function withSavedReply<T, U>(
  signal: AbortSignal,
  send: (reader: AbortSignal) => Promise<T>,
  read?: (probe: AbortSignal) => Promise<U | undefined>,
  delay = 15000,
): Promise<{ live: T } | { saved: U }> {
  signal.throwIfAborted();
  if (!read || !AbortSignal.any) return { live: await send(signal) };

  const finished = new AbortController();
  const raceSignal = AbortSignal.any([signal, finished.signal]);
  try {
    const live = send(raceSignal).then((value) => ({ live: value }));
    async function checkSaved(get: NonNullable<typeof read>) {
      try {
        await waitForStatus(delay, raceSignal);
        const saved = await get(raceSignal);
        if (saved !== undefined) return { saved };
      } catch {
        // Offline, rejected or old reads must not interrupt normal delivery.
      }
      return live;
    }
    const result = await Promise.race([live, checkSaved(read)]);
    signal.throwIfAborted();
    return result;
  } finally {
    finished.abort();
  }
}

// Only for idempotent reads of a submitted turn. The caller owns a single
// deadline across waiting for connectivity, polling status and reading history.
export async function readWithReconnect<T>(
  read: () => Promise<T>,
  signal: AbortSignal,
  notify: (notice: string) => void,
): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    signal.throwIfAborted();
    if (navigator.onLine === false) {
      notify("Mất kết nối. Khi có mạng, VietLaw sẽ tự tìm lại bài đã lưu");
      // The online event can be missed while a laptop is asleep.
      while (navigator.onLine === false) await waitForStatus(5000, signal, true);
      notify("Đang tìm lại phản hồi đã lưu");
    }
    try {
      signal.throwIfAborted();
      return await read();
    } catch (error) {
      signal.throwIfAborted();
      if (attempt >= 3 || (!(error instanceof TypeError) && !gatewayError(error))) throw error;
      if (navigator.onLine) {
        notify("Đang tìm lại phản hồi đã lưu. Bạn không cần gửi lại đề");
        await waitForStatus(500 * 2 ** attempt, signal);
      }
    }
  }
}
