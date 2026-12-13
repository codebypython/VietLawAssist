import { useEffect, useState } from "react";
import { describeError } from "@/api/client";

// Ignore late replies when the reader changes chapter, filter or page.
export function useResource<T>(load: () => Promise<T>, key = "") {
  const [state, set] = useState<{ key: string; data?: T; error?: string }>();
  const [rev, retry] = useState(0);
  useEffect(() => {
    let current = true;
    set(undefined);
    load()
      .then((data) => {
        if (current) set({ key, data });
      })
      .catch((e) => {
        if (current) set({ key, error: describeError(e) });
      });
    return () => {
      current = false;
    };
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
      Đang tải…
    </p>
  ) : null;
  return { data: ready?.data, status, refresh, error:ready?.error };
}
