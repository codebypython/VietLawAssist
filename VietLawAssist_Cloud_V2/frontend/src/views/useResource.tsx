import { useEffect, useState } from "react";
import { describeError } from "@/api/client";

// Ignore late replies when the reader changes chapter, filter or page.
export function useResource<T>(
  load: (signal: AbortSignal, report: (message: string) => void) => Promise<T>,
  key = "",
) {
  const [state, set] = useState<{ key: string; data?: T; error?: string }>();
  const [rev, retry] = useState(0);
  const [message, report] = useState("");
  useEffect(() => {
    const ctrl = new AbortController();
    report("");
    set(undefined);
    load(ctrl.signal, (notice) => {
      if (!ctrl.signal.aborted) report(notice);
    })
      .then((data) => {
        if (!ctrl.signal.aborted) set({ key, data });
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) set({ key, error: describeError(e) });
      });
    return () => ctrl.abort();
  }, [key, rev]);
  const ready = state?.key === key ? state : undefined;
  const refresh = () => retry((v) => v + 1);
  const status = ready?.error ? (
    <div role="alert" className="callout">
      {ready.error}{" "}
      <button className="quiet" onClick={refresh}>
        Thử lại
      </button>
    </div>
  ) : !ready ? (
    <p className="sub" role="status">
      {message || "Đang tải"}…
    </p>
  ) : null;
  return { data: ready?.data, status, refresh, error:ready?.error };
}
