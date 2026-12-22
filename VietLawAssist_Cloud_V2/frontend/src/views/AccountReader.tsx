import { useEffect, useReducer, useRef, useState } from "react";
import { ReaderQueue, readerApi, parseRecord } from "@/api/reader";
import { localBookKey, type Progress } from "@/context/study";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { loadReader } from "@/context/studyWrites";
import { useResource } from "./useResource";

type Api = ReturnType<typeof readerApi>;
type Initial = Awaited<ReturnType<Api["read"]>>;
export type SavedReader = {
  queue: ReaderQueue;
  change: (value: Progress) => void;
  flush: () => void;
  status: React.ReactNode;
  deferred: boolean;
};

export function AccountReader({user, edition, ids, children}: {
  user: string;
  edition: string;
  ids: Set<string>;
  children: (reader: SavedReader) => React.ReactNode;
}) {
  const [api] = useState(() => readerApi(edition,
    document.getElementById("account-strip")?.dataset.readerSession ?? "", ids));
  const {data, status, refresh} = useResource((signal, report) =>
    loadReader(() => api.read(signal), signal, report));
  if (!data) return <><h1>Giáo trình</h1>{status}</>;
  return <ReaderState initial={data} api={api} refresh={refresh} user={user} ids={ids}>
    {children}
  </ReaderState>;
}

const issues = {
  conflict: "Ghi chú ở nơi khác đã thay đổi. Sao chép phần bạn muốn giữ trước khi tải bản đã lưu.",
  busy: "Tài khoản đang lưu bài. Hãy thử lại khi nhận xong lời giải.",
  session: "Phiên đăng nhập đã thay đổi. Hãy kiểm tra lại tài khoản.",
  large: "Bản ghi vượt 128 KiB. Hãy rút ngắn ghi chú rồi thử lại.",
  failed: "Chưa xác nhận được bản lưu. Kiểm tra kết nối và thử lại.",
};

function ReaderState({initial,api,refresh,user,ids,children}: {
  initial: Initial;
  api: Api;
  refresh: () => void;
  user: string;
  ids: Set<string>;
  children: (reader: SavedReader) => React.ReactNode;
}) {
  const {studyWrites, pendingSession} = useWorkspaceSessions();
  const [,render] = useReducer(n=>n+1,0);
  const [queue] = useState(()=>new ReaderQueue(initial,api,render));
  const timer = useRef<ReturnType<typeof setTimeout>>();
  // Legacy notes were scoped to this browser. Only transfer them on request.
  const [legacy,offer] = useState(()=>{
    if (initial.revision || initial.progress) return;
    try {
      const raw = localStorage.getItem(localBookKey(user,initial.edition));
      if (raw) return parseRecord({...initial,progress:JSON.parse(raw)},initial.edition,ids).progress;
    } catch { /* A missing or invalid legacy record must not prevent reading. */ }
  });
  function flush() {
    clearTimeout(timer.current);
    return studyWrites.save(() => queue.flush());
  }
  const pending = Boolean(pendingSession);
  const deferred = pending && queue.dirty && !studyWrites.writing;
  useEffect(() => {
    // Release only edits deferred behind this tab's chat. Leave failed and
    // conflicting drafts for explicit recovery.
    if (!pending && queue.dirty && !queue.issue) void flush();
  }, [pending, queue]);

  function change(value: Progress) {
    queue.change(value);
    clearTimeout(timer.current);
    timer.current=setTimeout(flush,450);
  }
  useEffect(()=>{
    const form=document.querySelector<HTMLFormElement>('#account-strip form[action="/auth/logout"]');
    let leaving=false;
    let checking=false;
    function warn(event: BeforeUnloadEvent) {
      if (!queue.dirty || leaving) return;
      void flush();
      event.preventDefault();
      event.returnValue=true;
    }
    function changed(event: StorageEvent) {
      if (event.key===null || event.key==="vietlaw_login_epoch") {
        leaving=true;
        clearTimeout(timer.current);
      }
    }
    function hidden() {
      if (document.hidden && !leaving && queue.dirty) void flush();
    }
    async function logout(event: Event) {
      if (!form || !queue.dirty) return;
      event.preventDefault();
      if (checking) return;
      checking=true;
      let timeout: ReturnType<typeof setTimeout> | undefined;
      const accepted=await Promise.race([
        flush(), new Promise<boolean>(resolve=>{ timeout=setTimeout(()=>resolve(false),5000) }),
      ]);
      clearTimeout(timeout);
      checking=false;
      if (leaving || !form.isConnected) return;
      if ((!accepted || queue.dirty) &&
          !window.confirm("Ghi chú và tiến độ chưa lưu xong. Vẫn đăng xuất và bỏ thay đổi chưa lưu?")) return;
      leaving=true;
      form.submit();
    }
    window.addEventListener("beforeunload",warn);
    window.addEventListener("storage",changed);
    document.addEventListener("visibilitychange",hidden);
    form?.addEventListener("submit",logout);
    return ()=>{
      clearTimeout(timer.current);
      window.removeEventListener("beforeunload",warn);
      window.removeEventListener("storage",changed);
      document.removeEventListener("visibilitychange",hidden);
      form?.removeEventListener("submit",logout);
    };
  },[queue]);
  function discard() {
    if (!window.confirm("Bỏ các thay đổi chưa lưu ở tab này và mở lại bản trong tài khoản?")) return;
    refresh();
  }
  const status=queue.issue ? (
    <div className="callout" role="alert">
      <strong>Chưa lưu. </strong>{issues[queue.issue]}{" "}
      {queue.issue !== "conflict" && queue.issue !== "session" &&
        <button className="quiet" type="button" onClick={flush}>Thử lưu lại</button>}
      <button className="quiet" type="button" onClick={discard}>Tải bản đã lưu</button>
    </div>
  ) : (
    <p className="sub" role="status" data-reader-save={queue.dirty ? "pending" : "ready"}>
      {deferred ? "Ghi chú và tiến độ sẽ tự lưu khi nhận xong bài" :
        queue.dirty ? "Đang lưu…" : "Đã đồng bộ với tài khoản"} · PDF chỉ mở trên máy này.
    </p>
  );
  return <>
    {legacy && !queue.dirty && !queue.value.id && <div className="callout">
      Máy này còn bản đọc cũ cho tài khoản của bạn.{" "}
      <button className="quiet" disabled={pending} onClick={async()=>{
        offer(undefined);
        queue.change(legacy);
        if (await flush()) refresh();
      }}>Lưu bản cũ vào tài khoản</button>
      <button className="quiet" onClick={()=>offer(undefined)}>Bỏ qua</button>
    </div>}
    {children({queue,change,flush,status,deferred})}
  </>;
}
