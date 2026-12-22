import { waitForStatus } from "./reconnect.ts";

// A reader PUT and a chat POST share one server snapshot per account.
// Keep this instance in the signed-in workspace. Never replay a POST.
export class StudyWrites {
  private saving?: Promise<boolean>;
  inChat = false;

  get writing() {
    return Boolean(this.saving);
  }

  save(write: () => Promise<boolean>): Promise<boolean> {
    if (this.inChat) return Promise.resolve(false);
    if (this.saving) return this.saving;
    this.saving = write().finally(() => { this.saving = undefined; });
    return this.saving;
  }

  async beginChat(signal: AbortSignal) {
    this.inChat = true;
    signal.throwIfAborted();
    if (!this.saving) return;
    let abort!: () => void;
    const cancelled = new Promise<never>((_, reject) => {
      abort = () => reject(signal.reason);
      signal.addEventListener("abort", abort, {once:true});
    });
    try {
      if (!await Promise.race([this.saving, cancelled]))
        throw Error("Đề chưa gửi. Hãy kiểm tra phần ghi chú chưa lưu trong Giáo trình.");
      signal.throwIfAborted();
    } finally {
      signal.removeEventListener("abort", abort);
    }
  }

  endChat() {
    this.inChat = false;
  }
}

export async function loadReader<T>(
  read: () => Promise<T>,
  signal: AbortSignal,
  report: (notice: string) => void,
  firstDelay = 600,
) {
  const deadline = Date.now() + 125000;
  for (let delay = firstDelay; ; delay = Math.min(delay * 2, 6000)) {
    signal.throwIfAborted();
    try {
      return await read();
    } catch (error) {
      if ((error as {status?:number})?.status !== 409) throw error;
      if (Date.now() + delay > deadline)
        throw Error("Chưa mở được tiến độ. Hãy thử lại sau khi máy chủ lưu bài.");
      report("Đang lưu bài. Giáo trình sẽ tự mở khi có thể đọc tiến độ");
      await waitForStatus(delay, signal);
    }
  }
}
